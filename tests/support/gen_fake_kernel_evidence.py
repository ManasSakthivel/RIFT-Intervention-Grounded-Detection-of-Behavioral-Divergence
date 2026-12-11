"""Generate FAKE-KERNEL evidence files (macOS or any OS).

    python -m tests.support.gen_fake_kernel_evidence OUT_DIR

Runs the real ProbeExecutor / LinuxTcNetemBackend / ttl_watchdog code against the
in-repo FakeKernel test double and dumps what it recorded.  Everything written here
is labelled ``FAKE_KERNEL``: it documents command sequences and state handling of
the code under test, NOT the behaviour of a real kernel.
"""
from __future__ import annotations

import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict

from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend  # noqa: F401  (backend under test)
from src.rift.intervention.budget import ProbeBudget
from src.rift.intervention.destination import StaticMapResolver
from src.rift.intervention.probe_executor import ProbeExecutor, ProbeRequest
from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost
from src.rift.safety.safety import SafetyController
from src.rift.safety.slo_guard import SLISpec, SLOGuard
from tests.support.builders import CONTROL_IP, NS, SRC_IP, SUBNET, TARGET_IP, WatchdogFactory, new_backend, new_kernel
from tests.support.fake_tc import FakeKernel

HERE = os.path.dirname(os.path.abspath(__file__))


def provenance() -> Dict[str, Any]:
    return {
        "provenance": "FAKE_KERNEL (tests/support/fake_tc.py) - NOT kernel evidence",
        "os": f"{platform.system()} {platform.release()} {platform.machine()}",
        "uname": " ".join(getattr(platform.uname(), a) for a in ("system", "release", "version", "machine")),
        "python": sys.version.split()[0],
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def _dump(path: str, obj: Any) -> None:
    with open(path, "w") as fh:
        json.dump(obj, fh, indent=2, sort_keys=True, default=str)
        fh.write("\n")


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, d: float) -> None:
        self.t += d


def _request(**kw: Any) -> ProbeRequest:
    cand = InterventionCandidate("svc-a", "latency", "LATENCY", 100.0, 0.0)
    cost = InterventionCost(cand, 0.01, 0.001, 30.0, 0.1, 1.0, 0.5, 1.0, 0.1, 0.5, True, "AUTONOMOUS")
    base = dict(incident_id="inc-evidence", candidate=cand, cost=cost, namespace=NS, source_service="svc-src",
                destination_service="svc-a", control_service="svc-ctl", observation_s=4.0, poll_interval_s=1.0)
    base.update(kw)
    return ProbeRequest(**base)


def _executor(tmp: str, fetch) -> Any:
    kernel = new_kernel()
    clock = _Clock()
    calls = {"n": 0}

    def counting(q: str):
        calls["n"] += 1
        return fetch(q, calls["n"])

    safety = SafetyController(approved_namespaces=[NS], approved_targets={"svc-a"},
                              kill_switch_file=os.path.join(tmp, "KILL"))
    ex = ProbeExecutor(
        new_backend(kernel, WatchdogFactory()), safety,
        StaticMapResolver({"svc-a": TARGET_IP, "svc-ctl": CONTROL_IP}), [SUBNET], ProbeBudget(5, 1000.0),
        slo_guard=SLOGuard([SLISpec("p99_latency_s", "q_p99", 1.0)], counting),
        clock=clock.now, sleep=clock.sleep, install_signal_handlers=False,
    )
    return kernel, ex


def gen_happy_path(out: str, tmp: str) -> None:
    kernel, ex = _executor(tmp, lambda q, n: [0.1])
    before = kernel.state()
    res = ex.run(_request(), lambda services, window_s: {s: [1, 2, 3] for s in services})
    after = kernel.state()
    nr = res.network_record
    _dump(os.path.join(out, "tc_transcript_happy_path.json"), {
        **provenance(), "status": res.status.value, "reason": res.reason,
        "executor_commands_incl_reads": [e for e in kernel.log],
        "backend_transcript": nr.tc_transcript if nr else None,
    })
    _dump(os.path.join(out, "tc_state_before_after_happy_path.json"), {
        **provenance(), "before": before, "after": after, "equal": before == after,
        "rollback_verified": res.rollback_verified,
    })
    _dump(os.path.join(out, "rtt_target_vs_control_fake.json"), {
        **provenance(), "note": "RTTs are SYNTHESISED by the fake kernel from the netem state it holds; "
                                "this shows the verdict arithmetic, not a measurement of a network.",
        "measurement": nr.measurement if nr else None,
    })


def gen_slo_abort(out: str, tmp: str) -> None:
    kernel, ex = _executor(tmp, lambda q, n: [0.1] if n <= 2 else [9.0])
    before = kernel.state()
    res = ex.run(_request(observation_s=10.0), lambda services, window_s: {s: [1] for s in services})
    _dump(os.path.join(out, "slo_guard_abort_trace_fake.json"), {
        **provenance(), "status": res.status.value, "reason": res.reason,
        "slo_trace": res.slo_trace, "rollback_verified": res.rollback_verified,
        "state_equal_after": kernel.state() == before,
    })


def gen_sigkill(out: str, tmp: str) -> None:
    state = os.path.join(tmp, "kernel.json")
    FakeKernel(state_path=state, source_ip=SRC_IP, base_rtt_ms={TARGET_IP: 1.0, CONTROL_IP: 1.0})
    kernel = FakeKernel(state_path=state)
    before = kernel.state()
    ttl, margin = 2.0, 1.0
    proc = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "controller_script.py"), state, tmp, str(ttl), str(margin)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    wd_pid = None
    trace: Dict[str, Any] = {**provenance(), "ttl_s": ttl, "margin_s": margin}
    try:
        line = proc.stdout.readline()
        _, status, pid, log_path = line.split()
        wd_pid = int(pid)
        trace["state_applied"] = kernel.state()
        t_kill = time.time()
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=5)
        trace["controller_returncode"] = proc.returncode
        while time.time() < t_kill + ttl + margin + 6 and kernel.state() != before:
            time.sleep(0.1)
        trace["restored_after_s"] = round(time.time() - t_kill, 2)
        trace["state_equals_before"] = kernel.state() == before
        time.sleep(0.5)
        with open(log_path) as fh:
            trace["watchdog_events"] = [json.loads(x) if x.strip().startswith("{") else x.strip() for x in fh if x.strip()]
    finally:
        if proc.poll() is None:
            proc.kill()
        if wd_pid:
            try:
                os.kill(wd_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    trace["state_before"] = before
    _dump(os.path.join(out, "sigkill_watchdog_trace_fake.json"), trace)


def main() -> int:
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        gen_happy_path(out, os.path.join(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        gen_slo_abort(out, tmp)
    with tempfile.TemporaryDirectory() as tmp:
        gen_sigkill(out, tmp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
