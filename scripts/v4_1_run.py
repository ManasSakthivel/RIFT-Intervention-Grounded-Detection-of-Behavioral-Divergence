#!/usr/bin/env python3
"""Run the FROZEN RIFT v4.1 on a views directory + id list; per-case JSON in the v4 schema (method "V4.1").

  python scripts/v4_1_run.py --views DIR --ids-file FILE --out DIR [--jobs N]
  python scripts/v4_1_run.py --fresh --out DIR [--jobs N]      # views/ids from scripts/v4fresh_common.py after guard_fresh()
ids-file: one case id per line (an optional "<suite>/" prefix is stripped) or a JSON list.  --jobs <= 7.
Pipeline = frozen v4 (extract_features -> rank, artifacts/v4/frozen_config.json) -> v4.1 DecisionRule (artifacts/v4_1/calibration.json).
Besides the v4 schema each record carries v4_answered / v4_score (the underlying frozen v4 decision: v4 abstainer from its own calibration),
v41_reason, v41_threshold.  ``score`` is the v4.1 probability.  true_root is read only to score the written record.
"""
from __future__ import annotations

import argparse, json, os, signal, sys, time, warnings
from multiprocessing import Pool
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
ART4 = REPO / "artifacts" / "v4"
ART41 = REPO / "artifacts" / "v4_1"
CASE_TIMEOUT_S = 900
_STATE = None


def read_ids(path):
    txt = Path(path).read_text().strip()
    xs = json.loads(txt) if txt.startswith("[") else [l.strip() for l in txt.splitlines() if l.strip() and not l.startswith("#")]
    return [x.split("/", 1)[1] if "/" in x else x for x in xs]


def work(cid):
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[v] = "1"
    from src.rift.attribution_v4.abstain import Abstainer
    from src.rift.attribution_v4.pipeline import RankWeights, V4Config, extract_features, rank
    from src.rift.attribution_v4_1.rule import DecisionRule
    from src.rift.external import rcaeval_adapter as A
    views, cfg, cal4, cal41, suite = _STATE
    try:
        case = A.load_case(views, cid)
        obs = A.to_rift_obs(case)
    except Exception as exc:  # noqa: BLE001
        return {"case_id": cid.lower(), "suite": suite, "system": None, "fault_type": None, "true_root": None, "ranking": [], "predicted_root": None,
                "answered": False, "score": None, "runtime_s": 0.0, "correct": False, "unsafe": False, "n_do": 0,
                "error": f"LOAD:{type(exc).__name__}:{str(exc)[:200]}", "crash": True, "method": "V4.1", "v4_answered": False, "v4_score": None}
    ab = Abstainer.from_json(cal4["abstainer"])
    rule = DecisionRule.from_json(cal41)
    vc = V4Config(k=cfg["k"], topology=cfg["topology"], prefilter=cfg.get("prefilter", True), drift=cfg.get("drift", False),
              fci_robust=cfg.get("fci_robust", False))
    wt, wa, wd = cfg["weights"]
    t0 = time.perf_counter()
    err, fci, gates = None, None, None
    signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError()))
    signal.alarm(CASE_TIMEOUT_S)
    try:
        feat = extract_features(obs, case.system, vc)            # label-free
        fci = feat.get("fci")
        gates = {k: feat[k] for k in ("fci", "n_nodes", "n_div_all", "n_edges", "n_forbidden", "cands")}
        r = rank(feat, RankWeights(wt, wa, wd))
    except Exception as exc:  # noqa: BLE001
        r, err = {"ranking": [], "conf": None}, f"{type(exc).__name__}"
    finally:
        signal.alarm(0)
    rt = round(time.perf_counter() - t0, 3)
    ranking = r["ranking"]
    v4_ans = bool(ab.decide(r["conf"])) and err is None
    v4_score = ab.score(r["conf"]) if r["conf"] else None
    rec = {"system": case.system, "ranking": ranking, "conf": r["conf"], "gates": gates}
    d = rule.decide(rec) if err is None else {"answer": False, "score": None, "threshold": None, "reason": "ERROR"}
    ans = bool(d["answer"])
    pred = ranking[0] if ans else None
    return {"case_id": case.case_id, "system": case.system, "fault_type": case.fault_type, "true_root": case.true_root,
            "ranking": ranking, "predicted_root": pred, "answered": ans, "score": d["score"],
            "runtime_s": rt, "correct": bool(ans and pred == case.true_root), "unsafe": bool(ans and pred != case.true_root),
            "n_do": 0, "error": err, "suite": suite, "fci": fci, "n_services": len(obs["metrics"]),
            "n_cols": int(sum(1 for c in case.raw.columns if c != "time")), "top1_ok": bool(ranking and ranking[0] == case.true_root),
            "ac3": case.true_root in ranking[:3], "method": "V4.1", "v4_answered": v4_ans, "v4_score": v4_score,
            "v41_reason": d["reason"], "v41_threshold": d["threshold"]}


def main():
    global _STATE
    ap = argparse.ArgumentParser()
    ap.add_argument("--views")
    ap.add_argument("--ids-file")
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--fresh", action="store_true", help="views/ids from scripts/v4fresh_common.py (guard_fresh() is called first)")
    a = ap.parse_args()
    if a.jobs > 7:
        raise SystemExit("--jobs must be <= 7 (shared machine)")
    if a.fresh:
        import v4fresh_common as F
        F.guard_fresh()
        views, ids = F.FRESH_VIEW, [x.split("/", 1)[1] if "/" in x else x for x in F.fresh_ids()]
    else:
        if not (a.views and a.ids_file):
            ap.error("--views and --ids-file are required unless --fresh")
        views, ids = a.views, read_ids(a.ids_file)
    fz = json.load(open(ART41 / "frozen_config.json"))
    cfg = json.load(open(ART4 / "frozen_config.json"))
    cal4 = json.load(open(ART4 / "calibration" / cfg["config_id"] / "calibration.json"))
    cal41 = json.load(open(ART41 / "calibration.json"))
    assert cal41["config_hash"] == fz["config_hash"], "calibration.json does not belong to frozen_config.json"
    _STATE = (str(views), cfg, cal4, cal41, Path(str(views)).name)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with Pool(a.jobs) as pool:
        for r in pool.imap_unordered(work, ids, chunksize=1):
            (out / f"{r['case_id']}.json").write_text(json.dumps(r, indent=1, sort_keys=True))
            if r.get("error"):
                print(f"CASE-ERROR {r['case_id']} {r['error']}", flush=True)
    rows = [json.load(open(f)) for f in sorted(out.glob("*.json"))]
    n = len(rows)
    ans, cor = sum(r["answered"] for r in rows), sum(r["correct"] for r in rows)
    a4 = sum(r["v4_answered"] for r in rows)
    c4 = sum(bool(r["v4_answered"] and r["top1_ok"]) for r in rows)
    summ = {"method": "V4.1", "config_id": fz["config_id"], "n": n, "coverage": ans / n, "precision": cor / ans if ans else None,
            "utility_lam2": (cor - 2 * (ans - cor)) / n,
            "v4": {"coverage": a4 / n, "precision": c4 / a4 if a4 else None, "utility_lam2": (c4 - 2 * (a4 - c4)) / n}}
    (out.parent / f"{out.name}_summary.json").write_text(json.dumps(summ, indent=1))
    print(summ)


if __name__ == "__main__":
    main()
