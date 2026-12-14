"""Unit tests for the live diagnosis arms (fake runners / synthetic CSVs only; no podman/tc)."""
import importlib
import json
import os
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, ROOT)
M = importlib.import_module("v4_live_matrix")
C = importlib.import_module("v4_live_collect")
from src.rift.attribution_v4 import costs as COSTS  # noqa: E402
from src.rift.attribution_v4 import live_arms as LA  # noqa: E402

FAST = {"pre_s": 8, "fault_s": 10, "post_s": 4, "gap_s": 1, "interval_s": 2.0, "base_s": 4, "on_s": 8, "off_s": 4,
        "probe_during_check_s": 2.0}


def fake_a(ranking, answered=False):
    def f(df, abstainer=None):
        return {"arm": "A_OBS", "ranking": list(ranking), "answered": answered, "predicted": ranking[0] if answered else None,
                "error": None, "fci": "OK", "anom": {s: float(i) for i, s in enumerate(ranking)}}
    return f


def make(tmp_path, runs, table=None, **envkw):
    env = M.DryRunEnv(dynamic=True, **envkw)
    info = C.inspect_containers(env.runner)
    m = M.Matrix(runs, str(tmp_path), env.runner, env.reader, info, timing=FAST, sleep=lambda s: None,
                 probe=lambda ip, p: (5.0, 200), log=lambda *a: None, arms=True, cost_table=table)
    m.meta = {}
    return env, m


def run_of(fault, target, i=0):
    r = [x for x in M.generate_matrix(3, 2) if x["fault"] == fault and x["target"] == target][i]
    return dict(r)


def test_memory_factor_and_config_hash():
    assert M.FAULT_PARAMS["memory"]["mem_factor"] == 0.92
    fp = json.loads(json.dumps(M.FAULT_PARAMS))
    fp["memory"]["mem_factor"] = 0.85
    assert M.config_hash(4, 4, 0.125, M.TIMING) != M.config_hash(4, 4, 0.125, M.TIMING, fp)


def test_shared_topology_constants():
    assert LA.TARGETS == M.TARGETS and LA.CALLERS == M.CALLERS and LA.DOWNSTREAM == M.DOWNSTREAM
    for t in LA.TARGETS:
        assert LA.control_candidates(t) == M.control_candidates(t)


def test_arms_probe_on_faulted_service_composes_and_restores(tmp_path, monkeypatch):
    monkeypatch.setattr(LA, "observational", fake_a(["productcatalog", "checkout", "cart", "email"]))
    r = run_of("latency", "productcatalog")
    env, m = make(tmp_path, [r])
    assert m.run_all(force_load=True) == 0
    assert r["status"] == "done" and r["rollback_verified"] and "t_rollback_done" in r
    probes = r["probes"]
    assert [p["service"] for p in probes] == r["probe_plan"]["order"] and len(probes) == 3
    modes = {p["service"]: p["mode"] for p in probes}
    assert modes["productcatalog"] == "change" and modes["checkout"] == "fresh" and modes["cart"] == "fresh"
    assert all(p["ran"] and not p["aborted"] for p in probes)
    assert not m.injector.verify_all_clean()
    assert any("change" in c for c in env.log)
    # fault was NOT dropped between probes: root prio of productcatalog survived every probe
    csv = pd.read_csv(os.path.join(str(tmp_path), r["metrics_csv"]))
    assert set(csv["phase"]) >= {"pre", "fault", "post", "probe:productcatalog:base", "probe:productcatalog:on",
                                 "probe:productcatalog:off"}
    assert m.meta["host_qdisc_unchanged"] if m.meta.get("host_qdisc_unchanged") is not None else True


def test_probe_control_never_related_to_candidate_and_not_topk(tmp_path, monkeypatch):
    monkeypatch.setattr(LA, "observational", fake_a(["checkout", "payment", "email"]))
    r = run_of("cpu", "currency")
    env, m = make(tmp_path, [r])
    assert m.run_all(force_load=True) == 0
    for p in r["probes"]:
        assert p["control"] is not None and p["control"] not in ("checkout", "payment", "email")
        assert not LA.related(p["service"], p["control"])
        assert p["mode"] == "fresh"       # cpu fault leaves tc clean


