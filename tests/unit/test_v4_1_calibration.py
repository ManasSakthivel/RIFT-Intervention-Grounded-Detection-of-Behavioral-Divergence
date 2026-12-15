"""Unit tests for the v4.1 decision rule (synthetic records; no dataset access)."""
import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from src.rift.attribution_v4_1.rule import DecisionRule, canonical_config, config_hash, MODES  # noqa: E402


def make_records(n=240, seed=0):
    rng = np.random.default_rng(seed)
    recs = []
    for i in range(n):
        sysn = ("ob", "ss", "tt")[i % 3]
        good = rng.random() < 0.55
        margin = rng.gamma(2.0, 0.1) + (0.15 if good else 0.0)
        tgap = float(rng.choice([0.0, 10.0, 50.0], p=[0.4, 0.3, 0.3])) + (30.0 if good else 0.0)
        conf = [float(margin + 0.2), float(margin), tgap, 3.0, 5.0, 0.0, float(tgap > 0), float(sysn == "ob"), float(sysn == "ss")]
        cands = [{"service": "a", "node": "a", "t_star": 100.0, "A": 20.0, "desc": 0, "anc": 0},
                 {"service": "b", "node": "b", "t_star": 100.0 + tgap, "A": 10.0, "desc": 0, "anc": 0}]
        recs.append({"case_id": f"c{i}", "system": sysn, "fault_type": ("cpu", "mem", "disk", "loss")[(i // 3) % 4], "ranking": ["a", "b"],
                     "true_root": "a" if good else "b", "conf": conf,
                     "gates": {"fci": "OK", "n_nodes": 12, "n_div_all": 4, "n_edges": 2, "n_forbidden": 3, "cands": cands}})
    recs.append({"case_id": "none", "system": "ob", "fault_type": "cpu", "ranking": [], "true_root": "a", "conf": None, "gates": None})
    return recs


CFGS = [canonical_config("base", 1.0, "thr_in"), canonical_config("ext", 0.1, "thr_oof"), canonical_config("ext", 1.0, "bayes", 2 / 3),
        canonical_config("ext", 1.0, "bayes_sys", 2 / 3, gate={"min_margin": 0.03}), canonical_config("base", 1.0, "thr_oof_sys", gate={"min_tgap": 1.0})]


@pytest.mark.parametrize("cfg", CFGS)
def test_fit_decide_json_roundtrip(cfg):
    recs = make_records()
    rule = DecisionRule(cfg).fit(recs)
    r2 = DecisionRule.from_json(json.loads(json.dumps(rule.to_json())))
    for r in recs:
        d1, d2 = rule.decide(r), r2.decide(r)
        assert d1 == d2
    assert rule.decide(recs[-1])["answer"] is False          # no candidate -> abstain
    ans = [rule.decide(r)["answer"] for r in recs]
    assert any(ans) and not all(ans)


def test_decide_does_not_use_labels():
    recs = make_records()
    rule = DecisionRule(CFGS[3]).fit(recs)
    for r in recs[:60]:
        stripped = {k: v for k, v in r.items() if k not in ("true_root", "case_id", "fault_type")}
        poisoned = copy.deepcopy(r)
        poisoned["true_root"] = "zzz"
        assert rule.decide(stripped) == rule.decide(poisoned) == rule.decide(r)


def test_fit_uses_only_given_records_and_labels_only_in_fit():
    recs = make_records()
    a = DecisionRule(CFGS[1]).fit(recs)
    b = DecisionRule(CFGS[1]).fit(recs)
    assert a.to_json() == b.to_json()                         # deterministic
    flipped = copy.deepcopy(recs)
    for r in flipped:
        r["true_root"] = "b" if r["true_root"] == "a" else "a"
    assert DecisionRule(CFGS[1]).fit(flipped).to_json()["fitted"] != a.to_json()["fitted"]   # labels do drive the fit


def test_config_canonical_and_hash_dedup():
    assert config_hash(canonical_config("base", 1, "thr_in")) == config_hash(canonical_config("base", 1.0, "thr_in", p_star=0.5))
    assert config_hash(canonical_config("base", 1, "bayes", 0.6)) != config_hash(canonical_config("base", 1, "bayes", 0.7))
    assert canonical_config("base", 1, "thr_in", gate={"min_margin": 0.0})["gate"] is None
    assert set(MODES) >= {c["mode"] for c in CFGS}


def test_v4_reference_matches_frozen_calibrate():
    """thr_in/base/C=0.1 reproduces v4's own abstain.calibrate threshold (same data, same logistic score)."""
    from src.rift.attribution_v4.abstain import calibrate
    recs = [r for r in make_records() if r["conf"] is not None]
    ab, _, _ = calibrate([r["conf"] for r in recs], [r["ranking"][0] == r["true_root"] for r in recs], C=0.1)
    rule = DecisionRule(canonical_config("base", 0.1, "thr_in")).fit(recs)
    for r in recs:
        assert rule.decide(r)["answer"] == bool(ab.decide(r["conf"]))


def test_freeze_compute_verify_tmp(tmp_path):
    import v4_1_freeze as F
    if not (F.ART / "frozen_config.json").exists():
        pytest.skip("artifacts/v4_1 not built")
    p = tmp_path / "fz.json"
    p.write_text(json.dumps({"files": F.compute()}))
    assert F.verify(p) == []
    fz = json.loads(p.read_text())
    k = next(iter(fz["files"]))
    fz["files"][k] = "0" * 64
    p.write_text(json.dumps(fz))
    assert len(F.verify(p)) == 1
