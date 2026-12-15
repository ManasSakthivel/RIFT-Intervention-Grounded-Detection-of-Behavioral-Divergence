"""Unit tests for scripts/v4fresh_analyze.py on small synthetic per-case trees (no real data)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import v4fresh_analyze as A  # noqa: E402
import v4fresh_make_results_md as M  # noqa: E402

SYSTEMS = ["sa", "sb"]
FAULTS = ["cpu", "mem", "net"]


def rec(cid, system, fault, answered, correct, error=None, **extra):
    r = {"case_id": cid, "system": system, "fault_type": fault, "true_root": "svc", "ranking": [] if error else (["svc", "x"] if correct else ["x", "svc"]),
         "predicted_root": ("svc" if correct else "x") if answered and not error else None, "answered": bool(answered and not error),
         "score": 0.5, "correct": bool(correct and answered), "unsafe": bool(answered and not correct), "error": error}
    r.update(extra)
    return r


def build(root, spec, per_cluster=4):
    """spec: label -> fn(i_case, system, fault) -> (answered, correct[, error])."""
    for label, fn in spec.items():
        d = Path(root) / "per_case" / label
        d.mkdir(parents=True, exist_ok=True)
        i = 0
        for s in SYSTEMS:
            for f in FAULTS:
                for k in range(per_cluster):
                    out = fn(i, s, f, k)
                    ans, cor = out[0], out[1]
                    err = out[2] if len(out) > 2 else None
                    cid = f"{s}_{f}_{k}"
                    extra = {}
                    if label == "v4_1":
                        extra = {"v4_answered": None, "v4_score": None}
                    (d / f"{cid}.json").write_text(json.dumps(rec(cid, s, f, ans, cor, err, **extra)))
                    i += 1


def abstain(i, s, f, k):
    return (False, False)


def good_v4(i, s, f, k):          # answers 50% of cases, always right
    return (k % 2 == 0, True)


def bad_v4(i, s, f, k):           # answers 50% of cases, always wrong
    return (k % 2 == 0, False)


def wider_v41(i, s, f, k):        # answers 75%, always right
    return (k != 3, True)


@pytest.fixture
def tree(tmp_path):
    build(tmp_path, {"v4": good_v4, "v4_1": wider_v41, "ALWAYS-ABSTAIN": abstain, "baro": lambda i, s, f, k: (True, k < 2)})
    return tmp_path


def test_utility_definition():
    rows = [{"correct": True, "wrong": False, "n_do": 0.0}, {"correct": False, "wrong": True, "n_do": 0.0}, {"correct": False, "wrong": False, "n_do": 2.0}]
    u = A.utility_vec(rows, 2.0, 0.05)
    assert np.allclose(u, [1.0, -2.0, -0.1])


def test_break_even():
    assert A.break_even(C=30, W=10, N=0) == pytest.approx(3.0)
    assert A.break_even(C=30, W=10, N=100, kap=0.05) == pytest.approx(2.5)         # (30 - 5)/10
    assert A.break_even(C=5, W=0, N=0) == float("inf")
    assert np.isnan(A.break_even(C=0, W=0, N=0))
    assert A.break_even(C=1, W=10, N=100) == 0.0                                    # no net correct -> 0


def test_holm_known_values():
    adj = A.holm([0.01, 0.04, 0.03])
    assert adj == pytest.approx([0.03, 0.06, 0.06])           # sorted 0.01*3, max(0.03*2, .03)=.06, 0.04*1 -> max(.06,.04)
    assert A.holm([0.5, 0.9, 0.2]) == pytest.approx([1.0, 1.0, 0.6])
    assert all(a <= 1 for a in A.holm([0.9, 0.95, 0.99]))


def test_bootstrap_p_direction_and_formula():
    assert A.p_one_sided(np.full(999, 0.3)) == pytest.approx(1 / 1000)            # all > 0 -> smallest possible p
    assert A.p_one_sided(np.full(999, -0.3)) == pytest.approx(1000 / 1000)          # all < 0 -> p = 1
    assert A.p_one_sided(np.zeros(99)) == pytest.approx(1.0)                        # ties count against H1
    d = np.concatenate([np.full(90, 0.1), np.full(10, -0.1)])
    assert A.p_one_sided(d) == pytest.approx((1 + 10) / 101)


def test_confirmatory_family_direction(tree, tmp_path):
    res = A.analyze(tree, tmp_path / "out", B=2000)
    c = res["confirmatory"]
    # v4: 24 cases, 12 answered all correct -> U = 0.5 > 0: supported direction, tiny p
    assert c["P1"]["effect"] == pytest.approx(0.5)
    assert c["P1"]["p_one_sided"] < 0.01
    # v4_1 answers 75% vs v4 50% -> coverage difference +0.25, paired
    assert c["P3"]["effect"] == pytest.approx(0.25)
    assert c["P3"]["p_one_sided"] < 0.05
    # Holm over three: adjusted >= raw, family size three
    for k in ("P1", "P2", "P3"):
        assert c[k]["p_holm_one_sided"] >= c[k]["p_one_sided"] - 1e-12
    assert c["_meta"]["family"] == ["P1", "P2", "P3"]
    assert c["P1"]["n_clusters"] == 6


def test_confirmatory_fails_when_v4_wrong(tmp_path):
    build(tmp_path, {"v4": bad_v4, "v4_1": bad_v4, "ALWAYS-ABSTAIN": abstain})
    c = A.analyze(tmp_path, tmp_path / "out", B=1000)["confirmatory"]
    assert c["P1"]["effect"] < 0 and c["P1"]["p_one_sided"] > 0.9
    assert c["P1"]["verdict"].startswith("FAILED / not supported")
    assert c["P3"]["effect"] == 0 and c["P3"]["p_one_sided"] == pytest.approx(1.0)       # identical coverage: not supported


def test_missing_v41_not_evaluable(tmp_path):
    build(tmp_path, {"v4": good_v4, "ALWAYS-ABSTAIN": abstain})
    c = A.analyze(tmp_path, tmp_path / "out", B=500)["confirmatory"]
    assert c["P2"]["verdict"] == "NOT EVALUABLE" and c["P3"]["verdict"] == "NOT EVALUABLE"
    assert c["P1"]["evaluable"]


def test_underpowered_and_cluster_flags(tmp_path):
    assert A.underpowered(9) and not A.underpowered(10)
    assert not A.underpowered(0, A.ABST)                      # the always-abstain reference is exempt
    build(tmp_path, {"v4": lambda i, s, f, k: (i == 0, True), "ALWAYS-ABSTAIN": abstain})
    res = A.analyze(tmp_path, tmp_path / "out", B=500)
    row = {r["method"]: r for r in res["main"]}["v4"]
    assert A.FLAG_UNDERPOWERED in row["flags"] and row["underpowered"]
    assert A.FLAG_UNDERPOWERED in "".join(res["confirmatory"]["P1"]["flags"])
    assert not {r["method"]: r for r in res["main"]}["ALWAYS-ABSTAIN"]["underpowered"]


def test_few_clusters_flag(tmp_path):
    d = tmp_path / "per_case" / "v4"
    d.mkdir(parents=True)
    for k in range(20):
        (d / f"c{k}.json").write_text(json.dumps(rec(f"c{k}", "sa", "cpu" if k < 10 else "mem", True, True)))
    res = A.analyze(tmp_path, tmp_path / "out", B=200)
    assert res["main"][0]["n_clusters"] == 2 and A.FLAG_CI in res["main"][0]["flags"] and res["meta"]["ci_unreliable"]


def test_crash_counts_as_abstention(tmp_path):
    build(tmp_path, {"v4": good_v4, "ALWAYS-ABSTAIN": abstain,
                     "rcd": lambda i, s, f, k: (True, True, "timeout after 1500s") if k == 0 else (True, k % 2 == 0)})
    res = A.analyze(tmp_path, tmp_path / "out", B=300)
    r = {x["method"]: x for x in res["main"]}["rcd"]
    assert r["n"] == 24 and r["crashed"] == 6 and r["completed"] == 18
    assert r["answered"] == 18 and r["coverage"] == pytest.approx(18 / 24)        


def test_layout_adapter_and_summary_skipped(tmp_path):
    build(tmp_path / "x", {"v4": good_v4, "ALWAYS-ABSTAIN": abstain})
    flat = tmp_path / "flat"
    (tmp_path / "x" / "per_case").rename(flat)                                       # RE2 layout: <root>/<LABEL>/*.json
    (flat / "v4" / "summary.json").write_text("{}")
    assert set(A.load_root(flat)) == {"v4", "ALWAYS-ABSTAIN"} and len(A.load_root(flat)["v4"]) == 24


def test_results_md_wording_and_failed(tmp_path):
    build(tmp_path / "t", {"v4": bad_v4, "v4_1": bad_v4, "ALWAYS-ABSTAIN": abstain, "baro": lambda i, s, f, k: (True, k < 2),
                           "V3-OBS": lambda i, s, f, k: (True, k < 3)})
    A.analyze(tmp_path / "t", tmp_path / "out", B=300)
    txt = M.generate("t", tmp_path / "out", tmp_path / "no_such_deviations.md")
    assert "FAILED / not supported" in txt
    assert "## Deviations from preregistration" in txt and "none recorded" in txt
    for sec in ("PREREGISTERED", "DESCRIPTIVE", "EXPLORATORY"):
        assert sec in txt
    with pytest.raises(ValueError):
        M.check_wording("v4 is better than BARO")
    assert not M.WORDING_GUARD.search(txt)
