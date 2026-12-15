#!/usr/bin/env python3
"""v4.1 equal-budget baseline tuning on the pooled dev data (RE1 dev+calib = 375, RE2 = 270; RE3 is never touched).

    py311 scripts/v4_1_baseline_tune.py run    --method {baro,e_diagnosis,microrca} --jobs N [--limit K]   # fills /root/testproj/cache/baseline_dev
    py311 scripts/v4_1_baseline_tune.py select --method {baro,e_diagnosis,microrca,rcd,circa}             # LOCO-CV, log, write chosen_config/calibration

Selection (same criterion as v4.1): mean utility (lambda=2, kappa*n_do=0) of the calibrated-abstention arm (<method>_cal: raw ranking + abstainer fitted by
attribution_v4.abstain.calibrate) under leave-one-cluster-out CV, clusters = system x fault_type; the calibrator is fitted on the training clusters,
applied to the held-out cluster; pooled mean over all 645 cases.  Ties: higher raw AC@1, then the stock default.
rcd / circa: ONE default config each, not tuned; their per-case rankings are reused from the v4 artifacts (RE1 dev+calib and the RE2 run: same code,
same default config), so `select` only fits the abstainer; cases missing from the v4 output (CIRCA RE2: 48) count as no ranking = abstention.
"""
from __future__ import annotations

import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
import datetime as dt
import importlib.util
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v4_1_baseline_common as C  # noqa: E402

REPO = C.REPO


def pooled_ids():
    roles = json.load(open(REPO / "artifacts" / "v4" / "splits" / "split_manifest.json"))["roles"]
    out = []
    for role in ("dev", "calib", "test"):            # dev + calib = RE1, test = RE2 (counts as dev data here)
        for x in roles[role]:
            suite, cid = x.split("/", 1)
            assert suite in ("RE1", "RE2")
            out.append((suite, cid))
    assert len(out) == 645 and len(set(out)) == 645
    import random
    random.Random(7).shuffle(out)                    # fixed shuffle: any completed prefix is a random subset of the pooled dev data
    return out


def cpath(method, h, suite, cid):
    return C.CACHE / method / h / f"{suite}__{cid}.json"


def worker(a):
    method, suite, cid, cfgs = a
    todo = [(p, C.chash(method, p)) for p in cfgs if not cpath(method, C.chash(method, p), suite, cid).exists()]
    if not todo:
        return cid, 0
    adapter = C.B._load_mod("rcaeval_adapter", "src/rift/external/rcaeval_adapter.py")
    try:
        case = adapter.load_case(C.VIEWS[suite], cid)
        svcs = adapter.services(case)
    except Exception as exc:  # noqa: BLE001
        case = None
        err = f"LOAD:{type(exc).__name__}:{str(exc)[:200]}"
    for p, h in todo:
        if case is None:
            rec = {"case_id": cid, "suite": suite, "system": None, "fault_type": None, "true_root": None, "method": method, "config_id": h,
                   "ranked": [], "scores": [], "n_indicators": 0, "runtime_s": 0.0, "error": err}
        else:
            rec = C.run_one(method, case, svcs, p, suite=suite, split="dev")
        f = cpath(method, h, suite, cid)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(rec, sort_keys=True))
        os.replace(tmp, f)
    return cid, len(todo)


