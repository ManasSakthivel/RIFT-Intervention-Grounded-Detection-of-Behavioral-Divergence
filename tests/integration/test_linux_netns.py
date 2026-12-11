"""Real-kernel tests of the live probe path (Linux, root, ``ip netns``, veth, real ``tc``).

Marked ``linux_netns``: SKIPPED unless run via ``make test-linux-netns``
(RIFT_RUN_LINUX_NETNS=1, root, Linux, ip/tc/ping present).  A skipped test proves nothing.

Topology (all names ``rift-eval-*``; nothing touches the host/default namespace)::

    rift-eval-src  eth0 10.200.0.1 ─┐
    rift-eval-tgt  eth0 10.200.0.2 ─┼─ veth ─ bridge br0 in rift-eval-br
    rift-eval-ctl  eth0 10.200.0.3 ─┘

Source, target and control share ONE L2 segment, so the u32 match on the target's /32
is what separates target traffic from control traffic on the single source device.

If RIFT_ARTIFACT_DIR is set, tests write evidence JSON there.
"""
from __future__ import annotations

import json
import os
import signal
import statistics
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

import pytest

from src.rift.intervention import tc_plan
from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend
from src.rift.intervention.budget import ProbeBudget
from src.rift.intervention.command_runner import CommandResult, SubprocessRunner
from src.rift.intervention.delay_measurement import (
    PingRttMeasurer, TcpConnectRttMeasurer, parse_ping_rtts_ms,
)
from src.rift.intervention.destination import StaticMapResolver
from src.rift.intervention.errors import RollbackFailedError
from src.rift.intervention.network_intervention import NetworkInterventionStatus as S
from src.rift.intervention.probe_executor import ProbeExecutor, ProbeRequest, ProbeStatus as P
from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost
from src.rift.safety.safety import SafetyController
from src.rift.safety.slo_guard import SLISpec, SLOGuard
from tests.support.tokens import make_record, token_for

pytestmark = pytest.mark.linux_netns

SRC, TGT, CTL, BR = "rift-eval-src", "rift-eval-tgt", "rift-eval-ctl", "rift-eval-br"
IP = {"src": "10.200.0.1", "tgt": "10.200.0.2", "ctl": "10.200.0.3"}
SUBNET = "10.200.0.0/24"
TCP_PORT = 18080                      # TCP listener started in the target and control namespaces
HERE = os.path.dirname(os.path.abspath(__file__))
SUPPORT = os.path.join(HERE, "..", "support")


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------

def sh(*argv: str, check: bool = True, timeout: float = 60.0) -> subprocess.CompletedProcess:
    p = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(argv)} -> rc={p.returncode}: {p.stderr.strip()}")
    return p


def art(name: str, obj: Any) -> None:
    d = os.environ.get("RIFT_ARTIFACT_DIR")
    if not d:
        return
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w") as f:
        json.dump(obj, f, indent=2, sort_keys=True, default=str)


def tc_state(ns: str = SRC, dev: str = "eth0") -> Dict[str, Any]:
    q = sh("ip", "netns", "exec", ns, "tc", "-j", "qdisc", "show", "dev", dev).stdout
    f = sh("ip", "netns", "exec", ns, "tc", "-j", "filter", "show", "dev", dev).stdout
    return {"qdisc": json.loads(q or "[]"), "filter": json.loads(f or "[]")}


