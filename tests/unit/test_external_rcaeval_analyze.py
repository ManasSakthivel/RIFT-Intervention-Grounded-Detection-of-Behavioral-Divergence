"""Tests for scripts/external_rcaeval_analyze.py using SYNTHETIC per-case fixtures only (no RCAEval data)."""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("external_rcaeval_analyze", REPO / "scripts" / "external_rcaeval_analyze.py")
A = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(A)

SYSTEMS = ["ob", "ss"]
FAULTS = ["cpu", "mem", "disk", "delay", "loss"]
REPS = 2           # 2 systems x 5 faults x 2 reps = 20 cases, 10 clusters of size 2
ALL_METHODS = list(A.METHODS)


def case_list():
    return [(s, f, r) for s in SYSTEMS for f in FAULTS for r in range(REPS)]


def cid(s, f, r):
    return f"{s}_svc_{f}_{r}"


def rec(method, s, f, r, mode, error=None, n_do=0, runtime=1.0):
    """mode: 'C' correct, 'W' wrong answer, 'A' abstain."""
    answered = mode in ("C", "W")
    true_root = "svc"
    pred = true_root if mode == "C" else ("other" if mode == "W" else None)
    return {"case_id": cid(s, f, r), "system": s, "fault_type": f, "method": method, "answered": answered,
            "predicted_root": pred, "true_root": true_root, "correct": mode == "C", "unsafe": mode == "W",
            "n_do": n_do, "runtime_s": runtime, "error": error}


def write(root, r):
    d = Path(root) / r["method"]
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{r['case_id']}.json").write_text(json.dumps(r))


def build(tmp_path, policy, methods=None, smoke=()):
    """policy: method -> f(idx, (s,f,r)) -> mode. Writes records for every case in case_list()."""
    root = tmp_path / "per_case"
    for m in (methods or policy):
        for i, c in enumerate(case_list()):
            write(root, rec(m, *c, policy[m](i, c)))
    sm = tmp_path / "smoke_ids.json"
    sm.write_text(json.dumps({"ids": list(smoke)}))
    return root, sm


def run(tmp_path, root, sm, **kw):
    return A.run(root, sm, tmp_path / "out", **kw)


ALWAYS = lambda mode: (lambda i, c: mode)  # noqa: E731


