import json, os, subprocess, sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.rift.attribution_v4 import prefilter as PF
from src.rift.attribution_v4.pipeline import V4Config, _prune_wide, drift_obs

REPO = Path(__file__).resolve().parents[1]


def _obs(slope):
    t = np.arange(-300.0, 300.0, 10.0)
    v = slope * t + np.random.RandomState(0).normal(0, 0.1, len(t))
    df = pd.DataFrame({"time": t, "value": v})
    ref = df[df.time < 100.0].value
    return {"metrics": {"a": df}, "baseline_stats": {"a": {"mean": ref.mean(), "std": ref.std(ddof=1)}},
            "incident_window": (100.0, 290.0), "services": ["a"]}


def test_feat_id_defaults_unchanged():
    assert V4Config(k=10, topology=True).feat_id == "k10_topo1"
    assert V4Config(k=10, prefilter=False, drift=True, fci_robust=True).feat_id == "k10_topo0_pf0_dr1_fr1"


def test_drift_obs_removes_pre_trend():
    o = _obs(0.05)
    d = drift_obs(o)
    pre = d["metrics"]["a"]; pre = pre[pre.time < 100.0].value
    assert abs(np.polyfit(np.arange(len(pre)), pre, 1)[0]) < abs(np.polyfit(np.arange(len(pre)), o["metrics"]["a"][o["metrics"]["a"].time < 100.0].value, 1)[0]) / 5
    assert d["baseline_stats"]["a"]["std"] < o["baseline_stats"]["a"]["std"]
    assert o["metrics"]["a"].value.iloc[0] != d["metrics"]["a"].value.iloc[0]      # input not mutated


def test_v3_cap_keeps_kpi_and_k():
    o = _obs(0.0)
    o["metrics"] = {n: o["metrics"]["a"] for n in ["frontend", "b", "c", "d"]}
    o["baseline_stats"] = {n: o["baseline_stats"]["a"] for n in o["metrics"]}
    keep = PF.v3_cap_topk(o, 2, "ob")
    assert "frontend" in keep and len(keep) == 2


def test_prune_wide_drops_constant_and_duplicates():
    w = pd.DataFrame({"a": np.arange(20.0) ** 2 % 7, "b": 1.0, "c": 0.0})
    w["d"] = w["a"] * 2
    w["e"] = np.random.RandomState(1).normal(size=20)
    assert list(_prune_wide(w).columns) == ["a", "e"]


def test_split_runner_refuses_test_without_unlock():
    env = {k: v for k, v in os.environ.items() if k != "RIFT_V4_TEST_UNLOCK"}
    r = subprocess.run([sys.executable, str(REPO / "scripts/v4_run_split.py"), "test", "--config", "x.json"], env=env,
                       capture_output=True, text=True)
    assert r.returncode != 0 and "REFUSED" in (r.stderr + r.stdout)


def test_split_runner_refuses_test_without_freeze(tmp_path):
    env = dict(os.environ, RIFT_V4_TEST_UNLOCK="1")
    if (REPO / "artifacts/v4/freeze_hashes.json").exists():
        pytest.skip("already frozen")
    r = subprocess.run([sys.executable, str(REPO / "scripts/v4_run_split.py"), "test", "--config", "x.json"], env=env,
                       capture_output=True, text=True)
    assert r.returncode != 0 and "freeze_hashes.json missing" in (r.stderr + r.stdout)
