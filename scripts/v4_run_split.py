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
    if split != "test":
        return
    if os.environ.get("RIFT_V4_TEST_UNLOCK") != "1":
        raise SystemExit("REFUSED: split=test requires RIFT_V4_TEST_UNLOCK=1")
    fz = ART / "freeze_hashes.json"
    if not fz.exists():
        raise SystemExit("REFUSED: artifacts/v4/freeze_hashes.json missing (run scripts/v4_freeze.py first)")
    from v4_freeze import verify
    bad = verify(fz)
    if bad:
        raise SystemExit("REFUSED: frozen hashes do not match the current tree:\n" + "\n".join(bad))


def case_ids(split: str):
    man = json.load(open(ART / "splits" / "split_manifest.json"))["roles"]
    ids = man["test"] if split == "test" else man[split]
    for x in ids:
        assert x.split("/")[0] in ("RE1", "RE2"), f"unsupported suite {x}"
    return ids


def work(sid):
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[v] = "1"
    from src.rift.attribution_v4.abstain import Abstainer
    from src.rift.attribution_v4.pipeline import RankWeights, V4Config, extract_features, rank
    from src.rift.external import rcaeval_adapter as A
    cfg, cal = _CFG
    suite, cid = sid.split("/", 1)
    case = A.load_case(f"/root/testproj/data/views/{suite}", cid)
    obs = A.to_rift_obs(case)
    ab = Abstainer.from_json(cal["abstainer"])
    if cfg.get("abstain_mode", "calibrated") != "calibrated":
        ab.threshold, ab.degenerate = (0.5 if cfg["abstain_mode"] == "fixed" else 0.0), None
    vc = V4Config(k=cfg["k"], topology=cfg["topology"], prefilter=cfg.get("prefilter", True), drift=cfg.get("drift", False),
                  fci_robust=cfg.get("fci_robust", False))
    wt, wa, wd = cfg["weights"]
    t0 = time.perf_counter()
    err = None
    signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError()))
    signal.alarm(CASE_TIMEOUT_S)
    try:
        feat = extract_features(obs, case.system, vc)            # label-free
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
            "n_do": 0, "error": err, "suite": suite}


def main():
    global _CFG
    ap = argparse.ArgumentParser()
    ap.add_argument("split", choices=["dev", "calib", "test"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="debug: first N cases")
    a = ap.parse_args()
    guard(a.split)
    cfg = json.load(open(a.config))
    cal = json.load(open(ART / "calibration" / cfg["config_id"] / "calibration.json"))
    _CFG = (cfg, cal)
    ids = case_ids(a.split)[: a.limit or None]
    out = ART / a.split / f"{cfg['config_id']}__frozen" / "per_case"
    out.mkdir(parents=True, exist_ok=True)
    with Pool(min(a.jobs, 6)) as pool:
        for r in pool.imap_unordered(work, ids, chunksize=2):
            (out / f"{r['case_id']}.json").write_text(json.dumps(r, indent=1, sort_keys=True))
    rows = [json.load(open(f)) for f in sorted(out.glob("*.json"))]
    n = len(rows)
    ans = sum(r["answered"] for r in rows)
    cor = sum(r["correct"] for r in rows)
    summ = {"split": a.split, "config_id": cfg["config_id"], "n": n, "coverage": ans / n, "precision": cor / ans if ans else None,
            "utility_lam2": (cor - 2 * (ans - cor)) / n}
    (out.parent / "summary.json").write_text(json.dumps(summ, indent=1))
    print(summ)


if __name__ == "__main__":
    main()
