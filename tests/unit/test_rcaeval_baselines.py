"""Tests for the RCAEval baseline wrapper (BARO / CIRCA / E-Diagnosis).

(a) pure-function / subprocess-plumbing tests: use a fake worker script, no RCAEval and no data;
(b) one integration test per baseline on the 5 SMOKE cases only (plan §9 / R4): skipped cleanly when the RCAEval
    env python or the smoke data is absent.
"""
from __future__ import annotations

import json
import os
import sys
import textwrap
from pathlib import Path

import pytest

from rift.external import rcaeval_baselines as rb

REPO = Path(__file__).resolve().parents[2]
WORKER = REPO / "scripts" / "external_rcaeval_baseline_worker.py"
SERVICES = ["frontend", "cartservice", "carts", "carts-db", "ts-auth-service"]
SCHEMA = {
    "case_id", "system", "fault_type", "method", "answered", "predicted_root",
    "true_root", "correct", "unsafe", "n_do", "runtime_s", "error",
}


# ───────────────────────────── (a) pure functions ─────────────────────────────
@pytest.mark.parametrize(
    "rank1,expected",
    [
        ("cartservice_cpu", "cartservice"),
        ("carts-db_mem", "carts-db"),          # longest match wins over 'carts'
        ("carts_latency", "carts"),
        ("ts-auth-service_cpu", "ts-auth-service"),
        ("frontend", "frontend"),               # bare service name
        ("unknownsvc_cpu", "unknownsvc"),       # unknown -> metric stripped at last underscore
        ("a_b_c_cpu", "a_b_c"),                 # last underscore
        ("cartservice2_cpu", "cartservice2"),   # no boundary match with 'cartservice' -> unknown
        ("nounderscore", "nounderscore"),
    ],
)
def test_parse_predicted_root(rank1, expected):
    assert rb.parse_predicted_root(rank1, SERVICES) == expected


def test_normalize_method_and_names():
    assert rb.normalize_method("BARO") == "baro"
    assert rb.normalize_method("E-Diagnosis") == "e_diagnosis"
    assert rb.normalize_method("e_diagnosis") == "e_diagnosis"
    assert rb.METHOD_NAMES == {"baro": "BARO", "circa": "CIRCA", "e_diagnosis": "E-DIAGNOSIS"}
    with pytest.raises(ValueError):
        rb.normalize_method("rcd")


def _rec(ranks, error=None, true_root="cartservice", method="baro"):
    return rb.make_record(
        case_id="c1", system="OB", fault_type="cpu", method=method, true_root=true_root,
        ranks=ranks, services=SERVICES, runtime_s=1.23456, error=error,
    )


def test_record_correct():
    r = _rec(["cartservice_cpu", "frontend_cpu"])
    assert set(r) == SCHEMA
    assert (r["answered"], r["correct"], r["unsafe"]) == (True, True, False)
    assert r["predicted_root"] == "cartservice" and r["n_do"] == 0 and r["method"] == "BARO"
    assert r["runtime_s"] == 1.235 and r["error"] is None


def test_record_wrong_is_unsafe():
    r = _rec(["frontend_latency"])
    assert (r["answered"], r["correct"], r["unsafe"]) == (True, False, True)
    assert r["predicted_root"] == "frontend"


def test_record_unknown_service_is_wrong_not_abstained():
    r = _rec(["mystery_cpu"])
    assert (r["answered"], r["correct"], r["unsafe"]) == (True, False, True)
    assert r["predicted_root"] == "mystery"


def test_record_empty_ranks_is_abstention():
    r = _rec([])
    assert (r["answered"], r["correct"], r["unsafe"]) == (False, False, False)
    assert r["predicted_root"] is None


def test_record_error_is_abstention_even_with_ranks():
    r = _rec(["cartservice_cpu"], error="boom")
    assert (r["answered"], r["correct"], r["unsafe"]) == (False, False, False)
    assert r["error"] == "boom" and r["predicted_root"] is None


@pytest.mark.parametrize("key,name", [("baro", "BARO"), ("circa", "CIRCA"), ("e_diagnosis", "E-DIAGNOSIS")])
def test_record_method_names(key, name):
    assert _rec(["frontend_cpu"], method=key)["method"] == name


def test_parse_worker_stdout():
    out = rb.parse_worker_stdout('noise\n{"method": "baro", "ranks": ["a_cpu"], "runtime_s": 1, "error": null}\n')
    assert out["ranks"] == ["a_cpu"]
    for bad in ["", "no json here", '{"method": "baro"}', '{"ranks": "a_cpu"}']:
        with pytest.raises(ValueError):
            rb.parse_worker_stdout(bad)