# ---------------------------------------------------------------------------------------------- hand-computable utility
def test_perfect_never_correct_abstain_utilities(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C"), "B0-EARLIEST": ALWAYS("W"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    s, g = run(tmp_path, root, sm)
    pm = s["per_method"]
    assert pm["V3-OBS"]["mean_U_headline"]["mean"] == pytest.approx(1.0)
    assert pm["B0-EARLIEST"]["mean_U_headline"]["mean"] == pytest.approx(-2.0)
    assert pm["ALWAYS-ABSTAIN"]["mean_U_headline"]["mean"] == 0.0
    # grid: lambda=0.5 -> wrong = -0.5 ; kappa has no effect when n_do = 0
    assert g["mean_U"]["B0-EARLIEST"]["lambda=0.5|kappa=0.1"]["mean"] == pytest.approx(-0.5)
    assert g["mean_U"]["V3-OBS"]["lambda=5|kappa=0"]["mean"] == pytest.approx(1.0)
    assert s["methods_not_run"] == ["V3-OBS-STRICT", "V3-OBS-TOP15", "BARO", "CIRCA", "E-DIAGNOSIS"]
    assert s["break_even_precision_headline"] == pytest.approx(2 / 3)
    assert g["break_even_precision"]["1"] == pytest.approx(0.5)
    assert s["N"] == 20 and s["n_clusters"] == 10 and s["B"] == 4000 and s["seed"] == 7 and s["ci_field"] == "pct95"
    # paired delta V3-OBS - B0-EARLIEST = 3 everywhere at lambda=2
    assert s["paired_delta_U_headline"]["B0-EARLIEST"]["mean"] == pytest.approx(3.0)


def test_n_do_enters_utility(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    r = rec("V3-OBS", "ob", "cpu", 0, "C", n_do=2)
    write(root, r)
    s, g = run(tmp_path, root, sm)
    assert s["n_records_with_n_do_nonzero"]["V3-OBS"] == 1
    assert any("n_do != 0" in w for w in s["warnings"])
    assert g["mean_U"]["V3-OBS"]["lambda=2|kappa=0.1"]["mean"] == pytest.approx(1.0 - 0.1 * 2 / 20)


def test_precision_coverage_ac1_arithmetic(tmp_path):
    # idx 0-5 correct, 6-9 wrong, rest abstain -> answered 10, correct 6, unsafe 4
    pol = lambda i, c: "C" if i < 6 else ("W" if i < 10 else "A")  # noqa: E731
    root, sm = build(tmp_path, {"V3-OBS": pol, "ALWAYS-ABSTAIN": ALWAYS("A")})
    o = run(tmp_path, root, sm)[0]["per_method"]["V3-OBS"]["overall"]
    assert o["coverage"] == pytest.approx(0.5)
    assert o["precision_on_answered"] == pytest.approx(0.6)
    assert o["ac1_all"] == pytest.approx(0.3)
    assert o["unsafe_rate"] == pytest.approx(0.2)
    assert o["unsafe_per_answered"] == pytest.approx(0.4)
    assert o["mean_U_point_lam2_kap0.05"] == pytest.approx(0.3 - 2 * 0.2)
    assert o["n_errors"] == 0 and o["mean_runtime_s"] == pytest.approx(1.0)


def test_precision_null_when_nothing_answered_and_by_group(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("A"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    s = run(tmp_path, root, sm)[0]
    o = s["per_method"]["V3-OBS"]["overall"]
    assert o["precision_on_answered"] is None and o["unsafe_per_answered"] is None and o["coverage"] == 0.0
    assert set(s["per_method"]["V3-OBS"]["by_system"]) == {"ob", "ss"}
    assert set(s["per_method"]["V3-OBS"]["by_fault_type"]) == set(FAULTS)
    assert s["per_method"]["V3-OBS"]["by_system"]["ob"]["n"] == 10


def test_error_count_and_error_scored_as_abstention(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("A"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    write(root, rec("V3-OBS", "ob", "cpu", 0, "A", error="timeout"))
    # an errored record that claims an answer is forced to abstention (plan §8) and reported
    bad = rec("V3-OBS", "ob", "cpu", 1, "C", error="boom")
    write(root, bad)
    s = run(tmp_path, root, sm)[0]
    assert s["error_counts"]["V3-OBS"] == 2
    assert s["per_method"]["V3-OBS"]["overall"]["n_answered"] == 0
    assert s["n_error_records_with_answered_true"]["V3-OBS"] == 1


# --------------------------------------------------------------------------------------------------------- verdict branches
def test_verdict_met(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    h = run(tmp_path, root, sm)[0]["headline"]
    assert h["verdict"] == "MET" and h["ci"][0] > 0 and h["delta_U"] == pytest.approx(1.0)
    md = (tmp_path / "out" / "summary.md").read_text()
    assert md.split("\n\n")[1].startswith("**PRIMARY CRITERION: MET.**")


def test_verdict_worse_than_abstaining(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("W"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    h = run(tmp_path, root, sm)[0]["headline"]
    assert h["verdict"] == "NOT MET (V3-OBS worse than abstaining)" and h["ci"][1] < 0


def test_verdict_inconclusive(tmp_path):
    fi = {f: i for i, f in enumerate(FAULTS)}
    # correct on clusters with even fault index, wrong on odd: cluster utilities +1 / -2 -> CI straddles 0
    pol = lambda i, c: "C" if fi[c[1]] % 2 == 0 else "W"  # noqa: E731
    root, sm = build(tmp_path, {"V3-OBS": pol, "ALWAYS-ABSTAIN": ALWAYS("A")})
    h = run(tmp_path, root, sm)[0]["headline"]
    assert h["verdict"] == "NOT MET (inconclusive)" and h["ci"][0] < 0 < h["ci"][1]


def test_headline_not_evaluable_without_v3_obs(tmp_path):
    root, sm = build(tmp_path, {"ALWAYS-ABSTAIN": ALWAYS("A"), "B0-EARLIEST": ALWAYS("C")})
    s, g = run(tmp_path, root, sm)
    assert s["headline"]["verdict"].startswith("NOT EVALUABLE")
    assert "V3-OBS" in s["methods_not_run"] and g["paired_delta_U_V3-OBS_minus"] == {}


# ------------------------------------------------------------------------------------------------------------- smoke / scope
def test_smoke_ids_dropped_and_counted(tmp_path):
    smoke = [cid("ob", "cpu", 0)]
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C"), "ALWAYS-ABSTAIN": ALWAYS("A")}, smoke=smoke)
    s = run(tmp_path, root, sm, expected_cases=19)[0]
    assert s["N"] == 19 and s["n_smoke_records_dropped"] == 2
    assert s["n_smoke_records_dropped_by_method"] == {"ALWAYS-ABSTAIN": 1, "V3-OBS": 1}


def test_expected_cases_mismatch_fails(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C")})
    with pytest.raises(A.AnalysisError, match="expected-cases 370"):
        run(tmp_path, root, sm, expected_cases=370)


def test_ob_only_scope(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    s = run(tmp_path, root, sm, scope="ob-only")[0]
    assert s["scope_label"] == "RE1-OB only" and s["N"] == 10 and s["n_clusters"] == 5
    assert s["n_by_system"] == {"ob": 10} and s["n_out_of_scope_records_excluded"] == 20
    assert "RE1-OB only" in (tmp_path / "out" / "summary.md").read_text()


# ---------------------------------------------------------------------------------------------------- missing / duplicates
def test_missing_record_fails_then_allow_missing(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    (root / "V3-OBS" / f"{cid('ss', 'loss', 1)}.json").unlink()
    with pytest.raises(A.AnalysisError, match="V3-OBS: 1 of 20 cases have no record"):
        run(tmp_path, root, sm)
    s = run(tmp_path, root, sm, allow_missing=True)[0]
    assert s["n_missing_records"] == {"ALWAYS-ABSTAIN": 0, "V3-OBS": 1}
    assert s["per_method"]["V3-OBS"]["overall"]["n_correct"] == 19
    assert s["per_method"]["V3-OBS"]["overall"]["n"] == 20
    assert s["missing_case_ids"] == {"V3-OBS": [cid("ss", "loss", 1)]}


def test_duplicate_record_fails(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C")})
    recs = A.load_records(root)
    with pytest.raises(A.AnalysisError, match="duplicate record"):
        A.score(recs + [recs[0]], [])
    # a file whose case_id does not match its name is also rejected
    r = rec("V3-OBS", "ob", "cpu", 0, "C")
    (root / "V3-OBS" / "wrong_name.json").write_text(json.dumps(r))
    with pytest.raises(A.AnalysisError, match="file name stem"):
        A.load_records(root)


def test_unexpected_method_dir_fails(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C")})
    write(root, rec("MYSTERY", "ob", "cpu", 0, "C"))
    with pytest.raises(A.AnalysisError, match="unexpected method directory"):
        A.load_records(root)


# -------------------------------------------------------------------------------------------------------------- validation
@pytest.mark.parametrize("patch", [{"correct": True, "unsafe": False},        # answered wrong but marked correct
                                   {"unsafe": False},                         # wrong answer not marked unsafe
                                   {"answered": False}])                      # abstained but still flagged unsafe
def test_correct_unsafe_inconsistency_detected(tmp_path, patch):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("W")})
    r = rec("V3-OBS", "ob", "cpu", 0, "W")
    r.update(patch)
    write(root, r)
    with pytest.raises(A.AnalysisError, match="inconsistent flags"):
        A.load_records(root)


def test_schema_type_errors(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C")})
    r = rec("V3-OBS", "ob", "cpu", 0, "C")
    r["n_do"] = "0"
    write(root, r)
    with pytest.raises(A.AnalysisError, match="n_do"):
        A.load_records(root)
    r = rec("V3-OBS", "ob", "cpu", 0, "C")
    del r["runtime_s"]
    write(root, r)
    with pytest.raises(A.AnalysisError, match="missing keys"):
        A.load_records(root)


def test_always_abstain_must_abstain(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    write(root, rec("ALWAYS-ABSTAIN", "ob", "cpu", 0, "C"))
    with pytest.raises(A.AnalysisError, match="ALWAYS-ABSTAIN answered"):
        run(tmp_path, root, sm)


# ------------------------------------------------------------------------------------------------- determinism / numerics
def test_deterministic_outputs_byte_identical(tmp_path):
    fi = {f: i for i, f in enumerate(FAULTS)}
    pol = lambda i, c: ("C", "W", "A")[(i + fi[c[1]]) % 3]  # noqa: E731
    root, sm = build(tmp_path, {"V3-OBS": pol, "B0-EARLIEST": ALWAYS("W"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    A.run(root, sm, tmp_path / "o1")
    A.run(root, sm, tmp_path / "o2")
    for name in ("summary.json", "grid.json", "summary.md"):
        assert (tmp_path / "o1" / name).read_bytes() == (tmp_path / "o2" / name).read_bytes()
    assert json.loads((tmp_path / "o1" / "summary.json").read_text())["seed"] == 7


def test_mean_u_ci_matches_direct_numpy_bootstrap(tmp_path):
    fi = {f: i for i, f in enumerate(FAULTS)}
    modes = ("C", "W", "A", "C", "A", "W", "C")
    pol = lambda i, c: modes[(i * 3 + fi[c[1]]) % len(modes)]  # noqa: E731
    root, sm = build(tmp_path, {"V3-OBS": pol, "ALWAYS-ABSTAIN": ALWAYS("A")})
    s, g = run(tmp_path, root, sm)
    cases = case_list()
    u = np.array([{"C": 1.0, "W": -2.0, "A": 0.0}[pol(i, c)] for i, c in enumerate(cases)])
    keys = sorted({f"{c[0]}|{c[1]}" for c in cases})
    ix = np.array([keys.index(f"{c[0]}|{c[1]}") for c in cases])
    K = len(keys)
    draws = np.random.default_rng(7).integers(0, K, size=(4000, K))
    cnt = np.bincount(ix, minlength=K).astype(float)
    sums = np.bincount(ix, weights=u, minlength=K)
    means = sums[draws].sum(1) / cnt[draws].sum(1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    cell = g["mean_U"]["V3-OBS"]["lambda=2|kappa=0.05"]
    assert cell["mean"] == pytest.approx(u.mean())
    assert cell["pct95"][0] == pytest.approx(lo, abs=1e-12) and cell["pct95"][1] == pytest.approx(hi, abs=1e-12)
    # paired delta vs ALWAYS-ABSTAIN (U = 0) equals the V3-OBS CI
    d = s["paired_delta_U_headline"]["ALWAYS-ABSTAIN"]
    assert d["pct95"] == cell["pct95"]


def test_cli_main_and_failure_exit_code(tmp_path, capsys):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("C"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    out = tmp_path / "cli_out"
    assert A.main(["--per-case-dir", str(root), "--smoke-ids", str(sm), "--out-dir", str(out)]) == 0
    assert (out / "summary.json").exists() and (out / "grid.json").exists() and (out / "summary.md").exists()
    (root / "V3-OBS" / f"{cid('ob', 'cpu', 0)}.json").unlink()
    assert A.main(["--per-case-dir", str(root), "--smoke-ids", str(sm), "--out-dir", str(out)]) == 2
    assert "no record" in capsys.readouterr().err


# ---------------------------------------------------------------------------------- Amendment 1: V3 arm diagnostics
def test_top15_diagnostics_and_labels(tmp_path):
    root, sm = build(tmp_path, {"V3-OBS": ALWAYS("A"), "ALWAYS-ABSTAIN": ALWAYS("A")})
    for i, c in enumerate(case_list()):
        base = rec("V3-OBS-TOP15", *c, "C" if i % 2 == 0 else "A")
        base.update({"abstain_reason": None if i % 2 == 0 else "NOT_IDENTIFIABLE", "n_services": 40,
                     "n_services_passed": 15, "true_root_in_passed": i % 4 != 3})
        write(root, base)
        v3 = rec("V3-OBS", *c, "A")
        v3.update({"abstain_reason": "GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError", "n_services": 40,
                   "n_services_passed": 40, "true_root_in_passed": True})
        write(root, v3)
    s, _ = run(tmp_path, root, sm)
    d = s["v3_diagnostics"]
    assert d["V3-OBS"]["all"]["by_reason"] == {"GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError": 20}
    assert d["V3-OBS-TOP15"]["all"]["n_answered"] == 10
    assert d["V3-OBS-TOP15"]["all"]["by_reason"] == {"ANSWERED": 10, "NOT_IDENTIFIABLE": 10}
    out = d["top15_true_root_outside"]["all"]
    assert out["n_true_root_outside_top15"] == 5 and out["n_cases_over_15_services"] == 20
    assert out["rate_outside_top15_all"] == pytest.approx(0.25)
    md = (tmp_path / "out" / "summary.md").read_text()
    assert "V3-OBS-TOP15 (SECONDARY / SENSITIVITY)" in md and "V3-OBS (PRIMARY)" in md
    assert s["headline"]["verdict"] != "NOT EVALUABLE (V3-OBS NOT RUN)"
