"""P1b real-kernel tests (Linux, root, ``ip netns``, veth, real ``tc``).  H4, H5, H6, H7.

Same gating as ``test_linux_netns.py`` (marker ``linux_netns``; SKIPPED unless run through
``make test-linux-netns``).  A skipped test proves nothing.  All namespaces are ``rift-eval-*``;
the topology/fixtures are shared with ``test_linux_netns.py``.

* H4  ICMP + TCP-connect dual verification; ICMP-blocked and TCP-blocked cases (before and after apply).
* H5  SIGKILL of the controller AND the watchdog helper, then ``rift-preflight`` / ``rift-reap`` restore
      the snapshot-equal state; a pre-existing foreign qdisc in another namespace is untouched.
* H6  genuine rollback failure on a real kernel (the device is deleted while the rule is active):
      ROLLBACK_FAILED, kill-switch file written, non-zero process exit.
* H7  N cycles with random SIGKILLs (``RIFT_RANDOM_KILL_CYCLES``, default 50).
"""
from __future__ import annotations

import json
import os
import random
import signal
import subprocess
import sys
import time
from typing import Any, Dict, List

import pytest

from src.rift.intervention.network_intervention import NetworkInterventionStatus as S
from tests.integration.test_linux_netns import (  # noqa: F401  (fixtures are imported on purpose)
    BR, CTL, IP, SRC, SUBNET, SUPPORT, TCP_PORT, TGT, art, clean, new_backend, same_state, sh,
    start_listener, tc_state, topo,
)
from tests.support.tokens import make_record, token_for

pytestmark = pytest.mark.linux_netns

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
ENV = dict(os.environ, PYTHONPATH=REPO)


def netns(ns: str, *argv: str, check: bool = True) -> subprocess.CompletedProcess:
    return sh("ip", "netns", "exec", ns, *argv, check=check)


def cli(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, os.path.join(REPO, "scripts", script), *args],
                          capture_output=True, text=True, env=ENV, timeout=120)


def _mutations(rec) -> List[Any]:
    return [c for c in rec.tc_transcript
            if ("qdisc" in c["argv"] or "filter" in c["argv"]) and {"add", "del", "replace", "change"} & set(c["argv"])]


def _apply(tmp_path, **kw):
    b = new_backend(tmp_path, **kw)
    rec = make_record(dest=IP["tgt"], control=IP["ctl"], latency_ms=100.0, jitter_ms=5.0)
    b.apply(rec, token_for(rec, SRC, backend=b))
    return b, rec


# ----------------------------------------------------------------------------
# H4: dual-method (ICMP + TCP connect) verification on a real kernel
# ----------------------------------------------------------------------------

def test_h4_icmp_and_tcp_connect_agree_on_real_kernel(tmp_path):
    before = tc_state()
    b, rec = _apply(tmp_path)
    assert rec.status == S.APPLIED, rec.notes
    b.verify(rec)
    m = rec.measurement
    art("h4_icmp_tcp_agree.json", {"kernel": os.uname().release, "status": rec.status.value, "measurement": m,
                                   "notes": rec.notes})
    verified_status = rec.status
    b.rollback(rec)
    assert verified_status == S.VERIFIED, rec.notes
    assert m["dual"]["passed"] is True
    assert abs(m["added_target_ms"] - 100.0) <= 20.0 and abs(m["tcp"]["added_target_ms"] - 100.0) <= 20.0
    assert abs(m["added_target_ms"] - m["tcp"]["added_target_ms"]) <= 20.0
    assert abs(m["delta_control_ms"]) <= 5.0 and abs(m["tcp"]["delta_control_ms"]) <= 5.0
    assert same_state(before, tc_state())


