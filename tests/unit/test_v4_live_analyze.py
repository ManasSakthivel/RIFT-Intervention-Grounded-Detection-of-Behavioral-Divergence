"""Unit tests for scripts/v4_live_analyze.py (synthetic arms_scored files)."""
import importlib
import json
import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, ROOT)
A = importlib.import_module("v4_live_analyze")


def arm(correct, answered=True, unsafe=False, n_do=0):
    return {"correct": correct, "answered": answered, "unsafe": unsafe, "unsafe_exec": False, "wrong_answered": answered and not correct,
            "n_do": n_do, "utility": float(correct - 2.0 * (answered and not correct) - 0.05 * n_do)}


def row(i, a, b, smoke=False, null=False):
    return {"run_id": f"r{i}", "fault": "cpu", "target": "cart", "null": null, "smoke": smoke, "cell": f"c{i % 6}",
            "arms": {"A_OBS": arm(a), "B_INT": arm(b, n_do=3), "C_ABSTAIN": arm(False, False), "D_B0_EARLIEST": arm(a)}, "t_run_s": 160.0}


def write(tmp, rows):
    d = tmp / "d"
    d.mkdir(exist_ok=True)
    (d / "arms_scored.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    return str(d)


def test_exact_mcnemar_known_values():
    r = A.exact_mcnemar(b=2, c=10)
    assert r["p_two_sided"] == pytest.approx(0.03857421875, rel=1e-6)       # 2 * P(X>=10 | n=12, .5)
    assert r["p_one_sided_int_gt_obs"] == pytest.approx(0.01928710937, rel=1e-6)
    assert A.exact_mcnemar(0, 0)["p_two_sided"] == 1.0


def test_paired_and_noninferiority(tmp_path):
    rows = [row(i, i % 3 == 0, True) for i in range(30)]
    res = A.analyse(*A.load([write(tmp_path, rows)], False))
    p = res["paired_B_INT_vs_A_OBS"]
    assert p["mcnemar"]["c"] == 20 and p["mcnemar"]["b"] == 0 and p["mcnemar"]["p_one_sided_int_gt_obs"] < 1e-5
    assert p["delta_hat"] == pytest.approx(20 / 30)
    assert res["arms"]["B_INT"]["accuracy"] == 1.0 and res["arms"]["C_ABSTAIN"]["utility"] == 0.0
    assert p["unsafe_noninferiority"]["noninferior"]           # int is never less safe here (A answers wrong more often)


def test_unsafe_noninferiority_fails_when_int_unsafe(tmp_path):
    rows = []
    for i in range(40):
        r = row(i, True, True)
        r["arms"]["B_INT"]["unsafe"] = i % 4 == 0           # 25 % extra unsafe events
        rows.append(r)
    p = A.analyse(*A.load([write(tmp_path, rows)], False))["paired_B_INT_vs_A_OBS"]
    assert p["unsafe_noninferiority"]["diff_int_minus_obs"] == pytest.approx(0.25) and not p["unsafe_noninferiority"]["noninferior"]
    assert not p["h_c_supported"]


def test_null_windows_excluded_from_accuracy_used_for_false_action(tmp_path):
    rows = [row(i, True, True) for i in range(6)] + [row(10 + i, False, False, null=True) for i in range(4)]
    res = A.analyse(*A.load([write(tmp_path, rows)], False))
    t = res["arms"]["A_OBS"]
    assert t["n_treated"] == 6 and t["n_null"] == 4 and t["accuracy"] == 1.0 and t["false_action_rate_null"] == 1.0


def test_smoke_runs_refused_in_confirmatory_mode(tmp_path):
    d = write(tmp_path, [row(1, True, True, smoke=True)])
    with pytest.raises(SystemExit, match="REFUSED"):
        A.load([d], False)
    assert len(A.load([d], True)[0]) == 1


def test_cluster_bootstrap_deterministic():
    x = np.array([1, 0, 1, 1, 0, 0], float)
    a = A.cluster_boot(x, list("aabbcc"), reps=200)
    assert np.array_equal(a, A.cluster_boot(x, list("aabbcc"), reps=200))
