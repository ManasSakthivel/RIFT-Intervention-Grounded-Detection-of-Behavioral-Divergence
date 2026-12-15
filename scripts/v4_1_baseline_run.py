#!/usr/bin/env python3
"""v4.1 baseline runner (runs the FROZEN chosen configs; nothing is tuned or refit here).

    PYTHONPATH=<repo> /root/testproj/venvs/rcaeval/bin/python scripts/v4_1_baseline_run.py --method M --views DIR --ids-file FILE --out DIR --jobs N [--fresh]

M in {baro, e_diagnosis, microrca, rcd, circa}  -> writes DIR/<M>/<case>.json (raw ranking, always answers if anything ranked) and
                                                  DIR/<M>_cal/<case>.json (frozen calibrated abstainer applied), common per-case schema of
                                                  scripts/v4_baseline_run.py::rows_for (answered / predicted_root / correct / unsafe / ranked / scores ...).
M in {ALWAYS-ABSTAIN, V3-OBS}                    -> DIR/<M>/<case>.json (schema of scripts/v4_baseline_run_b.py::rec); V3-OBS needs the repo python env
                                                  (src.rift.attribution_v3), ALWAYS-ABSTAIN works anywhere.
--ids-file: JSON list or one id per line; "RE1/xyz" or bare "xyz" (the suite prefix is dropped).  Frozen config + abstainer come from
artifacts/v4_1/baselines/<M>/{chosen_config,calibration}.json.  A per-case failure / timeout (CASE_TIMEOUT_S of the v4 runner) = no ranking = abstention
(recorded in "error").  --fresh: guard_fresh() of scripts/v4fresh_common.py is called, ids = fresh_ids(), views = FRESH_VIEW (explicit --views/--ids-file ignored).
"""
from __future__ import annotations

import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
import importlib.util
import json
import sys
import time
import warnings
from multiprocessing import Pool
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
BASE = REPO / "artifacts" / "v4_1" / "baselines"
BASELINES = ("baro", "e_diagnosis", "microrca", "rcd", "circa")
SPECIAL = ("ALWAYS-ABSTAIN", "V3-OBS")
NI_FROM_RANKED = ("rcd", "circa")       # abstainer features for these use len(ranked) as the "#indicators" feature (see calibration.json note)


def _adapter():
    spec = importlib.util.spec_from_file_location("rcaeval_adapter", REPO / "src" / "rift" / "external" / "rcaeval_adapter.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["rcaeval_adapter"] = m
    spec.loader.exec_module(m)
    return m


def read_ids(path):
    txt = Path(path).read_text().strip()
    ids = json.loads(txt) if txt.startswith("[") else [x.strip() for x in txt.splitlines() if x.strip()]
    return [str(x).split("/", 1)[-1].lower() for x in ids]


def _write(out, label, cid, rec):
    d = Path(out) / label
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{cid}.json").write_text(json.dumps(rec, indent=1, sort_keys=True))


def worker(a):
    method, views, cid, out = a
    ad = _adapter()
    try:
        case = ad.load_case(views, cid)
    except Exception as exc:  # noqa: BLE001
        err = f"LOAD:{type(exc).__name__}:{str(exc)[:200]}"
        return cid, err
    if method == "ALWAYS-ABSTAIN":
        _write(out, method, cid, _common(method, case, [], False, None, 0.0))
        return cid, None
    if method == "V3-OBS":
        from src.rift.external import methods as M
        obs = ad.to_rift_obs(case)
        t0 = time.perf_counter()
        err, r3 = None, {"reached": False, "first_target": None, "abstain_reason": None}
        try:
            r3 = M.run_v3_front(obs, cid)
        except Exception as exc:  # noqa: BLE001
            err = type(exc).__name__
        ans = bool(r3["reached"]) and err is None
        p3 = r3["first_target"]
        rec = _common(method, case, [p3] if ans and p3 else [], ans, 1.0 if ans else None, time.perf_counter() - t0)
        rec["error"], rec["abstain_reason"] = err, err or r3["abstain_reason"]
        _write(out, method, cid, rec)
        return cid, err
    import v4_1_baseline_common as C
    from src.rift.attribution_v4.abstain import Abstainer
    ch = json.load(open(BASE / method / "chosen_config.json"))
    ab = Abstainer.from_json(json.load(open(BASE / method / "calibration.json"))["abstainer"])
    svcs = ad.services(case)
    r = C.run_one(method, case, svcs, ch["params"], suite=None, split="fresh")
    r["config_id"] = ch["config_hash"]
    raw_ni = r["n_indicators"]
    if method in NI_FROM_RANKED:
        r["n_indicators"] = len(r["ranked"])
    has = bool(r["ranked"]) and not r.get("error")
    cf = C.conf_features(r)
    for label, ans in ((method, has), (method + "_cal", bool(has and ab.decide(cf)))):
        pred = r["ranked"][0] if ans else None
        o = {"case_id": cid, "system": r["system"], "fault_type": r["fault_type"], "true_root": r["true_root"], "method": label,
             "config_id": r["config_id"], "ranked": r["ranked"], "scores": r["scores"], "runtime_s": r["runtime_s"], "error": r.get("error"),
             "answered": ans, "predicted_root": pred, "n_do": 0, "correct": bool(ans and pred == r["true_root"]),
             "unsafe": bool(ans and pred != r["true_root"]), "top1_ok": bool(has and r["ranked"][0] == r["true_root"]),
             "ac3": r["true_root"] in r["ranked"][:3], "n_indicators": raw_ni,
             "abstain_score": float(ab.score(cf)) if (label.endswith("_cal") and cf is not None) else None}
        _write(out, label, cid, o)
    return cid, r.get("error")


def _common(method, case, ranking, answered, score, rt):
    ans = bool(answered) and bool(ranking)
    pred = ranking[0] if ans else None
    return {"case_id": case.case_id, "system": case.system, "fault_type": case.fault_type, "true_root": case.true_root, "ranking": ranking[:5],
            "answered": ans, "score": score, "runtime_s": round(rt, 4), "method": method, "predicted_root": pred,
            "correct": bool(ans and pred == case.true_root), "unsafe": bool(ans and pred != case.true_root), "n_do": 0,
            "top1_ok": bool(ranking and ranking[0] == case.true_root), "ac3": case.true_root in ranking[:3], "error": None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--method", required=True, choices=BASELINES + SPECIAL)
    ap.add_argument("--views")
    ap.add_argument("--ids-file")
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--fresh", action="store_true", help="fresh data: guard_fresh(), fresh_ids(), FRESH_VIEW from scripts/v4fresh_common.py")
    a = ap.parse_args()
    if a.fresh:
        import v4fresh_common as F
        F.guard_fresh()
        views = F.FRESH_VIEW
        ids = [str(x[-1] if isinstance(x, (tuple, list)) else x).split("/", 1)[-1].lower() for x in F.fresh_ids()]
    else:
        if not (a.views and a.ids_file):
            sys.exit("--views and --ids-file are required without --fresh")
        views, ids = a.views, read_ids(a.ids_file)
    t0 = time.time()
    n_err = 0
    with Pool(a.jobs) as pool:
        for k, (cid, err) in enumerate(pool.imap_unordered(worker, [(a.method, views, c, a.out) for c in ids]), 1):
            n_err += bool(err)
            if k % 25 == 0:
                print(f"{a.method} {k}/{len(ids)} {time.time()-t0:.0f}s errors={n_err}", flush=True)
    print(f"DONE {a.method} n={len(ids)} errors/abstained-by-failure={n_err} {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