def cmd_run(a):
    cfgs = C.grid(a.method)
    for p in cfgs:
        d = C.CACHE / a.method / C.chash(a.method, p)
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.json").write_text(json.dumps({"method": a.method, "params": p}, sort_keys=True))
    ids = pooled_ids()
    if a.limit:
        ids = ids[:: max(1, len(ids) // a.limit)][: a.limit]
    t0 = time.time()
    print(f"{a.method}: {len(cfgs)} configs x {len(ids)} cases, jobs={a.jobs}", flush=True)
    with Pool(a.jobs) as pool:
        for k, _ in enumerate(pool.imap_unordered(worker, [(a.method, s, c, cfgs) for s, c in ids], chunksize=1), 1):
            if k % 20 == 0:
                print(f"{a.method} {k}/{len(ids)} {time.time()-t0:.0f}s", flush=True)
    print(f"DONE {a.method} {time.time()-t0:.0f}s", flush=True)


# ------------------------------------------------------------------------------------------------ select
def load_cfg(method, p, ids):
    h = C.chash(method, p)
    recs = []
    for s, c in ids:
        f = cpath(method, h, s, c)
        if not f.exists():
            return None
        recs.append(json.load(open(f)))
    return recs


def load_reused(method, ids):
    """rcd/circa: per-case rankings of the v4 default-config runs (RE1 baselines/<m>/{dev,calib}, RE2 test/<m>)."""
    base = REPO / "artifacts" / "v4"
    recs, missing = [], 0
    roles = json.load(open(base / "splits" / "split_manifest.json"))["roles"]
    role_of = {}
    for role in ("dev", "calib", "test"):
        for x in roles[role]:
            role_of[x] = role
    for s, c in ids:
        role = role_of[f"{s}/{c}"]
        f = (base / "test" / method / f"{c}.json") if role == "test" else (base / "baselines" / method / role / f"{c}.json")
        if not f.exists():
            missing += 1
            recs.append({"case_id": c, "suite": s, "system": c.split("_")[0], "fault_type": c.split("_")[-2], "true_root": None, "ranked": [],
                         "scores": [], "n_indicators": 0, "error": "not completed (v4 run: per-case compute limit)"})
            continue
        r = json.load(open(f))
        recs.append({k: r[k] for k in ("case_id", "system", "fault_type", "true_root", "ranked", "scores", "error", "runtime_s")} |
                    {"suite": s, "n_indicators": len(r["ranked"]), "method": method})
    return recs, missing


def cv_eval(recs):
    """Leave-one-cluster-out: abstainer fitted on the other clusters; returns per-config CV metrics + raw metrics."""
    clusters = sorted({C.cluster_of(r) for r in recs})
    rows = []
    for cl in clusters:
        tr = [r for r in recs if C.cluster_of(r) != cl]
        te = [r for r in recs if C.cluster_of(r) == cl]
        ab, _ = C.fit_abstainer(tr)
        for r in te:
            ans, _ = C.decide(ab, r)
            rows.append((ans, ans and C.correct_flag(r)))
    cv = C.metrics(rows)
    raw = C.metrics([(bool(r["ranked"]) and not r.get("error"), C.correct_flag(r)) for r in recs])
    cv["n_clusters"] = len(clusters)
    return cv, raw


def log(entry):
    entry = dict(entry, ts=dt.datetime.now().astimezone().isoformat(timespec="seconds"))
    C.LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(C.LOG, "a") as fh:                       # append-only
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


def cmd_select(a):
    m = a.method
    ids = pooled_ids()
    results = []
    extra = {}
    if m in C.TUNED:
        done = [{(s, c) for s, c in ids if cpath(m, C.chash(m, p), s, c).exists()} for p in C.grid(m)]
        common = set.intersection(*done)                  # cases finished under EVERY config (time-boxed run: a random prefix of the pooled dev data)
        ids_c = [x for x in ids if x in common]
        print(m, "cases complete for all configs:", len(ids_c), "of", len(ids))
        extra = {"n_cases_of_645": len(ids_c)}
        for p in C.grid(m):
            results.append((p, load_cfg(m, p, ids_c)))
    else:
        recs, missing = load_reused(m, ids)
        extra = {"reused_v4_outputs": True, "n_not_completed": missing}
        results.append((C.DEFAULT_CFG[m], recs))
    best = None
    ent_all = []
    for p, recs in results:
        cv, raw = cv_eval(recs)
        err = sum(bool(r.get("error")) for r in recs)
        ent = {"method": m, "config": p, "canonical": C.canon(p), "hash": C.chash(m, p), "n_cases": len(recs), "cv_utility": cv["utility"],
               "cv_coverage": cv["coverage"], "cv_precision": cv["precision"], "cv_ac1_all": cv["ac1_all"], "n_clusters": cv["n_clusters"],
               "raw_utility": raw["utility"], "raw_ac1": raw["ac1_all"], "n_errors": err, "grid_size": len(C.FULL_GRID.get(m, [0])) if m in C.TUNED else 1,
               "criterion": "LOCO-CV mean utility lambda=2 kappa=0.05 (cal arm)", **extra}
        ent_all.append(ent)
        log(ent)
        key = (ent["cv_utility"], ent["raw_ac1"], p == C.DEFAULT_CFG[m])
        if best is None or key > best[0]:
            best = (key, p, recs, ent)
    _, p, recs, ent = best
    ab, calib_u = C.fit_abstainer(recs)                # fitted on ALL dev data
    insample = C.metrics([(C.decide(ab, r)[0], C.decide(ab, r)[0] and C.correct_flag(r)) for r in recs])
    out = C.BASE / m
    out.mkdir(parents=True, exist_ok=True)
    (out / "chosen_config.json").write_text(json.dumps(
        {"method": m, "label": "MicroRCA (re-implementation)" if m == "microrca" else m, "config_hash": ent["hash"], "params": p,
         "rule": "max LOCO-CV (clusters = system x fault_type) mean utility lambda=2 kappa=0.05 of the calibrated arm over pooled dev data (RE1+RE2, 645 cases); tie: raw AC@1, then default"
                 if m in C.TUNED else "single default config, not tuned (compute limit; unequal budget)",
         "grid_size": ent["grid_size"], "n_configs_tried": len(results), "cv": {k: ent[k] for k in ("cv_utility", "cv_coverage", "cv_precision", "cv_ac1_all", "n_clusters")},
         "raw_arm_dev": {"utility": ent["raw_utility"], "ac1": ent["raw_ac1"], "n_errors": ent["n_errors"], "n_cases": ent["n_cases"]},
         "feature_note": ("n_indicators feature = len(ranked) (v4 stage-1 n_indicators not retained)" if m in C.DEFAULTS else "v4 features"), **extra},
        indent=1, sort_keys=True))
    (out / "calibration.json").write_text(json.dumps(
        {"method": m, "abstainer": ab.to_json(), "fit_on": "all pooled dev data (RE1 dev+calib+RE2), n=%d" % len(recs),
         "features": ["s1", "margin", "log1p(#services ranked)", "log1p(#indicators)", "sys_ob", "sys_ss"],
         "calibrate": "src/rift/attribution_v4/abstain.py::calibrate (C=1, lambda=2)", "insample_dev": insample, "calib_utility": calib_u},
        indent=1, sort_keys=True))
    print(m, "CHOSEN", C.canon(p), json.dumps({k: ent[k] for k in ("cv_utility", "cv_coverage", "cv_precision", "raw_utility", "raw_ac1", "n_errors")}))
    print("tried", len(results), "distinct hashes", len({e["hash"] for e in ent_all}), "insample", json.dumps(insample))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "select"])
    ap.add_argument("--method", required=True, choices=C.METHODS)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    cmd_run(a) if a.cmd == "run" else cmd_select(a)
