#!/usr/bin/env python3
"""Run a FROZEN v4 config on one split and write per-case artifacts in the common schema.

  python scripts/v4_run_split.py dev|calib|test --config artifacts/v4/frozen_config.json [--jobs 6]
Per case -> artifacts/v4/<split>/<config_id>/per_case/<case_id>.json:
  case_id, system, fault_type, true_root, ranking (full), predicted_root, answered, score, runtime_s, correct, unsafe, error.
split=test is refused unless RIFT_V4_TEST_UNLOCK=1, artifacts/v4/freeze_hashes.json exists and every frozen file hash still matches.
The config JSON: {config_id, k, topology, prefilter, drift, fci_robust, weights:[wt,wa,wd], C, abstain_mode}; the abstainer comes from
artifacts/v4/calibration/<config_id>/calibration.json (fitted on calib only).  true_root is read only to score the written record.
"""
from __future__ import annotations

import argparse, json, os, signal, sys, time, warnings
from multiprocessing import Pool
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
ART = REPO / "artifacts" / "v4"
CASE_TIMEOUT_S = 900
_CFG = None


def guard(split: str):
    if split == "test":
        from v4_common import guard_test
        guard_test()


def case_ids(split: str):
    from v4_common import split_ids
    return [f"{s}/{c}" for s, c in split_ids(split)]


def work(sid):
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[v] = "1"
    from src.rift.attribution_v4.abstain import Abstainer
    from src.rift.attribution_v4.pipeline import RankWeights, V4Config, extract_features, rank
    from src.rift.external import rcaeval_adapter as A
    cfg, cal = _CFG
    suite, cid = sid.split("/", 1)
    try:
        case = A.load_case(f"/root/testproj/data/views/{suite}", cid)
        obs = A.to_rift_obs(case)
    except Exception as exc:  # noqa: BLE001 - logged with the case id, never retried automatically
        return {"case_id": cid.lower(), "suite": suite, "system": None, "fault_type": None, "true_root": None, "ranking": [], "predicted_root": None,
                "answered": False, "score": None, "runtime_s": 0.0, "correct": False, "unsafe": False, "n_do": 0,
                "error": f"LOAD:{type(exc).__name__}:{str(exc)[:200]}", "crash": True}
    ab = Abstainer.from_json(cal["abstainer"])
    if cfg.get("abstain_mode", "calibrated") != "calibrated":
        ab.threshold, ab.degenerate = (0.5 if cfg["abstain_mode"] == "fixed" else 0.0), None
    vc = V4Config(k=cfg["k"], topology=cfg["topology"], prefilter=cfg.get("prefilter", True), drift=cfg.get("drift", False),
                  fci_robust=cfg.get("fci_robust", False))
    wt, wa, wd = cfg["weights"]
    t0 = time.perf_counter()
    err, fci = None, None
    signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError()))
    signal.alarm(CASE_TIMEOUT_S)
    try:
        feat = extract_features(obs, case.system, vc)            # label-free
        fci = feat.get("fci")
        r = rank(feat, RankWeights(wt, wa, wd))
    except Exception as exc:  # noqa: BLE001
        r, err = {"ranking": [], "conf": None}, f"{type(exc).__name__}"
    finally:
        signal.alarm(0)
    rt = round(time.perf_counter() - t0, 3)
    ranking = r["ranking"]
    ans = bool(ab.decide(r["conf"])) and err is None
    pred = ranking[0] if ans else None
    return {"case_id": case.case_id, "system": case.system, "fault_type": case.fault_type, "true_root": case.true_root,
            "ranking": ranking, "predicted_root": pred, "answered": ans, "score": ab.score(r["conf"]) if r["conf"] else None,
            "runtime_s": rt, "correct": bool(ans and pred == case.true_root), "unsafe": bool(ans and pred != case.true_root),
            "n_do": 0, "error": err, "suite": suite, "fci": fci, "n_services": len(obs["metrics"]),
            "n_cols": int(sum(1 for c in case.raw.columns if c != "time")), "top1_ok": bool(ranking and ranking[0] == case.true_root),
            "ac3": case.true_root in ranking[:3], "method": "V4"}


def main():
    global _CFG
    ap = argparse.ArgumentParser()
    ap.add_argument("split", choices=["dev", "calib", "test"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="debug: first N cases (dev/calib only)")
    ap.add_argument("--out", help="output directory for per-case json (default artifacts/v4/<split>/<config_id>__frozen/per_case)")
    ap.add_argument("--cases-file", help="json list of case ids (subset; used by the orchestrator retry)")
    a = ap.parse_args()
    guard(a.split)
    if a.limit and a.split == "test":
        raise SystemExit("--limit is not allowed on test")
    cfg = json.load(open(a.config))
    cal = json.load(open(ART / "calibration" / cfg["config_id"] / "calibration.json"))
    _CFG = (cfg, cal)
    ids = case_ids(a.split)
    if a.cases_file:
        keep = set(json.load(open(a.cases_file)))
        ids = [i for i in ids if i.split("/", 1)[1] in keep]
    ids = ids[: a.limit or None]
    out = Path(a.out) if a.out else ART / a.split / f"{cfg['config_id']}__frozen" / "per_case"
    out.mkdir(parents=True, exist_ok=True)
    with Pool(a.jobs) as pool:
        for r in pool.imap_unordered(work, ids, chunksize=1):
            (out / f"{r['case_id']}.json").write_text(json.dumps(r, indent=1, sort_keys=True))
            if r.get("error"):
                print(f"CASE-ERROR {r['case_id']} {r['error']}", flush=True)
    rows = [json.load(open(f)) for f in sorted(out.glob("*.json")) if f.name != "summary.json"]
    n = len(rows)
    ans = sum(r["answered"] for r in rows)
    cor = sum(r["correct"] for r in rows)
    summ = {"split": a.split, "config_id": cfg["config_id"], "n": n, "coverage": ans / n, "precision": cor / ans if ans else None,
            "utility_lam2": (cor - 2 * (ans - cor)) / n}
    (out.parent / f"{out.name}_summary.json" if a.out else out.parent / "summary.json").write_text(json.dumps(summ, indent=1))
    print(summ)


if __name__ == "__main__":
    main()
