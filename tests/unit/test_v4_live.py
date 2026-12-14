"""Unit tests for the v4 live harness (fake runners only; no podman/tc)."""
import importlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, ROOT)
M = importlib.import_module("v4_live_matrix")
C = importlib.import_module("v4_live_collect")
S = importlib.import_module("v4_live_stack")
P = importlib.import_module("v4_power")

FAST = {"pre_s": 4, "fault_s": 10, "post_s": 4, "gap_s": 1, "interval_s": 2.0}


def make(tmp_path, runs, **envkw):
    env = M.DryRunEnv(**envkw)
    info = C.inspect_containers(env.runner)
    m = M.Matrix(runs, str(tmp_path), env.runner, env.reader, info, timing=FAST, sleep=lambda s: None,
                 probe=lambda ip, p: (5.0, 200), log=lambda *a: None)
    m.meta = {}
    return env, m


def test_matrix_deterministic_and_balanced():
    a, b = M.generate_matrix(7, 3), M.generate_matrix(7, 3)
    assert a == b and a != M.generate_matrix(8, 3)
    treated = [r for r in a if r["arm"] == "treated"]
    assert len(treated) == 3 * len(M.FAULTS) * len(M.TARGETS)
    assert sum(r["arm"] == "null" for r in a) == 3 * 4
    for r in a:
        assert r["control_service"] != r["target"]
        assert not M.related(r["target"], r["control_service"])
    assert all(len(M.CALLERS[t]) <= 3 for t in M.TARGETS)
    assert all(x["target"] != y["target"] for x, y in zip(a, a[1:]))


def test_every_target_has_control_candidate():
    assert all(M.control_candidates(t) for t in M.TARGETS)


def test_dry_run_all_arms_restore_state(tmp_path):
    runs = [r for r in M.generate_matrix(1, 1) if r["fault"] in ("latency", "cpu", "memory", "none", "loss")][:12]
    runs = M.pilot_runs(M.generate_matrix(1, 2)) + runs[:4]
    env, m = make(tmp_path, runs)
    assert m.run_all(force_load=True) == 0
    assert all(r["status"] == "done" and r["rollback_verified"] for r in m.runs)
    assert not m.injector.verify_all_clean()
    assert m.meta["host_qdisc_unchanged"]
    # tc was only ever invoked through nsenter with a container pid; host `tc` is show-only
    for cmd in env.log:
        if cmd[0] == "tc":
            assert cmd == ["tc", "qdisc", "show"]
        if cmd[0] == "nsenter":
            assert int(cmd[2]) >= 1000 and cmd[3] == "-n"
    assert any("netem" in c for c in env.log), "latency fault should have installed netem"
    assert any(c[:2] == ["podman", "update"] for c in env.log)
    man = json.load(open(m.manifest_path))
    assert len(man["runs"]) == len(runs) and os.path.exists(tmp_path / man["runs"][0]["metrics_csv"])


def test_fault_active_during_window(tmp_path):
    runs = [r for r in M.generate_matrix(3, 1) if r["fault"] == "latency"][:1]
    env, m = make(tmp_path, runs)
    seen = []
    orig = m.injector.apply

    def spy(run):
        st = orig(run)
        seen.append(not m.injector.tc_clean(run["target"]))
        return st
    m.injector.apply = spy
    m.run_all(force_load=True)
    assert seen == [True]


def test_rollback_failure_triggers_kill_switch(tmp_path):
    runs = [r for r in M.generate_matrix(3, 1) if r["fault"] == "latency"][:3]
    env, m = make(tmp_path, runs, fail_root_del=True)
    assert m.run_all(force_load=True) == 3
    assert m.runs[0]["status"] == "killed"
    assert m.runs[1]["status"] == "pending"      # matrix aborted
    assert m.safety._kill_switch_activated


def test_host_qdisc_drift_detected(tmp_path):
    runs = [r for r in M.generate_matrix(3, 1) if r["arm"] == "null"][:1]
    env, m = make(tmp_path, runs, host_qdisc_drift=True)
    assert m.run_all(force_load=True) == 6
    assert m.meta["host_qdisc_unchanged"] is False