def same_state(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    sa = tc_plan.make_state(a["qdisc"], a["filter"])
    sb = tc_plan.make_state(b["qdisc"], b["filter"])
    return tc_plan.states_equal(sa, sb)


def ping_samples(dst: str, count: int = 10, ns: str = SRC) -> List[float]:
    out = sh("ip", "netns", "exec", ns, "ping", "-n", "-c", str(count), "-i", "0.1", "-W", "2", dst,
             check=False).stdout
    return parse_ping_rtts_ms(out)


def fast_measurer(r, w):
    return PingRttMeasurer(r, w, count=5, interval_s=0.05)


def fast_tcp_measurer(r, w, port):
    return TcpConnectRttMeasurer(r, w, port=port, count=5, interval_s=0.05)


_LISTENER = (
    "import socket,sys\n"
    "s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
    "s.bind(('0.0.0.0',int(sys.argv[1])));s.listen(64)\n"
    "while True:\n"
    "    c,_=s.accept();c.close()\n"
)


def start_listener(ns: str, port: int = TCP_PORT) -> subprocess.Popen:
    """TCP listener inside namespace ``ns`` (accepts and closes)."""
    return subprocess.Popen(["ip", "netns", "exec", ns, sys.executable, "-c", _LISTENER, str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def new_backend(tmp_path, **kw: Any) -> LinuxTcNetemBackend:
    params: Dict[str, Any] = dict(
        sandbox_namespace=SRC, namespace_label=SRC, allowed_subnets=[SUBNET],
        measurer_factory=fast_measurer, tcp_port=TCP_PORT, tcp_measurer_factory=fast_tcp_measurer,
        watchdog_state_dir=str(tmp_path), watchdog_margin_s=5.0, rollback_backoff_s=0.1,
    )
    params.update(kw)
    return LinuxTcNetemBackend(**params)


def reset_src() -> None:
    sh("ip", "netns", "exec", SRC, "tc", "qdisc", "del", "dev", "eth0", "root", check=False)


def is_mutation(argv: List[str]) -> bool:
    return ("qdisc" in argv or "filter" in argv) and bool({"add", "del", "replace", "change"} & set(argv))


# ----------------------------------------------------------------------------
# topology
# ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def topo():
    names = (SRC, TGT, CTL, BR)
    listeners: List[subprocess.Popen] = []
    for n in names:
        sh("ip", "netns", "del", n, check=False)
    try:
        for n in names:
            sh("ip", "netns", "add", n)
    except RuntimeError as exc:
        pytest.skip(f"cannot create network namespaces here: {exc}")
    try:
        sh("ip", "-n", BR, "link", "add", "br0", "type", "bridge")
        sh("ip", "-n", BR, "link", "set", "br0", "up")
        for short, ns in (("src", SRC), ("tgt", TGT), ("ctl", CTL)):
            sh("ip", "-n", ns, "link", "add", "eth0", "type", "veth", "peer", "name", f"p-{short}", "netns", BR)
            sh("ip", "-n", BR, "link", "set", f"p-{short}", "master", "br0")
            sh("ip", "-n", BR, "link", "set", f"p-{short}", "up")
            sh("ip", "-n", ns, "addr", "add", f"{IP[short]}/24", "dev", "eth0")
            sh("ip", "-n", ns, "link", "set", "eth0", "up")
            sh("ip", "-n", ns, "link", "set", "lo", "up")
        ok = False
        for _ in range(30):
            if sh("ip", "netns", "exec", SRC, "ping", "-c", "1", "-W", "1", IP["tgt"], check=False).returncode == 0 \
                    and sh("ip", "netns", "exec", SRC, "ping", "-c", "1", "-W", "1", IP["ctl"], check=False).returncode == 0:
                ok = True
                break
            time.sleep(0.2)
        assert ok, "veth/bridge topology has no connectivity"
        listeners.extend([start_listener(TGT), start_listener(CTL)])
        time.sleep(0.5)
        yield
    finally:
        for p_ in listeners:
            p_.kill()
            p_.wait(timeout=5)
        for n in names:
            sh("ip", "netns", "del", n, check=False)


@pytest.fixture(autouse=True)
def clean(topo):
    reset_src()
    yield
    reset_src()


# ----------------------------------------------------------------------------
# (1) target vs control delay measurement within tolerance
# ----------------------------------------------------------------------------

def test_target_vs_control_delay_within_tolerance(tmp_path):
    before = tc_state()
    base_t, base_c = ping_samples(IP["tgt"]), ping_samples(IP["ctl"])
    b = new_backend(tmp_path, measurer_factory=lambda r, w: PingRttMeasurer(r, w, count=10, interval_s=0.1))
    rec = make_record(dest=IP["tgt"], control=IP["ctl"], latency_ms=100.0, jitter_ms=5.0)
    b.apply(rec, token_for(rec, SRC, backend=b))
    assert rec.status == S.APPLIED, rec.notes
    during = tc_state()
    b.verify(rec)
    # independent measurement by the test itself (not through the backend)
    tgt, ctl = ping_samples(IP["tgt"]), ping_samples(IP["ctl"])
    b.rollback(rec)
    after = tc_state()

    added = statistics.median(tgt) - statistics.median(base_t)
    dctl = statistics.median(ctl) - statistics.median(base_c)
    art("rtt_target_vs_control.json", {
        "kernel": os.uname().release, "requested_ms": 100.0, "tolerance": 0.20,
        "independent": {"target_baseline": base_t, "target_with_rule": tgt,
                        "control_baseline": base_c, "control_with_rule": ctl,
                        "added_target_ms": added, "delta_control_ms": dctl},
        "backend_verdict": rec.measurement,
    })
    art("tc_snapshots_target_vs_control.json", {"before": before, "during": during, "after": after})
    art("tc_transcript_target_vs_control.json", rec.tc_transcript)
    assert rec.status == S.ROLLED_BACK and rec.rollback_verified is True
    assert rec.precision_check_pass is True and rec.isolation_verified is True
    assert abs(added - 100.0) <= 20.0, f"added delay {added:.1f} ms outside 100 ms +-20%"
    assert abs(dctl) <= 5.0, f"control destination moved by {dctl:.1f} ms"
    assert not same_state(before, during) and same_state(before, after)


# ----------------------------------------------------------------------------
# (2) apply/rollback x 200, 100% state equality
# ----------------------------------------------------------------------------

def test_apply_rollback_200_cycles_state_equality(tmp_path):
    before = tc_state()
    b = new_backend(tmp_path)
    results = []
    for i in range(200):
        rec = make_record(dest=IP["tgt"], control=IP["ctl"], latency_ms=20.0, jitter_ms=1.0)
        b.apply(rec, token_for(rec, SRC, backend=b))
        applied_ok = rec.status == S.APPLIED
        assert applied_ok, f"cycle {i}: {rec.notes}"
        mid = tc_state()
        b.rollback(rec)
        after = tc_state()
        results.append({
            "cycle": i, "applied": applied_ok, "state_changed_while_applied": not same_state(before, mid),
            "rolled_back": rec.status == S.ROLLED_BACK, "verified": rec.rollback_verified is True,
            "equal_to_snapshot": same_state(before, after),
            "raw_equal": json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True),
        })
    ok = sum(1 for r in results if r["applied"] and r["state_changed_while_applied"] and r["rolled_back"]
             and r["verified"] and r["equal_to_snapshot"])
    art("cycles_200_summary.json", {"kernel": os.uname().release, "cycles": len(results), "fully_ok": ok,
                                    "raw_json_equal": sum(1 for r in results if r["raw_equal"]),
                                    "results": results})
    assert len(results) == 200 and ok == 200


# ----------------------------------------------------------------------------
# (3) injected mid-sequence failure with real tc
# ----------------------------------------------------------------------------

class FailOn:
    """Real tc, except commands containing all ``needles`` return an injected failure."""

    def __init__(self, *needles: str):
        self.needles = needles
        self.real = SubprocessRunner()
        self.injected: List[List[str]] = []

    def __call__(self, argv, timeout_s: float = 10.0) -> CommandResult:
        if all(n in argv for n in self.needles):
            self.injected.append(list(argv))
            return CommandResult(2, "", "RTNETLINK answers: Operation not permitted (INJECTED)")
        return self.real(argv, timeout_s)


@pytest.mark.parametrize("needles", [
    ("filter", "add"),       # fails at step 3: root + netem must be undone
    ("netem", "add"),        # fails at step 2: root must be undone
])
def test_injected_mid_sequence_failure_is_undone(tmp_path, needles):
    before = tc_state()
    runner = FailOn(*needles)
    b = new_backend(tmp_path, runner=runner)
    rec = make_record(dest=IP["tgt"], control=IP["ctl"])
    b.apply(rec, token_for(rec, SRC, backend=b))
    after = tc_state()
    art(f"injected_failure_{'_'.join(needles)}.json", {
        "kernel": os.uname().release, "status": rec.status.value, "notes": rec.notes,
        "injected": runner.injected, "before": before, "after": after, "transcript": rec.tc_transcript,
    })
    assert runner.injected, "failure was never injected"
    assert rec.status == S.FAILED and "INJECTED" in rec.notes and rec.rollback_verified is True
    assert same_state(before, after)
    assert not any(q.get("kind") in ("prio", "netem") for q in after["qdisc"])
    # and the device is usable again afterwards
    rec2 = make_record(dest=IP["tgt"], control=IP["ctl"])
    b2 = new_backend(tmp_path)
    b2.apply(rec2, token_for(rec2, SRC, backend=b2))
    assert rec2.status == S.APPLIED


# ----------------------------------------------------------------------------
# (4) SIGKILL of the controller; watchdog restores within TTL
# ----------------------------------------------------------------------------

def test_sigkill_controller_watchdog_restores_within_ttl(tmp_path):
    before = tc_state()
    ttl, margin = 3.0, 2.0
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.abspath(os.path.join(HERE, "..", ".."))
    proc = subprocess.Popen(
        [sys.executable, os.path.join(SUPPORT, "linux_controller.py"), SRC, IP["tgt"], IP["ctl"],
         str(ttl), str(margin), str(tmp_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )
    wd_pid: Optional[int] = None
    try:
        line = proc.stdout.readline()
        assert line.startswith("APPLIED"), (line, proc.stderr.read() if proc.poll() is not None else "")
        _, status, pid, log_path = line.split()
        wd_pid = int(pid)
        assert status == "APPLIED"
        during = tc_state()
        assert not same_state(before, during)
        t_kill = time.time()
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=5)
        os.kill(wd_pid, 0)                                   # helper survived its parent's SIGKILL
        assert not same_state(before, tc_state())             # rule still there: nothing restored yet
        deadline = t_kill + ttl + margin + 10
        restored_at: Optional[float] = None
        while time.time() < deadline:
            if same_state(before, tc_state()):
                restored_at = time.time()
                break
            time.sleep(0.1)
        for _ in range(100):                                 # helper writes its final line after re-reading state
            events = [json.loads(l) for l in open(log_path) if l.strip()]
            if events[-1]["event"] in ("CLEANED", "CLEANUP_FAILED"):
                break
            time.sleep(0.1)
        armed = next(e for e in events if e["event"] == "ARMED")
        art("sigkill_watchdog_trace.json", {
            "kernel": os.uname().release, "ttl_s": ttl, "margin_s": margin,
            "watchdog_deadline_epoch": armed["deadline_epoch"], "t_kill_epoch": t_kill,
            "restored_epoch": restored_at,
            "restored_after_deadline_s": None if restored_at is None else restored_at - armed["deadline_epoch"],
            "state_before": before, "state_during": during, "state_after": tc_state(),
            "watchdog_log": events,
        })
        assert restored_at is not None, "watchdog did not restore the device state"
        assert restored_at - armed["deadline_epoch"] <= 5.0
        assert same_state(before, tc_state())
        assert any(e["event"] == "CLEANED" for e in events)
    finally:
        if proc.poll() is None:
            proc.kill()
        if wd_pid:
            try:
                os.kill(wd_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


# ----------------------------------------------------------------------------
# (5) pre-existing foreign qdisc is preserved
# ----------------------------------------------------------------------------

FOREIGN_CANDIDATES = (
    ["tc", "qdisc", "add", "dev", "eth0", "root", "handle", "5:", "tbf", "rate", "1gbit",
     "burst", "128kb", "latency", "50ms"],
    ["tc", "qdisc", "add", "dev", "eth0", "root", "handle", "5:", "htb", "default", "30"],
)


def _install_foreign_root() -> str:
    for cmd in FOREIGN_CANDIDATES:
        if sh("ip", "netns", "exec", SRC, *cmd, check=False).returncode == 0:
            return cmd[8]
    pytest.skip("neither tbf nor htb qdisc available in this kernel")


def test_pre_existing_foreign_qdisc_is_preserved(tmp_path):
    kind = _install_foreign_root()
    before = tc_state()
    raw_before = json.dumps(before, sort_keys=True)
    assert any(q.get("root") and q["handle"] == "5:" for q in before["qdisc"])
    b = new_backend(tmp_path)
    rec = make_record(dest=IP["tgt"], control=IP["ctl"])
    b.apply(rec, token_for(rec, SRC, backend=b))
    after = tc_state()
    art("foreign_qdisc_preserved.json", {
        "kernel": os.uname().release, "foreign_kind": kind, "status": rec.status.value, "notes": rec.notes,
        "before": before, "after": after, "transcript": rec.tc_transcript,
    })
    assert rec.status == S.FAILED and "non-default root qdisc" in rec.notes
    assert json.dumps(after, sort_keys=True) == raw_before          # identical state
    assert not any(is_mutation(c["argv"]) for c in rec.tc_transcript), \
        "a mutating tc command was issued against a foreign root"
    assert b.rollback(rec) is rec                                     # nothing applied -> no-op
    assert json.dumps(tc_state(), sort_keys=True) == raw_before


# ----------------------------------------------------------------------------
# ProbeExecutor on the real kernel: happy path, SLO-breach abort, kill switch
# ----------------------------------------------------------------------------

def _executor(tmp_path, fetch, kill_file=None):
    safety = SafetyController(approved_namespaces=[SRC], max_blast_radius=1.0, max_sla_impact=1.0,
                              kill_switch_file=kill_file or str(tmp_path / "KILL"))
    return ProbeExecutor.live_linux(
        safety=safety,
        resolver=StaticMapResolver({"svc-tgt": IP["tgt"], "svc-ctl": IP["ctl"]}),
        allowed_subnets=[SUBNET], budget=ProbeBudget(5, 600.0),
        slo_guard=SLOGuard([SLISpec("p99", "q", 1.0)], fetch),
        namespace_label=SRC, sandbox_namespace=SRC,
        backend_kwargs={"measurer_factory": fast_measurer, "tcp_port": TCP_PORT,
                        "tcp_measurer_factory": fast_tcp_measurer, "watchdog_state_dir": str(tmp_path),
                        "watchdog_margin_s": 5.0, "rollback_backoff_s": 0.1},
        install_signal_handlers=False,
    )


def _req(**kw):
    cand = InterventionCandidate("svc-tgt", "latency", "LATENCY", 100.0, 0.0)
    cost = InterventionCost(cand, 0.01, 0.001, 20.0, 0.1, 1.0, 0.5, 1.0, 0.1, 0.5, True, "AUTONOMOUS")
    base = dict(incident_id="inc-live", candidate=cand, cost=cost, namespace=SRC, source_service="svc-src",
                destination_service="svc-tgt", control_service="svc-ctl", observation_s=4.0, poll_interval_s=1.0)
    base.update(kw)
    return ProbeRequest(**base)


def test_probe_executor_real_kernel_completes_and_restores(tmp_path):
    before = tc_state()
    ex = _executor(tmp_path, lambda q: [0.1])
    out = ex.run(_req(), lambda services, window_s: {s: [1, 2, 3] for s in services})
    art("executor_happy_path.json", {"kernel": os.uname().release, "summary": out.summary(),
                                     "slo_trace": out.slo_trace, "transcript": out.network_record.tc_transcript})
    assert out.status == P.COMPLETED, out.reason
    assert out.rollback_verified is True and out.verification_measured is True
    assert same_state(before, tc_state())


def test_probe_executor_real_kernel_slo_breach_aborts_and_restores(tmp_path):
    before = tc_state()
    calls = {"n": 0}

    def fetch(q):
        calls["n"] += 1
        return [0.1] if calls["n"] < 3 else [3.0]
    ex = _executor(tmp_path, fetch)
    out = ex.run(_req(observation_s=30.0), lambda services, window_s: {s: [1] for s in services})
    art("slo_guard_abort_trace.json", {
        "kernel": os.uname().release, "summary": out.summary(), "slo_trace": out.slo_trace,
        "state_before": before, "state_after": tc_state(), "transcript": out.network_record.tc_transcript,
    })
    assert out.status == P.ABORTED_SLO and "SLO_BREACH" in out.reason
    assert out.rollback_verified is True and same_state(before, tc_state())
    assert out.observations == {}


def test_probe_executor_real_kernel_kill_switch_file_aborts(tmp_path):
    before = tc_state()
    kill = str(tmp_path / "KILL")
    calls = {"n": 0}

    def fetch(q):
        calls["n"] += 1
        if calls["n"] == 2:
            open(kill, "w").write("operator stop")
        return [0.1]
    out = _executor(tmp_path, fetch, kill).run(_req(observation_s=30.0), lambda services, window_s: {})
    assert out.status == P.ABORTED_KILL_SWITCH and same_state(before, tc_state())


def test_real_rollback_failure_is_detected_by_state_comparison(tmp_path):
    """Someone replaces our root while a rule is active: rollback must NOT report ROLLED_BACK."""
    b = new_backend(tmp_path, rollback_retries=2)
    rec = make_record(dest=IP["tgt"], control=IP["ctl"])
    b.apply(rec, token_for(rec, SRC, backend=b))
    assert rec.status == S.APPLIED
    sh("ip", "netns", "exec", SRC, "tc", "qdisc", "del", "dev", "eth0", "root")
    if sh("ip", "netns", "exec", SRC, *FOREIGN_CANDIDATES[0], check=False).returncode != 0:
        for a in list(b._active.values()):
            a.watchdog.disarm()
        pytest.skip("tbf unavailable")
    foreign = tc_state()
    with pytest.raises(RollbackFailedError):
        b.rollback(rec)
    assert rec.status == S.ROLLBACK_FAILED and rec.rollback_verified is False
    assert json.dumps(tc_state(), sort_keys=True) == json.dumps(foreign, sort_keys=True)   # foreign root untouched
    for a in list(b._active.values()):                       # the helper must not outlive the test
        a.watchdog.disarm()