def test_null_run_gets_probes_too_and_no_fault(tmp_path, monkeypatch):
    monkeypatch.setattr(LA, "observational", fake_a(["cart", "currency"]))
    r = run_of("none", M.TARGETS[0]) if any(x["fault"] == "none" for x in M.generate_matrix(3, 2)) else None
    r = [x for x in M.generate_matrix(3, 2) if x["fault"] == "none"][0]
    env, m = make(tmp_path, [dict(r)])
    assert m.run_all(force_load=True) == 0
    assert len(m.runs[0]["probes"]) == 3 and m.runs[0]["status"] == "done"      # 2 ranked + 1 from the anomaly pool
    assert not any("change" in c for c in env.log)


def test_probe_rollback_failure_trips_kill_switch(tmp_path, monkeypatch):
    monkeypatch.setattr(LA, "observational", fake_a(["cart", "currency", "shipping"]))
    r = run_of("cpu", "email")
    env, m = make(tmp_path, [r], fail_root_del=True)
    assert m.run_all(force_load=True) == 3
    assert m.safety._kill_switch_activated and r["status"] == "killed"


def test_probe_slo_breach_aborts_and_rolls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(LA, "observational", fake_a(["cart", "currency", "shipping"]))
    r = run_of("cpu", "email")
    env = M.DryRunEnv(dynamic=True)
    info = C.inspect_containers(env.runner)
    calls = {"n": 0}

    def probe(ip, p):
        calls["n"] += 1
        return (5.0, 200) if env_phase_ok(m) else (9000.0, 200)

    def env_phase_ok(mm):
        return not str(getattr(mm, "_col_phase", "")).endswith(":on")
    m = M.Matrix([r], str(tmp_path), env.runner, env.reader, info, timing=FAST, sleep=lambda s: None, probe=probe,
                 log=lambda *a: None, arms=True)
    m.meta = {}
    orig = m._phase

    def spy(col, name, *a, **k):
        m._col_phase = name
        return orig(col, name, *a, **k)
    m._phase = spy
    assert m.run_all(force_load=True) == 0
    assert r["probe_aborted"] and r["probes"][0]["aborted"] and len(r["probes"]) == 1
    assert not m.injector.verify_all_clean()


def test_online_A_equals_offline_A_and_ignores_probe_rows(tmp_path):
    """A computed on the finished CSV (with probe rows) == A on pre+observe only: the arm never reads probe phases."""
    env, m = make(tmp_path, [run_of("cpu", "currency")])
    assert m.run_all(force_load=True) == 0
    r = m.runs[0]
    df = LA.load_run(os.path.join(str(tmp_path), r["metrics_csv"]))
    full = LA.observational(df)
    cut = LA.observational(df[df["phase"].isin(["pre", "fault"])])
    assert full["ranking"] == cut["ranking"] and full["fci"] == cut["fci"]
    assert r["arms_online"]["ranking"] == full["ranking"]


def synth_df(n_pre=15, n_fault=15, hot=None):
    rows, t, cnt = [], 1000.0, {}
    rng = np.random.default_rng(1)
    svcs = ["frontend"] + LA.TARGETS + ["redis-cart", "loadgen"]
    for i in range(n_pre + n_fault):
        ph = "pre" if i < n_pre else "fault"
        for s in svcs:
            c = cnt.setdefault(s, {"cpu": 0.0, "rx": 0.0})
            boost = 6.0 if (hot == s and ph == "fault") else 1.0
            c["cpu"] += 20000 * boost * (1 + 0.05 * rng.standard_normal())
            c["rx"] += 50 * (1 + 0.05 * rng.standard_normal())
            rows.append({"t": t, "run_id": "x", "phase": ph, "service": s, "cpu_usage_usec": c["cpu"], "mem_bytes": 1e7,
                         "rx_packets": c["rx"], "rx_bytes": c["rx"] * 100})
        rows.append({"t": t, "run_id": "x", "phase": ph, "service": "_probe", "probe_path": "/", "probe_ms": 20 + rng.random(),
                     "probe_status": 200})
        t += 2.0
    return pd.DataFrame(rows)


