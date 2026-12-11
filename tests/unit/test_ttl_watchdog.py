"""TTL watchdog: deadline cleanup, foreign-root safety, SIGKILL of the controller.

The watchdog helper and backend are the real code; only the kernel is the
FakeKernel (shared with the helper process through a state file).  Real-kernel
behaviour is covered by tests/integration/test_linux_netns.py (SKIPPED here).
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time

import pytest

from src.rift.intervention import ttl_watchdog
from tests.support.builders import NS, WatchdogFactory, new_backend, new_kernel
from tests.support.fake_tc import FakeKernel, foreign_htb_root
from tests.support.tokens import make_record, token_for

HERE = os.path.dirname(os.path.abspath(__file__))
SUPPORT = os.path.join(HERE, "..", "support")


def _runner(kernel):
    def run(argv):
        r = kernel(argv, 10.0)
        return r.returncode, r.stdout, r.stderr
    return run


def _spec(tmp_path, deadline, wrap=()):
    return {"wrap": list(wrap), "dev": "eth0", "tc_bin": "tc", "deadline_epoch": deadline,
            "disarm_file": str(tmp_path / "disarm"), "log_file": str(tmp_path / "wd.jsonl"), "retries": 3}


def _events(path):
    return [json.loads(l)["event"] for l in open(path) if l.strip()]


class FakeTime:
    def __init__(self, t=1000.0):
        self.t = t

    def now(self):
        return self.t

    def sleep(self, d):
        self.t += d


def _apply_rule(kernel):
    b = new_backend(kernel)
    rec = make_record()
    b.apply(rec, token_for(rec, NS))
    return b, rec


def test_deadline_removes_rift_root_and_restores_default_state():
    k = new_kernel()
    before = k.state()
    _apply_rule(k)
    assert k.state() != before
    ft = FakeTime()
    import tempfile, pathlib
    d = pathlib.Path(tempfile.mkdtemp())
    res = ttl_watchdog.watch(_spec(d, ft.t + 5), _runner(k), ft.now, ft.sleep)
    assert res == "CLEANED" and k.state() == before
    ev = _events(str(d / "wd.jsonl"))
    assert ev[0] == "ARMED" and "EXPIRED" in ev and ev[-1] == "CLEANED"


def test_no_action_before_deadline_and_disarm_stops_cleanly(tmp_path):
    k = new_kernel()
    _apply_rule(k)
    state = k.state()
    ft = FakeTime()
    spec = _spec(tmp_path, ft.t + 100)
    calls = {"n": 0}

    def sleep(d):
        calls["n"] += 1
        if calls["n"] == 3:
            open(spec["disarm_file"], "w").close()
        ft.sleep(d)
    assert ttl_watchdog.watch(spec, _runner(k), ft.now, sleep) == "DISARMED"
    assert k.state() == state                       # rule untouched before deadline
    assert [m for m in k.tc_mutation_labels() if m.startswith("del:")] == []


def test_watchdog_never_deletes_a_foreign_root(tmp_path):
    k = new_kernel(initial_qdisc=[foreign_htb_root()])
    ft = FakeTime()
    res = ttl_watchdog.watch(_spec(tmp_path, ft.t + 1), _runner(k), ft.now, ft.sleep)
    assert res == "CLEANED"                          # nothing of ours present
    assert k.tc_mutations() == [] and k.state()["qdisc"] == [foreign_htb_root()]
    assert "no_rift_root" in _events(str(tmp_path / "wd.jsonl"))


def test_watchdog_reports_failure_when_delete_does_not_take_effect(tmp_path):
    k = new_kernel()
    _apply_rule(k)
    k.fail_on("del:root_prio", persist=True, rc=2, stderr="busy")
    ft = FakeTime()
    res = ttl_watchdog.watch(_spec(tmp_path, ft.t + 1), _runner(k), ft.now, ft.sleep)
    assert res == "CLEANUP_FAILED"
    assert _events(str(tmp_path / "wd.jsonl"))[-1] == "CLEANUP_FAILED"


def test_watchdog_unreadable_state_is_failure_not_success(tmp_path):
    k = new_kernel()
    _apply_rule(k)
    k.fail_on("show:qdisc", rc=1, stderr="nope", persist=True)
    ft = FakeTime()
    assert ttl_watchdog.watch(_spec(tmp_path, ft.t + 1), _runner(k), ft.now, ft.sleep) == "CLEANUP_FAILED"


def test_arm_requires_positive_ttl_and_helper_reporting_armed(tmp_path):
    with pytest.raises(ttl_watchdog.WatchdogError):
        ttl_watchdog.arm([], "eth0", 0, state_dir=str(tmp_path))
    with pytest.raises(ttl_watchdog.WatchdogError):
        ttl_watchdog.arm([], "eth0", 5, state_dir=str(tmp_path), python="/nonexistent/python")


def test_backend_arms_watchdog_before_first_mutation_and_refuses_if_it_cannot():
    k = new_kernel()
    at_arm = {}

    def arm(**kw):
        at_arm["mutations"] = list(k.tc_mutations())
        at_arm["ttl"] = kw["ttl_s"]
        return WatchdogFactory()(**kw)
    b = new_backend(k, arm_watchdog=arm, watchdog_margin_s=10.0)
    rec = make_record()
    b.apply(rec, token_for(rec, NS, max_lifetime_s=30.0))
    assert at_arm["mutations"] == [] and at_arm["ttl"] == 40.0

    k2 = new_kernel()

    def broken(**kw):
        raise ttl_watchdog.WatchdogError("cannot start")
    rec2 = make_record()
    out = new_backend(k2, arm_watchdog=broken).apply(rec2, token_for(rec2, NS))
    assert out.status.value == "FAILED" and "watchdog could not be armed" in out.notes
    assert k2.tc_mutations() == []


def test_sigkill_of_controller_watchdog_restores_state_within_ttl(tmp_path):
    """Real watchdog helper process + real backend; SIGKILL the controller; fake kernel state file."""
    state = str(tmp_path / "kernel.json")
    FakeKernel(state_path=state, source_ip="10.200.0.1",
               base_rtt_ms={"10.200.0.2": 1.0, "10.200.0.3": 1.0})
    kernel = FakeKernel(state_path=state)
    before = kernel.state()
    ttl, margin = 2.0, 1.0
    proc = subprocess.Popen(
        [sys.executable, os.path.join(SUPPORT, "controller_script.py"), state, str(tmp_path), str(ttl), str(margin)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    wd_pid = None
    try:
        line = proc.stdout.readline()
        assert line.startswith("APPLIED"), (line, proc.stderr.read() if proc.poll() is not None else "")
        _, status, pid, log_path = line.split()
        wd_pid = int(pid)
        assert status == "APPLIED"
        t_kill = time.time()
        assert kernel.state() != before                      # rule is installed
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=5)
        assert proc.returncode == -signal.SIGKILL
        os.kill(wd_pid, 0)                                   # helper survived the controller's death
        assert kernel.state() != before                      # nothing restored yet (controller dead)
        deadline = t_kill + ttl + margin + 6.0
        while time.time() < deadline and kernel.state() != before:
            time.sleep(0.1)
        elapsed = time.time() - t_kill
        assert kernel.state() == before, "watchdog did not restore state"
        assert elapsed <= ttl + margin + 3.0, f"restored after {elapsed:.1f}s, TTL+margin={ttl + margin}s"
        for _ in range(50):                                  # helper writes CLEANED just after the fix
            ev = _events(log_path)
            if ev[-1] in ("CLEANED", "CLEANUP_FAILED"):
                break
            time.sleep(0.1)
        assert ev[0] == "ARMED" and "EXPIRED" in ev and ev[-1] == "CLEANED"
    finally:
        if proc.poll() is None:
            proc.kill()
        if wd_pid:
            try:
                os.kill(wd_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
