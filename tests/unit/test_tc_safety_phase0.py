"""Phase 0 safety tests (S-1, S-2, S-5). Uses a FAKE tc runner only; never runs real tc."""
import subprocess
from types import SimpleNamespace

import networkx as nx
import pytest

from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend
from src.rift.intervention.network_intervention import (
    NetworkInterventionEngine,
    NetworkInterventionRecord,
    NetworkInterventionStatus,
)
from src.rift.pipeline.e2e_runner import MockTelemetry, RIFTEndToEndRunner
from src.rift.safety.safety import SafetyController, SafetyDecision

NS = "rift-eval-test"


class FakeTc:
    """Records commands; returncode decided by `fail` predicate."""

    def __init__(self, fail=None):
        self.cmds = []
        self.fail = fail or (lambda cmd: None)

    def __call__(self, cmd, timeout=10):
        self.cmds.append(list(cmd))
        err = self.fail(cmd)
        if err:
            return subprocess.CompletedProcess(cmd, 2, b"", err.encode())
        return subprocess.CompletedProcess(cmd, 0, b"", b"")


def rec(i, band, ip="10.1.0.%d"):
    return NetworkInterventionRecord(
        record_id=f"r{i}", source_service="a", destination_service="b",
        destination_ip=ip % i, interface="eth0", latency_ms=100.0,
        jitter_ms=5.0, packet_loss_pct=0.0, tc_handle=f"{band}:", tc_parent="1:",
    )


def is_root_del(cmd):
    return "root" in cmd and "del" in cmd


def backend(fake):
    return LinuxTcNetemBackend(sandbox_namespace=NS, runner=fake)


# ---- S-2 -------------------------------------------------------------------
def test_backend_rollback_reports_failure_on_nonzero_exit():
    fake = FakeTc()
    b = backend(fake)
    r = b.apply(rec(1, 1))
    assert r.status == NetworkInterventionStatus.APPLIED
    fake.fail = lambda cmd: "RTNETLINK answers: Invalid argument" if "filter" in cmd and "del" in cmd else None
    out = b.rollback(r)
    assert out.status == NetworkInterventionStatus.ROLLBACK_FAILED
    assert "Invalid argument" in out.notes
    assert out.t_rolled_back is None
    # remains tracked for retry
    assert r.record_id in b._active


def test_backend_rollback_success_when_all_zero():
    fake = FakeTc()
    b = backend(fake)
    r = b.apply(rec(1, 1))
    assert b.rollback(r).status == NetworkInterventionStatus.ROLLED_BACK
    assert not b._active


def test_engine_rollback_reports_failure_on_nonzero_exit(monkeypatch):
    eng = NetworkInterventionEngine(dry_run=True)
    r = eng.apply(rec(1, 1))
    eng.dry_run = False
    eng.sandbox_namespace = NS
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, b"", b"boom")

    monkeypatch.setattr(subprocess, "run", fake_run)
    out = eng.rollback(r)
    assert out.status == NetworkInterventionStatus.ROLLBACK_FAILED
    assert all(c[:3] == ["ip", "netns", "exec"] for c in calls)


# ---- S-5 -------------------------------------------------------------------
def test_rollback_keeps_shared_root_while_sibling_active():
    fake = FakeTc()
    b = backend(fake)
    r1, r2 = b.apply(rec(1, 1)), b.apply(rec(2, 2))
    fake.cmds.clear()
    assert b.rollback(r1).status == NetworkInterventionStatus.ROLLED_BACK
    assert not any(is_root_del(c) for c in fake.cmds)
    fake.cmds.clear()
    assert b.rollback(r2).status == NetworkInterventionStatus.ROLLED_BACK
    assert sum(is_root_del(c) for c in fake.cmds) == 1


def test_second_band_apply_tolerates_existing_root():
    def fail(cmd):
        return "RTNETLINK answers: File exists" if "root" in cmd and "add" in cmd and b_state["n"] else None

    b_state = {"n": 0}
    fake = FakeTc(fail)
    b = backend(fake)
    assert b.apply(rec(1, 1)).status == NetworkInterventionStatus.APPLIED
    b_state["n"] = 1
    assert b.apply(rec(2, 2)).status == NetworkInterventionStatus.APPLIED


def test_verify_runs_inside_namespace():
    fake = FakeTc()
    b = backend(fake)
    r = b.apply(rec(1, 1))
    fake.cmds.clear()
    b.verify(r)
    assert fake.cmds[0][:3] == ["ip", "netns", "exec"]


# ---- S-1 -------------------------------------------------------------------
def _graph():
    g = nx.DiGraph()
    g.add_edges_from([("a", "b"), ("b", "c")])
    return g


def _runner(**kw):
    return RIFTEndToEndRunner(MockTelemetry(seed=1), ["a", "b", "c"], _graph(), **kw)


def test_live_runner_without_controller_raises():
    with pytest.raises(ValueError):
        _runner(dry_run=False, namespace=NS)


def test_live_runner_rejects_unapproved_namespace():
    sc = SafetyController(approved_namespaces=[NS])
    for ns in (None, "default", "prod", "rift-eval-other"):
        with pytest.raises(ValueError):
            _runner(dry_run=False, safety_controller=sc, namespace=ns)


def test_live_runner_uses_linux_backend_only():
    fake = FakeTc()
    sc = SafetyController(approved_namespaces=[NS])
    r = _runner(dry_run=False, safety_controller=sc, namespace=NS,
                tc_backend=backend(fake))
    assert isinstance(r._intervention_engine, LinuxTcNetemBackend)
    assert r._safety_checker is sc


def _ic(svc="a", ed=5.0, br=0.01, sla=0.001):
    cand = SimpleNamespace(service_id=svc, target_value=100.0)
    return SimpleNamespace(candidate=cand, execution_duration_s=ed,
                           blast_radius=br, sla_impact=sla)


def test_live_gate_refuses_and_approves():
    fake = FakeTc()
    sc = SafetyController(approved_namespaces=[NS], approved_targets={"a"})
    r = _runner(dry_run=False, safety_controller=sc, namespace=NS,
                tc_backend=backend(fake), service_ips={"a": "10.0.0.5", "b": "10.0.0.6"})
    dummy = rec(1, 1)
    assert r._live_gate(_ic("a"), dummy) is None
    assert "decision=SAFE_ABORT" in r._live_gate(_ic("b"), dummy)
    r._cumulative_ed_s = 0.0
    r.service_ips.pop("a")
    assert "no resolved destination IP" in r._live_gate(_ic("a"), dummy)
    # budget exceeded -> refused
    r.service_ips["a"] = "10.0.0.5"
    assert r._live_gate(_ic("a", ed=10_000.0), dummy) is not None
    # kill switch -> refused
    sc.activate_kill_switch()
    assert r._live_gate(_ic("a"), dummy) is not None
    assert fake.cmds == []  # gate itself never issues tc


def test_live_run_end_to_end_only_fake_tc_and_always_rolls_back():
    fake = FakeTc()
    sc = SafetyController(approved_namespaces=[NS])
    ips = {s: f"10.0.0.{i + 1}" for i, s in enumerate(["a", "b", "c"])}
    r = _runner(dry_run=False, safety_controller=sc, namespace=NS,
                tc_backend=backend(fake), service_ips=ips)
    try:
        r.run()
    except Exception:
        pass  # pipeline outcome is irrelevant; invariants below are not
    # every tc command went through the namespace wrapper (fake runner only)
    assert all(c[:3] == ["ip", "netns", "exec"] for c in fake.cmds)
    # nothing left applied
    assert not r._intervention_engine._active