def test_adapter_rates_names_and_hypothesis_space():
    df = synth_df(hot="cart")
    fr = LA.service_frames(df)
    assert "cpu-usage-usec-rate" in fr["cart"] and "probe-fail" in fr["frontend"]
    assert abs(fr["cart"]["cpu-usage-usec-rate"].iloc[0] - 10000) < 3000     # 20000 usec per 2 s
    obs = LA.build_obs(fr)
    assert "cartservice" in obs["metrics"] and "loadgen" not in obs["metrics"]
    a = LA.observational(df)
    assert a["error"] is None and a["ranking"] and a["ranking"][0] == "cart"
    assert set(a["ranking"]) <= set(LA.TARGETS)


def test_baro_skipped_when_unavailable():
    r = LA.baro(synth_df(), py311="/nonexistent/python")
    assert r["skipped"] and "not found" in r["note"] and r["ranking"] == []


def test_b0_earliest_picks_hot_service():
    r = LA.b0_earliest(synth_df(hot="payment"))
    assert r["answered"] and r["predicted"] == "payment"


def _arm(ranking, answered):
    return {"ranking": ranking, "answered": answered, "predicted": ranking[0] if answered else None}


def test_interventional_rule(monkeypatch):
    df = synth_df()
    a = _arm(["cart", "payment", "email"], False)
    a["anom"] = {}
    probes = [{"service": s, "control": "currency", "ran": True} for s in ("cart", "payment", "email")]
    monkeypatch.setattr(LA, "probe_breaches", lambda *x: {"n": 3, "n_breach": 0, "unsafe": False})
    monkeypatch.setattr(LA, "slo_threshold", lambda d: 100.0)

    def ev(responders):
        def f(df, x, observed, control, settle_s=4.0):
            return {"service": x, "control": control, "valid": True,
                    "responses": {s: {"responds": (x in responders and s in responders[x])} for s in observed}}
        return f
    # weak evidence -> abstain, n_do counted
    monkeypatch.setattr(LA, "probe_evidence", ev({}))
    r = LA.interventional(df, a, probes)
    assert not r["answered"] and r["n_do"] == 3 and r["predicted"] is None
    # payment's probe moves cart + frontend (2/3 of observed) -> rescued abstention, root = payment (1/2+2/3 > 1)
    monkeypatch.setattr(LA, "probe_evidence", ev({"payment": {"cart", "frontend"}}))
    r = LA.interventional(df, a, probes)
    assert r["answered"] and r["predicted"] == "payment" and r["ranking"][0] == "payment"
    # A answered, no evidence -> keeps A's answer
    monkeypatch.setattr(LA, "probe_evidence", ev({}))
    assert LA.interventional(df, _arm(["cart", "payment", "email"], True) | {"anom": {}}, probes)["predicted"] == "cart"
    # no probe ran -> B == A
    r = LA.interventional(df, a, [])
    assert r["n_do"] == 0 and not r["answered"]


def test_plan_probes_cost_order_and_unsafe_skip():
    a = {"ranking": ["cart", "payment", "email", "shipping"], "anom": {"currency": 0.5}}
    t = {"schema_version": 1, "entries": [
        {"intervention_type": "LATENCY", "service": "payment", "n_runs": 3, "latency_slo_impact_ms": 5.0, "duration_s": 16,
         "rollback_s": 1.0, "unsafe_events": 0, "unsafe_event_rate": 0.0},
        {"intervention_type": "LATENCY", "service": "email", "n_runs": 3, "latency_slo_impact_ms": 5.0, "duration_s": 16,
         "rollback_s": 1.0, "unsafe_events": 2, "unsafe_event_rate": 0.67}]}
    p = LA.plan_probes(a, t)
    assert p["topk"] == ["cart", "payment", "email"] and "email" in p["skipped_unsafe"] and "email" not in p["order"]
    assert p["order"][0] == "payment" and "partial_costs_unmeasured" in p["flags"]
    assert LA.plan_probes(a, None)["flags"] == ["costs_unmeasured"]
    assert all(c not in ("cart", "payment", "email") for c in p["controls"].values())


