"""Tests for src/rift/external/rcaeval_adapter.py (docs/EXTERNAL_EVAL_PLAN.md section 4 and 9).

Pure-function tests use tiny synthetic frames.  Data-dependent tests open ONLY the 5 smoke cases listed in
artifacts/external_rcaeval/smoke_ids.json (rule R4) and skip cleanly when data/external/rcaeval is absent.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from src.rift.external import rcaeval_adapter as ad  # noqa: E402

DATA_ROOT = ROOT / "data" / "external" / "rcaeval"
SMOKE_JSON = ROOT / "artifacts" / "external_rcaeval" / "smoke_ids.json"
INJECT = 10000.0


def _case(raw: pd.DataFrame, inject: float = INJECT) -> ad.RCACase:
    return ad.RCACase(case_id="ob_svca_cpu_1", system="ob", fault_type="cpu", true_root="svca", rep=1,
                      inject_time=inject, raw=raw, path="")


def _synthetic(n_pre=600, n_post=600) -> ad.RCACase:
    t = np.arange(INJECT - n_pre, INJECT + n_post + 1, dtype=float)
    rng = np.random.default_rng(0)
    pre = t < INJECT
    a = rng.normal(10, 1, len(t))
    a[~pre] += 40                                       # large post shift -> clipped at 50
    b = rng.normal(0, 1, len(t))
    b[t >= INJECT + 300] += 5
    raw = pd.DataFrame({
        "time": t,
        "svca_m1": a,
        "svca_const": 3.0,                              # constant column: must be ignored by the aggregate
        "svcb_const": 7.0,                              # service with no non-constant column: dropped
        "svcb_const2": 1.0,
        "svcc_m1": b,
        "svcd_m1": rng.normal(0, 1, len(t)),
    })
    return _case(raw)


# ------------------------------------------------------------------------------------------ pure-function tests
def test_service_of_column():
    assert ad.service_of_column("ts-auth-service_container-cpu-usage-seconds-total") == "ts-auth-service"
    assert ad.service_of_column("a_b_c") == "a_b"        # LAST underscore
    assert ad.service_of_column("time") == ""
    assert ad.service_of_column("nounderscore") == ""


def test_services_excludes_time_and_is_sorted():
    c = _synthetic()
    assert ad.services(c) == ["svca", "svcb", "svcc", "svcd"]


def test_slice_window_bounds():
    c = _synthetic(n_pre=900, n_post=900)
    w = ad.slice_window(c)
    assert w["time"].min() == INJECT - 600 and w["time"].max() == INJECT + 600
    assert list(w.columns) == list(c.raw.columns)
    assert w["time"].diff().dropna().eq(1.0).all()       # original resolution preserved


def test_rebase_injection_at_exactly_100_and_pre_post_split():
    obs = ad.to_rift_obs(_synthetic())
    for s, df in obs["metrics"].items():
        assert (df["time"] == 100.0).sum() == 1, s       # first post bin starts exactly at injection
        assert df["time"].min() == 100.0 - 600 and df["time"].max() == 100.0 + 600
        assert ((df["time"] - 100.0) % 10.0 == 0).all()
        pre, post = df[df["time"] < 100.0], df[df["time"] >= 100.0]
        assert len(pre) == 60 and len(post) == 61        # [inject,inject+600] inclusive -> 60 bins + the t=+600 sample


def test_binning_is_mean_of_raw_samples():
    t = np.arange(INJECT - 100, INJECT + 100, dtype=float)
    x = np.where(t < INJECT, 0.0, 1.0) + (t % 10)         # per-bin mean offset = 4.5 everywhere
    x[0] += 1.0                                           # make pre non-constant with a nonzero std
    raw = pd.DataFrame({"time": t, "s_m": x})
    obs = ad.to_rift_obs(_case(raw))
    df = obs["metrics"]["s"]
    assert len(df) == 20 and df["time"].tolist() == [100.0 + 10 * k for k in range(-10, 10)]
    # bin means of raw: pre bins 4.5 (first one 4.6), post bins 5.5 -> equal-valued bins give identical |z|
    z_post = df[df["time"] >= 100.0]["value"].to_numpy()
    assert np.allclose(z_post, z_post[0])


def test_constant_column_dropped_and_service_without_nonconstant_column_absent():
    obs = ad.to_rift_obs(_synthetic())
    assert "svcb" not in obs["metrics"] and "svcb" not in obs["services"]
    assert "svcb" not in obs["baseline_stats"]
    assert obs["services"] == sorted(obs["metrics"]) == ["svca", "svcc", "svcd"]
    # svca aggregate must equal its single non-constant column's |z| (the constant column contributes nothing)
    only = _synthetic()
    only.raw = only.raw.drop(columns=["svca_const"])
    a1 = ad.to_rift_obs(only)["metrics"]["svca"]["value"].to_numpy()
    a2 = obs["metrics"]["svca"]["value"].to_numpy()
    assert np.allclose(a1, a2)


def test_clip_at_50_and_max_over_columns():
    obs = ad.to_rift_obs(_synthetic())
    v = obs["metrics"]["svca"]
    assert v["value"].max() == 50.0
    assert (v["value"] <= 50.0).all() and (v["value"] >= 0).all()
    # max over columns: add a second, flat column to svca; aggregate must not drop below the original
    c = _synthetic()
    c.raw["svca_m2"] = np.random.default_rng(5).normal(0, 1, len(c.raw))
    v2 = ad.to_rift_obs(c)["metrics"]["svca"]["value"].to_numpy()
    assert (v2 >= v["value"].to_numpy() - 1e-12).all()


def test_baseline_stats_from_aggregate_pre_series_and_shape():
    obs = ad.to_rift_obs(_synthetic())
    assert set(obs) == {"metrics", "baseline_stats", "call_graph", "incident_window", "services"}
    for s, df in obs["metrics"].items():
        pre = df[df["time"] < 100.0]["value"]
        st = obs["baseline_stats"][s]
        assert st["mean"] == pytest.approx(pre.mean())
        assert st["std"] == pytest.approx(pre.std(ddof=1) + 1e-9)
        assert list(df.columns) == ["time", "value"]
    cg = obs["call_graph"]
    assert sorted(cg.nodes) == obs["services"] and cg.number_of_edges() == 0
    assert obs["incident_window"] == (100.0, 700.0)


def test_empty_bins_absent_and_nan_tolerated():
    c = _synthetic()
    raw = c.raw.copy()
    raw = raw[~((raw["time"] >= INJECT + 100) & (raw["time"] < INJECT + 130))].reset_index(drop=True)  # 3 empty bins
    raw.loc[raw["time"] == INJECT - 5, "svca_m1"] = np.nan
    obs = ad.to_rift_obs(_case(raw))
    t = obs["metrics"]["svca"]["time"].to_numpy()
    for gone in (200.0, 210.0, 220.0):
        assert gone not in t
    assert 100.0 in t and np.isfinite(obs["metrics"]["svca"]["value"]).all()


def test_short_pre_window_uses_available_data():
    obs = ad.to_rift_obs(_synthetic(n_pre=100, n_post=200))
    df = obs["metrics"]["svca"]
    assert df["time"].min() == 0.0 and (df["time"] < 100).sum() == 10


def test_millisecond_epochs_are_normalised():
    assert ad._to_seconds(1693156446, "x") == 1693156446
    assert ad._to_seconds(1693156446000.0, "x") == pytest.approx(1693156446.0)
    with pytest.raises(ValueError):
        ad._to_seconds(5.0, "x")


def test_write_baseline_slice(tmp_path):
    c = _synthetic(n_pre=900, n_post=900)
    ad.write_baseline_slice(c, str(tmp_path / "s.csv"), str(tmp_path / "s.json"))
    meta = json.loads((tmp_path / "s.json").read_text())
    df = pd.read_csv(tmp_path / "s.csv")
    assert meta["case_id"] == c.case_id and meta["inject_time"] == INJECT
    assert meta["services"] == ["svca", "svcb", "svcc", "svcd"]
    assert meta["columns"] == [x for x in df.columns if x != "time"]
    assert df["time"].min() == INJECT - 600 and df["time"].max() == INJECT + 600


def test_smoke_selection_deterministic_on_fake_375_list():
    ids = [f"{s}_svc{i}_{f}_{r}" for s in ("ob", "ss", "tt") for i in range(5) for f in
           ("cpu", "delay", "disk", "loss", "mem") for r in range(1, 6)]
    assert len(ids) == 375
    rng = np.random.default_rng(1)
    shuffled = list(rng.permutation(ids))
    got = ad.select_smoke_ids(shuffled)
    expect_idx = np.random.default_rng(7).choice(375, size=5, replace=False)
    assert got == [sorted(ids)[int(i)] for i in expect_idx]
    assert got == ad.select_smoke_ids(ids) and len(set(got)) == 5


def test_recorded_smoke_ids_file_is_consistent():
    d = json.loads(SMOKE_JSON.read_text())
    assert d["seed"] == 7 and d["n_total"] == 375 and len(d["ids"]) == 5 and set(d["raw_paths"]) == set(d["ids"])


# ------------------------------------------------------------------------------------------ smoke cases only (R4)
def _smoke_ids():
    return json.loads(SMOKE_JSON.read_text())["ids"] if SMOKE_JSON.exists() else []


needs_data = pytest.mark.skipif(not (DATA_ROOT / "data" / "RE1").is_dir(), reason="data/external/rcaeval absent")


@needs_data
def test_smoke_ids_match_rule_and_375_cases():
    ids = ad.list_case_ids(str(DATA_ROOT))
    assert len(ids) == 375 and ids == sorted(ids)
    for s in ("ob", "ss", "tt"):
        assert sum(i.startswith(s + "_") for i in ids) == 125
    assert ad.select_smoke_ids(ids) == _smoke_ids()


@needs_data
@pytest.mark.parametrize("cid", _smoke_ids())
def test_smoke_case_adapter_output(cid):
    c = ad.load_case(str(DATA_ROOT), cid)
    assert c.case_id == cid and 1e9 < c.inject_time < 1e10 and 1e9 < c.raw["time"].iloc[0] < 1e10
    svc = ad.services(c)
    assert c.true_root in svc                                   # root service is a column prefix
    obs = ad.to_rift_obs(c)
    assert set(obs) == {"metrics", "baseline_stats", "call_graph", "incident_window", "services"}
    assert obs["services"] == sorted(obs["metrics"]) and set(obs["services"]) <= set(svc)
    assert set(obs["baseline_stats"]) <= set(obs["metrics"]) and len(obs["services"]) >= 2
    for s, df in obs["metrics"].items():
        assert df["time"].is_monotonic_increasing and df["value"].between(0, 50).all()
        assert ((df["time"] - 100.0) % 10.0 == 0).all() and (df["time"] >= 100.0).any() and (df["time"] < 100.0).any()
    assert obs["incident_window"][0] == 100.0 and obs["incident_window"][1] <= 700.0
    ctx = ad.to_incident_context(c)
    assert ctx.fault_id == cid and ctx.scenario_seed == 7 and ctx.metrics.keys() == obs["metrics"].keys()


class _NoIntervention(Exception):
    pass


@needs_data
@pytest.mark.parametrize("cid", _smoke_ids())
def test_smoke_case_accepted_by_v3_front_end(cid):
    from src.rift.attribution_v3.rift_v3 import run_v3

    def iv(x, outs, seed):
        raise _NoIntervention(x)

    obs = ad.to_rift_obs(ad.load_case(str(DATA_ROOT), cid))
    try:
        out = run_v3(obs, iv, cid, 7)
    except _NoIntervention:
        return                                                  # passed every observational gate, asked for do(x)
    assert out.abstained and out.abstention_reason                # clean abstention (no KeyError / TypeError / crash)
