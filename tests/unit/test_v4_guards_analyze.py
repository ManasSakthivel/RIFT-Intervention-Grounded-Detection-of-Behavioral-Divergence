"""Unit tests: test-split guards (all runners), split wiring, orchestrator crash policy, analyzer statistics."""
import json, os, subprocess, sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import v4_common as C          # noqa: E402
import v4_freeze as FZ         # noqa: E402
import v4_analyze as AN        # noqa: E402
import v4_test_all as TA       # noqa: E402


def _run(args, unlock=False):
    env = {k: v for k, v in os.environ.items() if k != "RIFT_V4_TEST_UNLOCK"}
    if unlock:
        env["RIFT_V4_TEST_UNLOCK"] = "1"
    return subprocess.run([sys.executable] + args, cwd=REPO, env=env, capture_output=True, text=True, timeout=120)


# ------------------------------------------------------------------------------------------------ guard
def test_guard_requires_env(tmp_path):
    with pytest.raises(SystemExit, match="RIFT_V4_TEST_UNLOCK"):
        C.guard_test(tmp_path, env={})


def test_guard_requires_freeze_file(tmp_path):
    with pytest.raises(SystemExit, match="freeze_hashes.json missing"):
        C.guard_test(tmp_path, env={"RIFT_V4_TEST_UNLOCK": "1"})


def test_guard_hash_mismatch_and_match(tmp_path):
    cfg = REPO / "artifacts/v4/frozen_config.json"
    files = FZ.compute(cfg)
    fz = tmp_path / "freeze_hashes.json"
    bad = dict(files); k = sorted(bad)[0]; bad[k] = "0" * 64
    fz.write_text(json.dumps({"config": str(cfg.relative_to(REPO)), "files": bad}))
    with pytest.raises(SystemExit, match="do not match"):
        C.guard_test(tmp_path, env={"RIFT_V4_TEST_UNLOCK": "1"})
    fz.write_text(json.dumps({"config": str(cfg.relative_to(REPO)), "files": files}))
    C.guard_test(tmp_path, env={"RIFT_V4_TEST_UNLOCK": "1"})          # passes when every hash matches


def test_freeze_tracks_all_test_path_files():
    files = set(FZ.compute(REPO / "artifacts/v4/frozen_config.json"))
    for need in ("scripts/v4_run_split.py", "scripts/v4_baseline_run.py", "scripts/v4_baseline_run_b.py", "scripts/v4_test_all.py",
                 "scripts/v4_analyze.py", "scripts/v4_common.py", "artifacts/v4/baselines_frozen_config.json",
                 "artifacts/v4/baselines/baro/chosen_config.json", "src/rift/external/methods.py"):
        assert need in files, need
    assert any(f.startswith("src/rift/attribution_v3/") for f in files) and any(f.startswith("src/rift/fci/") for f in files)


@pytest.mark.parametrize("args", [
    ["scripts/v4_run_split.py", "test", "--config", "artifacts/v4/frozen_config.json"],
    ["scripts/v4_baseline_run.py", "baro", "test"],
    ["scripts/v4_baseline_run.py", "baro", "test", "--finalize"],
    ["scripts/v4_baseline_run_b.py", "--splits", "test"],
    ["scripts/v4_test_all.py", "--dry-run"],
])
def test_every_runner_refuses_test_without_unlock(args):
    r = _run(args)
    assert r.returncode != 0 and "REFUSED" in (r.stdout + r.stderr), r.stdout + r.stderr


def test_runners_refuse_test_with_unlock_but_no_freeze_file():
    if (C.ART / "freeze_hashes.json").exists():
        pytest.skip("tree already frozen")
    r = _run(["scripts/v4_run_split.py", "test", "--config", "artifacts/v4/frozen_config.json"], unlock=True)
    assert r.returncode != 0 and "freeze_hashes.json missing" in (r.stdout + r.stderr)


# ------------------------------------------------------------------------------------------------ split wiring
def test_split_wiring():
    t, d, c = C.split_ids("test"), C.split_ids("dev"), C.split_ids("calib")
    assert len(t) == 270 and all(s == "RE2" for s, _ in t)
    assert all(s == "RE1" for s, _ in d + c)
    assert len({x for _, x in t}) == 270
    systems = {x.split("_")[0] for _, x in t}
    assert systems == {"ob", "ss", "tt"}
    assert any(x.split("_")[-2] == "socket" for _, x in t)          # socket flows through as an ordinary case
    with pytest.raises(SystemExit):
        C.split_ids("heldout")


def test_adapter_parses_socket_case_id():
    from src.rift.external import rcaeval_adapter as A
    assert A._parse_case_id("ob_checkoutservice_socket_3") == ("ob", "checkoutservice", "socket", 3)


# ------------------------------------------------------------------------------------------------ orchestrator
def test_process_budget_and_jobs():
    assert sum(TA.JOBS.values()) <= 14
    assert {TA.job_of(l) for l in C.ALL_LABELS} == set(TA.JOBS)
    assert set(C.ALL_LABELS) == {l for j in TA.JOBS for l in TA.labels_of(j)}