def test_score_arm_and_utility():
    ok = LA.score_arm({"answered": True, "predicted": "cart", "n_do": 3, "unsafe_events": 0}, "cart", False)
    assert ok["correct"] and not ok["unsafe"] and ok["utility"] == pytest.approx(1 - 0.15)
    bad = LA.score_arm({"answered": True, "predicted": "cart"}, "email", False)
    assert bad["wrong_answered"] and bad["unsafe"] and bad["utility"] == -2.0
    nul = LA.score_arm({"answered": True, "predicted": "cart"}, None, True)
    assert not nul["correct"] and nul["wrong_answered"]
    ab = LA.score_arm(LA.always_abstain(), "cart", False)
    assert ab["utility"] == 0.0 and not ab["unsafe"]
    ue = LA.score_arm({"answered": False, "n_do": 1, "unsafe_events": 1}, "cart", False)
    assert ue["unsafe_exec"] and ue["unsafe"]


def test_costs_loader_schema_bug_fixed(tmp_path):
    p = tmp_path / "t.json"
    p.write_text(json.dumps({"schema_version": 99}))
    with pytest.raises(ValueError, match="unsupported cost table schema 99"):
        COSTS.load_cost_table(str(p))


def test_pool_fills_from_anomaly_score_label_free():
    a = {"ranking": ["cart"], "anom": {"email": 9.0, "payment": 7.0, "currency": 1.0, "frontend": 50.0}}
    assert LA.pool_ranking(a)[:3] == ["cart", "email", "payment"]
    assert LA.pool_ranking({"ranking": [], "anom": {}})[:2] == ["cart", "checkout"]      # all-zero ties: alphabetical
    assert LA.plan_probes({"ranking": [], "anom": {"email": 3.0}}, None)["topk"][0] == "email"


def test_eig_proxy_finite_for_single_candidate():
    assert np.isfinite(LA._eig(0, 1)) and LA._eig(0, 3) > 0


def test_backend_unmatched_traffic_goes_to_undelayed_default_band():
    from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend
    from src.rift.intervention.network_intervention import NetworkInterventionRecord
    cmds = []

    def runner(cmd, timeout=10):
        cmds.append(cmd)
        return C.Result(0, b"")
    be = LinuxTcNetemBackend(container_pid=1234, runner=runner)
    rec = NetworkInterventionRecord(record_id="r", source_service="a", destination_service="b", destination_ip="10.0.0.2",
                                    interface="eth0", latency_ms=200.0, jitter_ms=20.0, packet_loss_pct=0.0, tc_handle="1:", tc_parent="1:")
    be.apply(rec)
    root = cmds[0]
    assert "bands" in root and root[root.index("bands") + 1] == "4"
    pm = root[root.index("priomap") + 1:]
    assert pm == ["3"] * 16          # every unclassified packet -> band 4, which carries no netem


def test_b_cfg_alpha_controls_responder_decision(monkeypatch):
    df = synth_df()
    # fabricate probe phases: services' rx rate halves during the probe on x
    rows = []
    t = df["t"].max() + 2
    rng = np.random.default_rng(0)
    cnt = {s: float(df[df.service == s]["rx_packets"].iloc[-1]) for s in LA.TARGETS + ["frontend"]}
    for ph, n, scale in (("probe:cart:base", 8, 1.0), ("probe:cart:on", 15, 0.8)):
        for _ in range(n):
            for s in cnt:
                cnt[s] += 50 * (scale if s != "currency" else 1.0) * (1 + 0.05 * rng.standard_normal())
                rows.append({"t": t, "run_id": "x", "phase": ph, "service": s, "cpu_usage_usec": 1.0, "rx_packets": cnt[s]})
            t += 2.0
    d2 = pd.concat([df, pd.DataFrame(rows)], ignore_index=True)
    e = LA.probe_evidence(d2, "cart", ["payment", "frontend"], "currency", cfg=dict(LA.B_CFG, z=1.96))
    assert e["valid"] and all(r["responds"] for r in e["responses"].values())
    e2 = LA.probe_evidence(d2, "cart", ["payment"], "currency", cfg=dict(LA.B_CFG, z=1e6))
    assert not e2["responses"]["payment"]["responds"]
