"""Tests for src/rift/external/methods.py using SYNTHETIC data only (no RCAEval data)."""
import types

import networkx as nx
import numpy as np
import pandas as pd

from src.rift.external import methods as M


def case(true_root="s0", cid="ob_s0_cpu_1"):
    return types.SimpleNamespace(case_id=cid, system="ob", fault_type="cpu", true_root=true_root)


def synth_obs(n_services=20, fault_at=("s3", 4), seed=0):
    """Aggregate-z-like series: pre bins t'<100, post bins t'>=100; `fault_at`=(service, first post bin)."""
    rng = np.random.default_rng(seed)
    times = np.arange(-10, 17) * 10.0 + 100.0
    metrics, stats = {}, {}
    for i in range(n_services):
        v = 1.0 + 0.2 * rng.standard_normal(len(times))
        if f"s{i}" == fault_at[0]:
            v[times >= 100 + 10 * fault_at[1]] += 30.0
        metrics[f"s{i}"] = pd.DataFrame({"time": times, "value": v})
        pre = v[times < 100]
        stats[f"s{i}"] = {"mean": float(pre.mean()), "std": float(pre.std(ddof=1) + 1e-9)}
    cg = nx.DiGraph()
    cg.add_nodes_from(metrics)
    return {"metrics": metrics, "baseline_stats": stats, "call_graph": cg, "incident_window": (100.0, float(times[-1])),
            "services": sorted(metrics)}


def test_make_record_outcome_mapping():
    c = case("s0")
    assert M.make_record(c, "X", True, "s0", 1.0)["correct"] is True
    r = M.make_record(c, "X", True, "s1", 1.0)
    assert (r["correct"], r["unsafe"], r["answered"]) == (False, True, True)
    r = M.make_record(c, "X", False, None, 1.0)
    assert (r["correct"], r["unsafe"], r["answered"]) == (False, False, False)
    r = M.make_record(c, "X", True, "s0", 1.0, error="boom")           # error => abstention, never an answer
    assert (r["answered"], r["correct"], r["unsafe"], r["predicted_root"]) == (False, False, False, None)
    assert set(M.RECORD_KEYS) <= set(r) and r["n_do"] == 0


def test_top_services_is_label_free_and_deterministic():
    obs = synth_obs(30, fault_at=("s7", 2))
    top = M.top_services(obs)
    assert len(top) == 15 and top[0] == "s7"
    assert top == M.top_services(obs)
    for s in obs["metrics"]:                                            # identical scores -> ties by name ascending
        obs["metrics"][s]["value"] = 1.0
        obs["baseline_stats"][s] = {"mean": 0.0, "std": 1.0}
    assert M.top_services(obs) == sorted(obs["metrics"])[:15]


def test_restrict_obs_keeps_only_selected():
    obs = synth_obs(20)
    keep = ["s1", "s2", "s3"]
    r = M.restrict_obs(obs, keep)
    assert sorted(r["metrics"]) == keep and sorted(r["baseline_stats"]) == keep and sorted(r["call_graph"].nodes) == keep
    assert r["incident_window"] == obs["incident_window"] and len(obs["metrics"]) == 20   # input untouched


def test_v3_records_never_run_an_intervention_and_strict_never_answers():
    obs = synth_obs(8, fault_at=("s3", 1))
    recs = {r["method"]: r for r in M.v3_records(case("s3"), obs)}
    assert set(recs) == set(M.V3_ARMS)
    assert all(r["n_do"] == 0 for r in recs.values())
    assert recs["V3-OBS-STRICT"]["answered"] is False
    assert recs["V3-OBS-TOP15"]["answered"] == recs["V3-OBS"]["answered"]   # <= 15 services: same run by construction
    assert recs["V3-OBS-TOP15"]["predicted_root"] == recs["V3-OBS"]["predicted_root"]
    assert recs["V3-OBS-TOP15"]["n_services_passed"] == 8


def test_v3_obs_abstains_above_15_services_and_top15_reduces():
    obs = synth_obs(25, fault_at=("s3", 1))
    recs = {r["method"]: r for r in M.v3_records(case("s3"), obs)}
    assert recs["V3-OBS"]["answered"] is False
    assert "SubgraphTooLarge" in str(recs["V3-OBS"]["abstain_reason"])
    t = recs["V3-OBS-TOP15"]
    assert t["n_services"] == 25 and t["n_services_passed"] == 15 and t["true_root_in_passed"] is True
    assert "SubgraphTooLarge" not in str(t["abstain_reason"])


def test_b0_earliest_and_always_abstain():
    obs = synth_obs(6, fault_at=("s2", 1))
    r = M.b0_record(case("s2"), obs)
    assert r["answered"] and r["predicted_root"] == "s2" and r["correct"]
    a = M.always_abstain_record(case("s2"))
    assert (a["answered"], a["correct"], a["unsafe"], a["method"]) == (False, False, False, "ALWAYS-ABSTAIN")