def test_h4_icmp_blocked_after_apply_aborts(tmp_path):
    before = tc_state()
    b, rec = _apply(tmp_path)
    assert rec.status == S.APPLIED, rec.notes
    netns(TGT, "sysctl", "-w", "net.ipv4.icmp_echo_ignore_all=1")
    try:
        b.verify(rec)
    finally:
        netns(TGT, "sysctl", "-w", "net.ipv4.icmp_echo_ignore_all=0")
    art("h4_icmp_blocked_after_apply.json", {"kernel": os.uname().release, "status": rec.status.value,
                                             "notes": rec.notes, "measurement": rec.measurement})
    assert rec.status == S.CONFOUNDED and rec.precision_check_pass is False
    assert "ICMP measurement unavailable" in rec.notes
    b.rollback(rec)
    assert same_state(before, tc_state())


def test_h4_tcp_blocked_after_apply_aborts(tmp_path):
    before = tc_state()
    port = 18081
    ls = [start_listener(TGT, port), start_listener(CTL, port)]
    time.sleep(0.5)
    try:
        b, rec = _apply(tmp_path, tcp_port=port)
        assert rec.status == S.APPLIED, rec.notes
        ls[0].kill()
        ls[0].wait(timeout=5)                       # target now answers RST: TCP method blocked
        b.verify(rec)
        art("h4_tcp_blocked_after_apply.json", {"kernel": os.uname().release, "status": rec.status.value,
                                                "notes": rec.notes, "measurement": rec.measurement})
        assert rec.status == S.CONFOUNDED and rec.precision_check_pass is False
        assert "TCP measurement unavailable" in rec.notes
        b.rollback(rec)
        assert same_state(before, tc_state())
    finally:
        for p in ls:
            p.kill()


def test_h4_icmp_blocked_at_baseline_refuses_without_mutation(tmp_path):
    before = tc_state()
    netns(TGT, "sysctl", "-w", "net.ipv4.icmp_echo_ignore_all=1")
    try:
        b, rec = _apply(tmp_path)
    finally:
        netns(TGT, "sysctl", "-w", "net.ipv4.icmp_echo_ignore_all=0")
    assert rec.status == S.FAILED and "baseline RTT measurement failed" in rec.notes
    assert _mutations(rec) == [] and same_state(before, tc_state())


def test_h4_tcp_blocked_at_baseline_refuses_without_mutation(tmp_path):
    before = tc_state()
    b, rec = _apply(tmp_path, tcp_port=18099)       # nothing listens here: connection refused
    assert rec.status == S.FAILED and "baseline RTT measurement failed" in rec.notes
    assert _mutations(rec) == [] and same_state(before, tc_state())


# ----------------------------------------------------------------------------
# H5: SIGKILL controller + watchdog helper; reaper restores; foreign qdisc preserved
# ----------------------------------------------------------------------------

def _start_controller(tmp_path, ttl: float = 60.0, margin: float = 10.0) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, os.path.join(SUPPORT, "linux_controller.py"), SRC, IP["tgt"], IP["ctl"],
         str(ttl), str(margin), str(tmp_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV,
    )


