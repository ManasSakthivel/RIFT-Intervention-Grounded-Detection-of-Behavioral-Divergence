import inspect, pickle
import numpy as np
import pandas as pd
from src.rift.attribution_v4 import pipeline as PL, prefilter as PF, abstain as AB


def _obs(n_services=30, seed=0):
    rng = np.random.default_rng(seed)
    t = 100.0 + 10.0 * np.arange(60)
    metrics, stats = {}, {}
    names = ["frontend"] + [f"svc{i}" for i in range(n_services - 1)]
    for i, s in enumerate(names):
        v = rng.normal(size=60)
        if i in (3, 4):
            v[20 + i:] += 8.0                      # divergent from ~t=120+
        metrics[s] = pd.DataFrame({"time": t, "value": np.abs(v)})
        stats[s] = {"mean": 0.8, "std": 0.6}
    return {"metrics": metrics, "baseline_stats": stats, "incident_window": (100.0, float(t[-1])), "services": sorted(names)}


def test_prefilter_caps_k_and_keeps_kpi():
    obs = _obs()
    keep = PF.ebd_topk(obs, 10, "ob")
    assert len(keep) == 10 and "frontend" in keep and "svc3" in keep and "svc4" in keep


def test_extract_never_raises_toolarge_and_is_deterministic():
    obs = _obs(40)
    cfg = PL.V4Config(k=20, topology=False)
    a = PL.extract_features(obs, "ob", cfg)
    b = PL.extract_features(obs, "ob", cfg)
    assert a["fci"] in ("OK", "INSUFFICIENT_SAMPLES") and not a["fci"].startswith("ERR")
    assert {k: v for k, v in a.items() if k != "runtime_s"} == {k: v for k, v in b.items() if k != "runtime_s"}
    assert PL.rank(a) == PL.rank(b)


def test_pipeline_has_no_label_access():
    src = inspect.getsource(PL) + inspect.getsource(PF)
    assert "true_root" not in src and "case_id" not in src and "inject" not in src.lower().replace("incident", "")
    assert "obs" in inspect.signature(PL.extract_features).parameters and "true_root" not in inspect.signature(PL.extract_features).parameters


def test_drift_hook_is_called_and_default_identity():
    obs = _obs(8)
    assert PL.identity_drift(obs) is obs
    seen = []
    PL.extract_features(obs, "ob", PL.V4Config(k=5), drift_fn=lambda o: (seen.append(1), o)[1])
    assert seen == [1]


def test_rank_orders_earliest_first_and_handles_empty():
    f = {"cands": [{"service": "a", "t_star": 200.0, "A": 5, "desc": 0, "anc": 0},
                   {"service": "b", "t_star": 120.0, "A": 3, "desc": 0, "anc": 0}]}
    r = PL.rank(f)
    assert r["ranking"] == ["b", "a"] and len(r["conf"]) == len(PL.FEATURE_NAMES)
    assert PL.rank({"cands": []}) == {"ranking": [], "conf": None}


def test_abstainer_calibration_deterministic_and_degenerate():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(120, 7))
    y = (X[:, 0] + 0.3 * rng.normal(size=120) > 0.2)
    a1, c1, u1 = AB.calibrate(list(X), list(y))
    a2, c2, u2 = AB.calibrate(list(X), list(y))
    assert a1.to_json() == a2.to_json() and c1 == c2 and u1 >= 0
    assert u1 > 0 and a1.degenerate is None            # informative feature -> answers a precise subset
    a3, _, u3 = AB.calibrate(list(X), [False] * 120)
    assert a3.degenerate == "ALWAYS_ABSTAIN" and u3 == 0.0 and not a3.decide(list(X[0]))
    assert not a1.decide(None)