def test_busy_host_refuses(tmp_path):
    env, m = make(tmp_path, M.generate_matrix(1, 1)[:1])
    env.reader = lambda p: "40.0 30.0 20.0 1/1 1\n" if p == "/proc/loadavg" else M.DryRunEnv.reader(env, p)
    m.reader = env.reader
    assert m.run_all() == 4


def test_safety_denies_unapproved_target(tmp_path):
    runs = [dict(M.generate_matrix(1, 1)[0], fault="cpu", target="frontend", arm="treated",
                 params=M.FAULT_PARAMS["cpu"])]
    env, m = make(tmp_path, runs)
    with pytest.raises(M.SafetyDenied):
        m.injector.gate(runs[0])


def test_backend_refuses_host_pid():
    from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend
    with pytest.raises(ValueError):
        LinuxTcNetemBackend(container_pid=1)


def test_collector_parsers():
    env = M.DryRunEnv()
    info = C.inspect_containers(env.runner)
    assert info["frontend"]["ip"].startswith("10.89") and len(info) == len(C.SERVICES)
    assert C.read_netdev(1000, env.reader)["rx_bytes"] == 100
    assert C.read_cgroup_stats(C.cgroup_dir("id00", env.reader), env.reader)["nr_throttled"] == 0


def test_ledger_register_dedupes(tmp_path):
    p = str(tmp_path / "l.txt")
    assert S.register("container", ["riftv4-a", "riftv4-b"], p) == ["container riftv4-a", "container riftv4-b"]
    assert S.register("container", ["riftv4-a"], p) == []


def test_power_mcnemar_monotone_and_target():
    n1 = P.n_mcnemar(delta=0.15, psi=0.30)
    n2 = P.n_mcnemar(delta=0.25, psi=0.30)
    assert n2 < n1
    pw = P.mc_power(n1, p_obs=0.45, p_int=0.60, psi=0.30, sims=1500, seed=1)
    assert 0.65 < pw < 0.95   # analytic normal approx is near nominal 0.8


def test_backend_rollback_deletes_filter_by_prio_not_match(tmp_path):
    """Live pilot bug: `tc filter del ... u32 match ...` is rejected by tc, which failed every rollback."""
    from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend
    from src.rift.intervention.network_intervention import NetworkInterventionRecord as R, NetworkInterventionStatus as St
    cmds = []

    def runner(cmd, timeout=10):
        cmds.append(cmd)
        if "filter" in cmd and "del" in cmd and ("match" in cmd or "u32" in cmd):
            return C.Result(2, b"", b"Error: Cannot flush filters with protocol, handle or kind set.")
        return C.Result(0, b"qdisc netem 12: parent 1:2" if "show" in cmd else b"", b"")
    be = LinuxTcNetemBackend(container_pid=4242, runner=runner)
    r = R("x", "a", "b", "10.0.0.2", "eth0", 100, 5, 0, "2:", "1:")
    be.apply(r)
    be.verify(r)
    assert be.rollback(r).status == St.ROLLED_BACK
    fdel = [c for c in cmds if "filter" in c and "del" in c][0]
    assert "prio" in fdel and "match" not in fdel
    fadd = [c for c in cmds if "filter" in c and "add" in c][0]
    assert fadd[fadd.index("prio") + 1] == "2"


def test_backend_second_band_tolerates_existing_root_exclusivity_error():
    """Live pilot bug: tc says 'Exclusivity flag on, cannot modify' (not 'exists') for the 2nd band root add."""
    from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend
    from src.rift.intervention.network_intervention import NetworkInterventionRecord as R, NetworkInterventionStatus as St
    root = {"on": False}

    def runner(cmd, timeout=10):
        if "prio" in cmd and "qdisc" in cmd and "add" in cmd and "root" in cmd:
            if root["on"]:
                return C.Result(2, b"", b"Error: Exclusivity flag on, cannot modify")
            root["on"] = True
        return C.Result(0, b"", b"")
    be = LinuxTcNetemBackend(container_pid=4242, runner=runner)
    r1 = R("a", "s", "d1", "10.0.0.2", "eth0", 100, 5, 0, "1:", "1:")
    r2 = R("b", "s", "d2", "10.0.0.3", "eth0", 100, 5, 0, "2:", "1:")
    assert be.apply(r1).status == St.APPLIED and be.apply(r2).status == St.APPLIED