def test_h5_sigkill_controller_and_watchdog_then_reaper_restores(tmp_path):
    before = tc_state()
    foreign_before = tc_state(TGT)
    netns(TGT, "tc", "qdisc", "add", "dev", "eth0", "root", "handle", "5:", "tbf", "rate", "1gbit", "burst", "131072",
          "latency", "50ms")                                    # foreign qdisc in ANOTHER namespace
    foreign_with_tbf = tc_state(TGT)
    proc = _start_controller(tmp_path)
    wd_pid = None
    try:
        line = proc.stdout.readline()
        assert line.startswith("APPLIED"), (line, proc.stderr.read() if proc.poll() is not None else "")
        _, status, pid, log_path = line.split()
        wd_pid = int(pid)
        assert status == "APPLIED" and not same_state(before, tc_state())
        os.kill(wd_pid, signal.SIGKILL)                         # helper first ...
        proc.send_signal(signal.SIGKILL)                        # ... then the controller
        proc.wait(timeout=5)
        time.sleep(0.5)
        with pytest.raises(ProcessLookupError):
            os.kill(wd_pid, 0)
        orphan = tc_state()
        assert not same_state(before, orphan), "rule must still be on the device (nobody left to remove it)"

        dirty = cli("rift_preflight.py", "--json")
        assert dirty.returncode == 1, dirty.stdout + dirty.stderr
        reap = cli("rift_reap.py", "--json")
        assert reap.returncode == 0, reap.stdout + reap.stderr
        after = tc_state()
        clean_again = cli("rift_preflight.py", "--json")
        art("h5_sigkill_both_then_reap.json", {
            "kernel": os.uname().release, "state_before": before, "state_orphan": orphan, "state_after_reap": after,
            "preflight_dirty": json.loads(dirty.stdout or "{}"), "reap": json.loads(reap.stdout or "{}"),
            "preflight_after": json.loads(clean_again.stdout or "{}"),
            "foreign_tbf_before_reap": foreign_with_tbf, "foreign_tbf_after_reap": tc_state(TGT),
        })
        assert same_state(before, after)
        assert clean_again.returncode == 0, clean_again.stdout
        assert json.dumps(tc_state(TGT), sort_keys=True) == json.dumps(foreign_with_tbf, sort_keys=True), \
            "reaper touched a foreign qdisc"
    finally:
        if proc.poll() is None:
            proc.kill()
        netns(TGT, "tc", "qdisc", "del", "dev", "eth0", "root", check=False)
        assert same_state(foreign_before, tc_state(TGT))


def test_h5_reaper_ignores_non_rift_signature_root_in_rift_eval_namespace(tmp_path):
    """A same-kind (prio) root with different parameters is NOT a rift rule and must survive the reaper."""
    netns(SRC, "tc", "qdisc", "add", "dev", "eth0", "root", "handle", "1:", "prio", "bands", "4")
    foreign = tc_state()
    pre = cli("rift_preflight.py")
    reap = cli("rift_reap.py")
    assert json.dumps(tc_state(), sort_keys=True) == json.dumps(foreign, sort_keys=True)
    assert pre.returncode in (0, 1) and reap.returncode in (0, 1)


def test_h5_reaper_refuses_other_namespace_prefix():
    r = cli("rift_reap.py", "--namespace-prefix", "prod-")
    assert r.returncode == 1


# ----------------------------------------------------------------------------
# H6: genuine rollback failure on a real kernel
# ----------------------------------------------------------------------------

H6A, H6B = "rift-eval-h6a", "rift-eval-h6b"
H6_SRC_IP, H6_TGT_IP, H6_CTL_IP = "10.200.0.11", "10.200.0.12", "10.200.0.13"


@pytest.fixture()
def h6_topo():
    for n in (H6A, H6B):
        sh("ip", "netns", "del", n, check=False)
    sh("ip", "netns", "add", H6A)
    sh("ip", "netns", "add", H6B)
    ls: List[subprocess.Popen] = []
    try:
        sh("ip", "-n", H6A, "link", "add", "eth0", "type", "veth", "peer", "name", "eth0", "netns", H6B)
        sh("ip", "-n", H6A, "addr", "add", f"{H6_SRC_IP}/24", "dev", "eth0")
        sh("ip", "-n", H6B, "addr", "add", f"{H6_TGT_IP}/24", "dev", "eth0")
        sh("ip", "-n", H6B, "addr", "add", f"{H6_CTL_IP}/24", "dev", "eth0")
        for n in (H6A, H6B):
            sh("ip", "-n", n, "link", "set", "eth0", "up")
            sh("ip", "-n", n, "link", "set", "lo", "up")
        for _ in range(30):
            if netns(H6A, "ping", "-c", "1", "-W", "1", H6_TGT_IP, check=False).returncode == 0:
                break
            time.sleep(0.2)
        ls.append(start_listener(H6B, TCP_PORT))
        time.sleep(0.5)
        yield
    finally:
        for p in ls:
            p.kill()
        for n in (H6A, H6B):
            sh("ip", "netns", "del", n, check=False)