def test_classify_crash_vs_method_error(tmp_path):
    ids = [("RE2", f"ob_x_cpu_{i}") for i in range(1, 5)]
    d = tmp_path / "v4"; d.mkdir()
    (d / "ob_x_cpu_1.json").write_text(json.dumps({"error": None}))
    (d / "ob_x_cpu_2.json").write_text(json.dumps({"error": "TimeoutError"}))         # method error: a result, not a crash
    (d / "ob_x_cpu_3.json").write_text(json.dumps({"error": "LOAD:KeyError:x", "crash": True}))
    r = TA.classify(tmp_path, ids, ["v4"])["v4"]
    assert [c["case_id"] for c in r["crash"]] == ["ob_x_cpu_3", "ob_x_cpu_4"]
    assert {c["kind"] for c in r["crash"]} == {"load_crash", "missing_record"}
    assert r["method_error"] == ["ob_x_cpu_2"]


def test_no_automatic_rerun_and_limit_refused(tmp_path):
    d = tmp_path / "ALWAYS-ABSTAIN"; d.mkdir()
    (d / "ob_adservice_delay_1.json").write_text("{}")
    with pytest.raises(SystemExit, match="REFUSED"):
        TA.main(["--split", "calib", "--out-root", str(tmp_path), "--dry-run"])         # existing results, no --retry-crashed
    with pytest.raises(SystemExit, match="no crash_ledger|nothing to retry"):
        TA.main(["--split", "calib", "--out-root", str(tmp_path), "--retry-crashed", "--dry-run"])
    with pytest.raises(SystemExit):
        TA.main(["--split", "calib", "--dry-run"])                                      # non-test needs --out-root
    cmds = TA.commands("rcd", "calib", tmp_path)
    assert cmds[0][0] == TA.PY311 and "--finalize" in cmds[1]


# ------------------------------------------------------------------------------------------------ analyzer
def test_holm():
    adj = AN.holm([0.01, 0.04, 0.03])
    assert adj == pytest.approx([0.03, 0.06, 0.06])
    assert AN.holm([0.5]) == [0.5]
    assert AN.holm([0.4, 0.4]) == pytest.approx([0.8, 0.8])


def test_break_even():
    assert AN.break_even(8, 4, 0) == pytest.approx(2.0)
    assert AN.break_even(8, 0, 0) == float("inf")
    assert AN.break_even(0, 3, 0) == 0.0


def _rec(cid, sy, ft, ans, ok, score=None, ranking=("a",)):
    return {"case_id": cid, "system": sy, "fault_type": ft, "true_root": "a", "predicted_root": ("a" if ok else "b") if ans else None,
            "answered": ans, "n_do": 0, "ranking": list(ranking) if ok or ans else ["b", "a"], "score": score, "error": None}


def _write(tmp, name, recs):
    d = tmp / name; d.mkdir(parents=True)
    for r in recs:
        (d / f"{r['case_id']}.json").write_text(json.dumps(r))
    return d


def test_analyzer_end_to_end(tmp_path):
    rng = np.random.default_rng(0)
    cases = [(f"{s}_{i}_{ft}", s, ft) for s in ("ob", "ss") for ft in ("cpu", "mem", "delay") for i in range(10)]
    v4, aa, v3 = [], [], []
    for k, (cid, s, ft) in enumerate(cases):
        ans = k % 2 == 0
        ok = ans and (k % 10 != 0)                 # 30 answered, 3 wrong... deterministic
        v4.append(_rec(cid, s, ft, ans, ok, score=0.9 if ans else 0.1))
        aa.append(_rec(cid, s, ft, False, False))
        v3.append(_rec(cid, s, ft, k % 3 == 0, k % 3 == 0 and k % 6 != 0, score=1.0))
    dirs = {"v4": _write(tmp_path, "v4", v4), "ALWAYS-ABSTAIN": _write(tmp_path, "aa", aa), "V3-OBS": _write(tmp_path, "v3", v3)}
    res = AN.analyze("dev", B=500, seed=7, out_dir=tmp_path / "out", dirs=dirs, root=tmp_path)
    m = res["methods"]["v4"]
    n_ans = sum(r["answered"] for r in v4); n_cor = sum(1 for r in v4 if r["answered"] and r["predicted_root"] == "a")
    assert m["n"] == 60 and res["n_clusters"] == 6
    assert m["coverage"] == pytest.approx(n_ans / 60) and m["ac1"] == pytest.approx(n_cor / 60)
    assert m["U"] == pytest.approx((n_cor - 2 * (n_ans - n_cor)) / 60)
    assert m["break_even_lambda"] == pytest.approx(n_cor / (n_ans - n_cor))
    assert m["U_ci"][0] <= m["U"] <= m["U_ci"][1]
    hb = res["confirmatory"]["H-B"]
    assert hb["U_diff"]["diff"] == pytest.approx(m["U"])            # always-abstain has U = 0 on every case
    assert hb["ci_lower_gt_0"] == (hb["U_diff"]["ci"][0] > 0)
    assert "H-A" in res["confirmatory"] and res["confirmatory"]["holm_family"] == ["H-A", "H-B"]
    for f in ("main_table.csv", "paired.csv", "per_system.csv", "per_fault.csv", "curves.csv", "report.md", "coverage_precision.png", "confirmatory.json"):
        assert (tmp_path / "out" / f).exists(), f
    res2 = AN.analyze("dev", B=500, seed=7, out_dir=tmp_path / "out2", dirs=dirs, root=tmp_path)
    assert res2["methods"]["v4"]["U_ci"] == m["U_ci"]               # fixed seed => identical CIs


def test_bootstrap_clusters_use_system_x_fault():
    b = AN.Boot(["a|x", "a|x", "b|y"], 100, 7)
    assert b.K == 2 and b.draw.shape == (100, 2)