# ───────────────────── (a) subprocess handling with a fake worker ─────────────────────
def _fake_worker(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "fake_worker.py"
    p.write_text(textwrap.dedent(body))
    return p


@pytest.fixture()
def case_files(tmp_path):
    csv = tmp_path / "slice.csv"
    csv.write_text("time,cartservice_cpu\n1,1.0\n")
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"case_id": "ob_cartservice_cpu_1", "inject_time": 1, "services": SERVICES, "columns": []}))
    return csv, meta


def _run(case_files, worker, true_root="cartservice", method="baro", timeout_s=20, python=None):
    csv, meta = case_files
    return rb.run_baseline(
        method, str(csv), str(meta), true_root, "OB", "cpu",
        python=python or sys.executable, timeout_s=timeout_s, worker_script=str(worker),
    )


def test_run_baseline_success_correct(tmp_path, case_files):
    w = _fake_worker(tmp_path, """
        import json, sys
        a = sys.argv
        assert a[a.index("--method") + 1] == "e_diagnosis"
        print("some noise line")
        print(json.dumps({"method": "e_diagnosis", "ranks": ["cartservice_cpu", "frontend_cpu"], "runtime_s": 0.1, "error": None}))
    """)
    r = _run(case_files, w, method="E-DIAGNOSIS")
    assert set(r) == SCHEMA
    assert r["method"] == "E-DIAGNOSIS" and r["case_id"] == "ob_cartservice_cpu_1"
    assert (r["answered"], r["correct"], r["unsafe"], r["n_do"], r["error"]) == (True, True, False, 0, None)


def test_run_baseline_success_wrong(tmp_path, case_files):
    w = _fake_worker(tmp_path, """
        import json
        print(json.dumps({"method": "circa", "ranks": ["frontend_latency"], "runtime_s": 0.1, "error": None}))
    """)
    r = _run(case_files, w, method="circa")
    assert (r["answered"], r["correct"], r["unsafe"], r["predicted_root"], r["method"]) == (True, False, True, "frontend", "CIRCA")


def test_run_baseline_worker_reported_error(tmp_path, case_files):
    w = _fake_worker(tmp_path, """
        import json
        print(json.dumps({"method": "baro", "ranks": [], "runtime_s": 0.1, "error": "ValueError: bad"}))
    """)
    r = _run(case_files, w)
    assert (r["answered"], r["correct"], r["unsafe"]) == (False, False, False)
    assert r["error"] == "ValueError: bad"


def test_run_baseline_empty_ranks_no_error(tmp_path, case_files):
    w = _fake_worker(tmp_path, """
        import json
        print(json.dumps({"method": "baro", "ranks": [], "runtime_s": 0.1, "error": None}))
    """)
    r = _run(case_files, w)
    assert (r["answered"], r["correct"], r["unsafe"], r["error"]) == (False, False, False, None)


def test_run_baseline_timeout(tmp_path, case_files):
    w = _fake_worker(tmp_path, "import time; time.sleep(30)")
    r = _run(case_files, w, timeout_s=1)
    assert (r["answered"], r["correct"], r["unsafe"]) == (False, False, False)
    assert "timeout" in r["error"] and r["runtime_s"] < 15


def test_run_baseline_crash_with_traceback(tmp_path, case_files):
    w = _fake_worker(tmp_path, "raise RuntimeError('worker exploded')")
    r = _run(case_files, w)
    assert (r["answered"], r["correct"], r["unsafe"]) == (False, False, False)
    assert r["error"] and "worker output invalid" in r["error"]


def test_run_baseline_garbage_output(tmp_path, case_files):
    r = _run(case_files, _fake_worker(tmp_path, "print('not json')"))
    assert r["answered"] is False and r["error"]


def test_run_baseline_missing_python_never_raises(tmp_path, case_files):
    w = _fake_worker(tmp_path, "print('x')")
    r = _run(case_files, w, python=str(tmp_path / "no_such_python"))
    assert r["answered"] is False and r["error"] and set(r) == SCHEMA


def test_run_baseline_unreadable_meta_never_raises(tmp_path):
    r = rb.run_baseline("baro", str(tmp_path / "x.csv"), str(tmp_path / "nometa.json"), "a", "OB", "cpu")
    assert set(r) == SCHEMA and r["answered"] is False and "meta_json" in r["error"]


def test_run_baseline_unknown_method_never_raises(tmp_path, case_files):
    r = _run(case_files, _fake_worker(tmp_path, "print('x')"), method="rcd")
    assert r["answered"] is False and "unknown RCAEval baseline" in r["error"] and set(r) == SCHEMA