_DRIVER = r'''
import json, os, subprocess, sys
sys.path.insert(0, os.environ["REPO"])
from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend  # noqa
from src.rift.intervention.budget import ProbeBudget
from src.rift.intervention.delay_measurement import PingRttMeasurer, TcpConnectRttMeasurer
from src.rift.intervention.destination import StaticMapResolver
from src.rift.intervention.errors import RollbackFailedError
from src.rift.intervention.probe_executor import ProbeExecutor, ProbeRequest
from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost
from src.rift.safety.safety import SafetyController
from src.rift.safety.slo_guard import SLISpec, SLOGuard

ns, wd_dir, kill = sys.argv[1], sys.argv[2], sys.argv[3]
state = {"n": 0}

def fetch(q):
    state["n"] += 1
    if state["n"] == 2:                      # mid-run: the device disappears while the rule is active
        subprocess.run(["ip", "-n", ns, "link", "del", "eth0"], check=True)
    return [0.1]

safety = SafetyController(approved_namespaces=[ns], max_blast_radius=1.0, max_sla_impact=1.0, kill_switch_file=kill)
ex = ProbeExecutor.live_linux(
    safety=safety, resolver=StaticMapResolver({"t": "%(T)s", "c": "%(C)s"}), allowed_subnets=["10.200.0.0/24"],
    budget=ProbeBudget(3, 300.0), slo_guard=SLOGuard([SLISpec("p99", "q", 1.0)], fetch),
    namespace_label=ns, sandbox_namespace=ns,
    backend_kwargs={"measurer_factory": lambda r, w: PingRttMeasurer(r, w, count=5, interval_s=0.05),
                    "tcp_port": %(P)d,
                    "tcp_measurer_factory": lambda r, w, p: TcpConnectRttMeasurer(r, w, port=p, count=5, interval_s=0.05),
                    "watchdog_state_dir": wd_dir, "watchdog_margin_s": 5.0, "rollback_backoff_s": 0.1,
                    "rollback_retries": 2},
    install_signal_handlers=False,
)
cand = InterventionCandidate("t", "latency", "LATENCY", 100.0, 0.0)
cost = InterventionCost(cand, 0.01, 0.001, 20.0, 0.1, 1.0, 0.5, 1.0, 0.1, 0.5, True, "AUTONOMOUS")
req = ProbeRequest(incident_id="inc-h6", candidate=cand, cost=cost, namespace=ns, source_service="s",
                   destination_service="t", control_service="c", observation_s=10.0, poll_interval_s=1.0)
wd_pids = []
code, status, err = 0, None, ""
try:
    out = ex.run(req, lambda services, window_s: {})
    status = out.status.value
    code = 1
except RollbackFailedError as exc:
    out = getattr(exc, "outcome", None)
    status = out.status.value if out else "ROLLBACK_FAILED"
    err = str(exc)
    code = 3                                   # same mapping as scripts/stage4_intervention_orchestrator.py
for a in ex.backend._active.values():
    wd_pids.append(a.watchdog.pid)
rec = out.network_record if out else None
print(json.dumps({"exit_code": code, "status": status, "error": err,
                  "record_status": rec.status.value if rec else None,
                  "rollback_verified": rec.rollback_verified if rec else None,
                  "kill_switch_file_exists": os.path.exists(kill),
                  "kill_switch_active": bool(safety.is_kill_switch_active()) if hasattr(safety, "is_kill_switch_active") else None,
                  "backend_latched": ex.backend._latched, "watchdog_pids": wd_pids,
                  "notes": rec.notes[-600:] if rec else ""}))
sys.exit(code)
'''