def test_run_baseline_strips_pythonpath(tmp_path, case_files, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/definitely/not/for/the/rcaeval/env")
    w = _fake_worker(tmp_path, """
        import json, os
        err = None if "PYTHONPATH" not in os.environ else "PYTHONPATH leaked"
        print(json.dumps({"method": "baro", "ranks": ["cartservice_cpu"], "runtime_s": 0, "error": err}))
    """)
    assert _run(case_files, w)["error"] is None


# ─────────────────── worker contract (RCAEval env, synthetic data, no dataset) ───────────────────
def _rcaeval_python() -> str:
    py = rb.resolve_python()
    if not Path(py).exists():
        pytest.skip(f"RCAEval env python not found: {py}")
    return py


def test_worker_baro_on_synthetic_data(tmp_path):
    py = _rcaeval_python()
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(0)
    n = 600
    df = pd.DataFrame({
        "time": np.arange(n) + 1_000_000,
        "svcA_cpu": rng.normal(size=n), "svcB_cpu": rng.normal(size=n), "svcB_mem": rng.normal(size=n),
    })
    df.loc[300:, "svcA_cpu"] += 25
    csv, meta = tmp_path / "s.csv", tmp_path / "s.json"
    df.to_csv(csv, index=False)
    meta.write_text(json.dumps({"case_id": "ob_svcA_cpu_1", "inject_time": 1_000_300, "services": ["svcA", "svcB"], "columns": list(df.columns[1:])}))
    r = rb.run_baseline("baro", str(csv), str(meta), "svcA", "OB", "cpu", python=py, timeout_s=120)
    assert r["error"] is None and r["predicted_root"] == "svcA" and r["correct"] is True


# ───────────────────── (b) integration: SMOKE cases only (R4) ─────────────────────
EXT = REPO.parent / "data" / "external"
SMOKE_JSON = EXT / "smoke_ids.json"
RCA_DIR = EXT / "rcaeval"
SMOKE_N = 5


def _load_smoke():
    """-> list of dicts {id, raw_path}; skips if env/data absent. Only the 5 smoke cases are ever read."""
    if not (RCA_DIR / "_DOWNLOAD_COMPLETE").exists() or not SMOKE_JSON.exists():
        pytest.skip("RCAEval RE1 smoke data absent")
    spec = json.loads(SMOKE_JSON.read_text())
    ids, paths = spec["ids"], spec["raw_paths"]
    if isinstance(paths, dict):
        paths = [paths[i] for i in ids]
    assert len(ids) == len(paths) == SMOKE_N
    # raw_paths are relative to data/external/rcaeval
    return [{"id": i, "raw_path": str(RCA_DIR / p)} for i, p in zip(ids, paths)]


def _cut_window(case_dir: Path, out_dir: Path, case_id: str):
    """Private helper (does not depend on the real adapter): [inject-600, inject+600] raw window of one case."""
    import pandas as pd

    simple, raw = case_dir / "simple_data.csv", case_dir / "data.csv"
    table = simple if simple.exists() else raw  # RCAEval metric_files() preference
    df = pd.read_csv(table)
    if "time.1" in df:
        df = df.drop(columns=["time.1"])
    inject = int((case_dir / "inject_time.txt").read_text().splitlines()[0].strip())
    win = df[(df["time"] >= inject - 600) & (df["time"] <= inject + 600)]
    cols = [c for c in win.columns if c != "time"]
    services = sorted({c.split("_")[0] for c in cols})
    csv, meta = out_dir / f"{case_id}.csv", out_dir / f"{case_id}.json"
    win.to_csv(csv, index=False)
    meta.write_text(json.dumps({"case_id": case_id, "inject_time": inject, "services": services, "columns": cols}))
    return csv, meta


def _case_parts(case_id: str):
    # normalised id: {system}_{service}_{fault}_{rep}; service may contain '-' but not '_'
    system, *mid, fault, _rep = case_id.split("_")
    return system.upper(), "_".join(mid), fault


@pytest.mark.parametrize("method", ["baro", "circa", "e_diagnosis"])
def test_smoke_integration(method, tmp_path):
    py = _rcaeval_python()
    cases = _load_smoke()
    summary = []
    for c in cases:
        case_dir = Path(c["raw_path"])
        case_dir = case_dir if case_dir.is_dir() else case_dir.parent
        csv, meta = _cut_window(case_dir, tmp_path, c["id"])
        system, true_root, fault = _case_parts(c["id"])
        rec = rb.run_baseline(method, str(csv), str(meta), true_root, system, fault, python=py, timeout_s=900)
        summary.append(rec)
        assert set(rec) == SCHEMA
        assert rec["method"] == rb.METHOD_NAMES[method] and rec["n_do"] == 0
        assert isinstance(rec["answered"], bool) and rec["error"] is None or rec["answered"] is False
        if rec["answered"]:
            assert isinstance(rec["predicted_root"], str) and rec["unsafe"] == (not rec["correct"])
    print(json.dumps(summary, indent=1))
    # plumbing check: at least one smoke case must have run without a worker error
    assert any(r["error"] is None for r in summary), [r["error"] for r in summary]