def test_h6_real_rollback_failure_status_kill_switch_and_nonzero_exit(tmp_path, h6_topo):
    kill = str(tmp_path / "KILL")
    code = _DRIVER % {"T": H6_TGT_IP, "C": H6_CTL_IP, "P": TCP_PORT}
    p = subprocess.run([sys.executable, "-c", code, H6A, str(tmp_path), kill], capture_output=True, text=True,
                       env=dict(ENV, REPO=REPO), timeout=180)
    lines = [l for l in p.stdout.splitlines() if l.startswith("{")]
    wd_pids = json.loads(lines[-1]).get("watchdog_pids", []) if lines else []
    try:
        assert lines, (p.stdout, p.stderr)
        res = json.loads(lines[-1])
        art("h6_real_rollback_failure.json", {"kernel": os.uname().release, "driver_returncode": p.returncode,
                                              "result": res, "stderr_tail": p.stderr[-800:]})
        assert p.returncode == 3 and res["exit_code"] == 3, (p.returncode, res, p.stderr[-500:])
        assert res["status"] == "ROLLBACK_FAILED" and res["record_status"] == "ROLLBACK_FAILED"
        assert res["rollback_verified"] is False
        assert res["kill_switch_file_exists"] is True and os.path.exists(kill)
        assert res["backend_latched"], "backend must refuse further applies after a rollback failure"
        # the device really is gone: the failure was not simulated
        assert sh("ip", "-n", H6A, "link", "show", "eth0", check=False).returncode != 0
    finally:
        for pid in wd_pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


# ----------------------------------------------------------------------------
# H7: random SIGKILL cycles; reaper (+ watchdog) always restores the snapshot-equal state
# ----------------------------------------------------------------------------

def test_h7_random_sigkill_cycles_reaper_restores_every_time(tmp_path):
    n = int(os.environ.get("RIFT_RANDOM_KILL_CYCLES", "50"))
    rng = random.Random(20261211)
    before = tc_state()
    results: List[Dict[str, Any]] = []
    for i in range(n):
        wd_dir = str(tmp_path / f"c{i}")
        os.makedirs(wd_dir)
        proc = _start_controller(wd_dir, ttl=45.0, margin=10.0)
        delay = rng.uniform(0.0, 3.0)
        kill_helper = rng.random() < 0.5
        t0 = time.time()
        time.sleep(delay)
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=5)
        applied_before_kill = False
        helper_killed = False
        if kill_helper:
            r = subprocess.run(["pkill", "-9", "-f", f"ttl_watchdog.py --spec .*{wd_dir}"], capture_output=True)
            helper_killed = r.returncode == 0
        time.sleep(0.2)
        mid = tc_state()
        dirty_state = not same_state(before, mid)
        reap = cli("rift_reap.py", "--json")
        after = tc_state()
        # leave no helper behind regardless of the branch taken
        subprocess.run(["pkill", "-9", "-f", f"ttl_watchdog.py --spec .*{wd_dir}"], capture_output=True)
        results.append({
            "cycle": i, "kill_after_s": round(delay, 3), "helper_sigkilled": helper_killed,
            "state_dirty_at_kill": dirty_state, "reap_rc": reap.returncode, "equal_after": same_state(before, after),
            "raw_json_equal_after": json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True),
            "elapsed_s": round(time.time() - t0, 2),
        })
        assert reap.returncode == 0, (i, reap.stdout, reap.stderr)
        assert same_state(before, after), (i, results[-1])
    art("h7_random_sigkill_cycles.json", {
        "kernel": os.uname().release, "cycles": n, "seed": 20261211,
        "cycles_with_orphan_rule_at_kill": sum(r["state_dirty_at_kill"] for r in results),
        "all_equal_after": all(r["equal_after"] for r in results),
        "all_raw_json_equal_after": all(r["raw_json_equal_after"] for r in results),
        "results": results,
    })
    assert sum(r["state_dirty_at_kill"] for r in results) >= 1, \
        "no cycle killed the controller after rules were applied: the test did not exercise the reaper"
