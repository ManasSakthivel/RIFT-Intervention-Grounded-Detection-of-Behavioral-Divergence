#!/usr/bin/env python3
"""RIFT v4 Phase-3 baselines, group A: BARO, CIRCA, E-Diagnosis, RCD (RCAEval implementations) and MicroRCA (re-implementation).

Runs under the separate Python 3.11 venv  /root/testproj/py311  (RCAEval 1.12.3 @ 3c3e25f, editable from /root/testproj/p3a/src):

    /root/testproj/py311/bin/python scripts/v4_baseline_run.py <method> <split> [--config ID|all] [--jobs N]   # rank cases
    /root/testproj/py311/bin/python scripts/v4_baseline_run.py <method> <split> --finalize                    # select/abstain/log/materialise

methods: baro circa e_diagnosis rcd microrca     splits: dev calib test
Identical inputs for every baseline: case ids come from artifacts/v4/splits/split_manifest.json (roles dev / calib; the test role is
refused unless env RIFT_V4_TEST_UNLOCK=1 and artifacts/v4/freeze_hashes.json exists, and then needs the chosen config frozen).
Stage 1 (--config): per-case rankings -> artifacts/v4/baselines/<method>/_cfg/<config_id>/<split>/<case>.json
Stage 2 (--finalize): for every config having dev+calib results, fit the abstainer on CALIB only with attribution_v4.abstain.calibrate
(lambda=2, kappa=0.05*n_do=0), score dev utility, append to artifacts/v4/baseline_config_log.jsonl (append-only), choose the config with
the best dev calibrated utility (<=10 configs per method), write chosen_config.json and the common-schema per-case outputs:
    artifacts/v4/baselines/<method>/<split>/            raw ranking, every ranked case answered (no abstention)
    artifacts/v4/baselines/<method>_cal/<split>/        calibrated-abstention variant (answered / predicted_root / correct / unsafe)
Baseline abstention features (label-free): [s1, margin, log1p(#services ranked), log1p(#indicators), sys_ob, sys_ss]
where s are the method's own service scores (best indicator per service; rank-only methods use -rank position).
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import datetime as dt
import importlib.util
import io
import contextlib
import json
import signal
import subprocess
import sys
import time
import warnings
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
ART = REPO / "artifacts" / "v4"
BASE = ART / "baselines"
LOG = ART / "baseline_config_log.jsonl"
VIEWS = {"RE1": "/root/testproj/data/views/RE1", "RE2": "/root/testproj/data/views/RE2"}
RCD_LIB = "/root/testproj/p3a/rcd_lib"          # stock causal-learn overlaid with RCAEval's patched lib/causallearn (local_skeleton_discovery)
LAM, KAP = 2.0, 0.05
CASE_TIMEOUT_S = 1500
MAX_CONFIGS = 10
METHODS = ("baro", "circa", "e_diagnosis", "rcd", "microrca")

# ---------------------------------------------------------------------------------------------- hyper-parameter grids (<=10 each)
CONFIGS = {
    "baro": {
        "default": dict(rows=600, scaler="robust"),
        "rows300": dict(rows=300, scaler="robust"),
        "rows150": dict(rows=150, scaler="robust"),
        "std600": dict(rows=600, scaler="standard"),
        "std300": dict(rows=300, scaler="standard"),
    },
    "e_diagnosis": {
        "default": dict(rows=600, alpha=0.01),
        "a0.001": dict(rows=600, alpha=0.001),
        "a0.05": dict(rows=600, alpha=0.05),
        "a0.1": dict(rows=600, alpha=0.1),
        "a0.3": dict(rows=600, alpha=0.3),
        "rows300": dict(rows=300, alpha=0.01),
    },
    "circa": {
        "default": dict(rows=600, decorr=0.0),
        "decorr0.999": dict(rows=600, decorr=0.999),
        "decorr0.99_rows300": dict(rows=300, decorr=0.99),
    },
    "rcd": {                                  # TT cases cost ~8 CPU-min each -> grid cut to 3 configs
        "default": dict(rows=600, gamma=5, bins=5),
        "b3": dict(rows=600, gamma=5, bins=3),
        "rows300": dict(rows=300, gamma=5, bins=5),
    },
    "microrca": {
        "default": dict(rows=600, thr=3.0, damp=0.85),
        "thr5": dict(rows=600, thr=5.0, damp=0.85),
        "thr10": dict(rows=600, thr=10.0, damp=0.85),
        "damp0.5": dict(rows=600, thr=3.0, damp=0.5),
        "rows300": dict(rows=300, thr=3.0, damp=0.85),
    },
}
assert all(len(v) <= MAX_CONFIGS for v in CONFIGS.values())


def _load_mod(name, rel):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------------------------------------- splits
def split_cases(split):
    sys.path.insert(0, str(REPO / "scripts"))
    from v4_common import guarded_ids
    return guarded_ids(split)                        # test: RIFT_V4_TEST_UNLOCK=1 + freeze_hashes.json + all frozen hashes must match


# ---------------------------------------------------------------------------------------------- data prep (RCAEval main.py process() for RE1)
def prepare(case, rows):
    d = case.raw.copy()
    t = d["time"].to_numpy(float)
    d = d[(t >= case.inject_time - 600) & (t <= case.inject_time + 600)]
    if "time.1" in d:
        d = d.drop(columns=["time.1"])
    d = d.loc[:, ~d.columns.str.endswith("_latency-50")]
    d = d.replace([np.inf, -np.inf], np.nan).ffill().fillna(0)
    normal = d[d["time"] < case.inject_time].tail(rows)
    anomal = d[d["time"] >= case.inject_time].head(rows)
    if len(normal) < 10 or len(anomal) < 10:
        raise ValueError("window has no rows on one side of inject_time")
    d = pd.concat([normal, anomal], ignore_index=True)
    d = d.rename(columns={c: c.replace("_latency-90", "_latency") for c in d.columns if c.endswith("_latency-90")})
    return d


def to_services(ranks, scores, services):
    """indicator ranking -> service ranking (first occurrence; longest known-service-prefix match; unknown -> stripped prefix)."""
    svc_sorted = sorted(services, key=len, reverse=True)
    out, sc = [], {}
    for i, ind in enumerate(ranks):
        s = next((x for x in svc_sorted if ind == x or ind.startswith(x + "_")), None)
        if s is None:
            s = ind.rsplit("_", 1)[0] if "_" in ind else ind
        if s not in sc:
            out.append(s)
            sc[s] = float(scores[ind]) if scores is not None and ind in scores else -float(i)
    return out, [sc[s] for s in out]


# ---------------------------------------------------------------------------------------------- methods
def _quiet():
    return contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())


def run_baro(case, p):
    from sklearn.preprocessing import RobustScaler, StandardScaler
    from RCAEval.io.time_series import preprocess
    ds = f"re1-{case.system}"
    data = prepare(case, p["rows"])
    nor, ano = data[data["time"] < case.inject_time], data[data["time"] >= case.inject_time]
    nor, ano = preprocess(data=nor, dataset=ds), preprocess(data=ano, dataset=ds)
    cols = [c for c in nor.columns if c in ano.columns]
    Sc = RobustScaler if p["scaler"] == "robust" else StandardScaler          # default = RCAEval's baro()
    sc = {}
    for c in cols:
        z = Sc().fit(nor[c].to_numpy().reshape(-1, 1)).transform(ano[c].to_numpy().reshape(-1, 1))[:, 0]
        sc[c] = float(np.max(z))
    ranks = sorted(sc, key=lambda c: -sc[c])
    return ranks, sc


def run_e_diagnosis(case, p):
    from RCAEval.e2e import e_diagnosis
    os.environ["E_ALPHA"] = str(p["alpha"])
    np.random.seed(7)
    data = prepare(case, p["rows"])
    out = e_diagnosis(data, case.inject_time, dataset=f"re1-{case.system}", anomalies=None, dk_select_useful=False)
    return list(out["ranks"]), None                     # (<=3) indicators, ordered by Epsilon-Diagnosis score; scores not exposed


def run_circa(case, p):
    from RCAEval.graph_construction.pc import pc_default
    from RCAEval.graph_heads.rht import rht
    from RCAEval.io.time_series import preprocess
    np.random.seed(7)
    data = prepare(case, p["rows"])
    tcol = data["time"]
    data = preprocess(data=data, dataset=f"re1-{case.system}")
    if p["decorr"] > 0:                                  # greedy removal of near-duplicate columns (PC's Fisher-z fails on a singular matrix)
        C = np.nan_to_num(np.abs(np.corrcoef(data.to_numpy(float), rowvar=False)))
        keep = []
        for i in range(C.shape[0]):
            if all(C[i, j] <= p["decorr"] for j in keep):
                keep.append(i)
        data = data.iloc[:, keep]
    data["time"] = tcol
    adj = pc_default(data.drop(columns=["time"]), dataset="ob")
    pairs = rht(adj, case.inject_time, data)             # RCAEval circa(): same call; only nodes with PC edges are ranked
    pairs = sorted(pairs, key=lambda x: x[1], reverse=True)
    return [a for a, _ in pairs], {a: float(b) for a, b in pairs}


def run_rcd(case, p):
    if RCD_LIB not in sys.path:
        sys.path.insert(0, RCD_LIB)
    from RCAEval.e2e.rcd import rcd
    data = prepare(case, p["rows"])
    out = rcd(data, case.inject_time, dataset=f"re1-{case.system}", gamma=p["gamma"], bins=p["bins"], seed=7, verbose=False)
    return list(out["ranks"]), None


def run_microrca(case, p):
    """MicroRCA (Wu et al., NOMS 2020) re-implementation on RE1 metrics (RCAEval ships no MicroRCA).
    Differences from the paper: no traces in RE1 -> service graph = the static call graph of the system (same external topology files as v4's
    prior, src/rift/attribution_v4/topology, undirected); service anomaly = max |z| of its latency metric(s) (all metrics if none) instead
    of BIRCH; edge weight = max |corr| between the anomalous service's latency and any metric of the neighbour; personalised PageRank from
    the anomaly scores; score = PPR x max |corr| of the service's metrics with the most anomalous service's latency."""
    import networkx as nx
    sys.path.insert(0, str(REPO))
    from src.rift.attribution_v4 import topology as TP
    data = prepare(case, p["rows"])
    nor, ano = data[data["time"] < case.inject_time].drop(columns=["time"]), data[data["time"] >= case.inject_time].drop(columns=["time"])
    topo = TP.load_topology(case.system)
    g = nx.Graph()
    g.add_edges_from(tuple(e) for e in topo["edges"])
    own = {c: TP.owner_of(case.system, c.rsplit("_", 1)[0]) for c in data.columns if c != "time" and "_" in c}
    by_svc = {}
    for c, o in own.items():
        if o is not None and o in g and nor[c].std() > 0:
            by_svc.setdefault(o, []).append(c)
    if not by_svc:
        return [], None
    z = ((ano - nor.mean()) / (nor.std() + 1e-9)).abs().clip(upper=50).max()
    lat = {s: [c for c in cs if c.endswith("latency")] or cs for s, cs in by_svc.items()}
    a = {s: float(max(z[c] for c in lat[s])) for s in by_svc}
    anom = [s for s in a if a[s] >= p["thr"]] or [max(a, key=a.get)]
    top = max(anom, key=lambda s: a[s])
    rng = pd.concat([nor, ano])
    corr_cache = {}

    def maxcorr(src, dst):
        k = (src, dst)
        if k not in corr_cache:
            ls = rng[lat[src]].mean(axis=1).to_numpy(float)
            best = 0.0
            for c in by_svc.get(dst, []):
                v = rng[c].to_numpy(float)
                if v.std() > 0 and ls.std() > 0:
                    best = max(best, abs(float(np.corrcoef(ls, v)[0, 1])))
            corr_cache[k] = best
        return corr_cache[k]
    dg = nx.DiGraph()
    dg.add_nodes_from(g.nodes)
    for u, v in g.edges:
        for s, d in ((u, v), (v, u)):                       # propagation scored from the anomalous end towards its neighbours
            w = max(maxcorr(s, d), 0.01) if (s in anom and s in by_svc and d in by_svc) else 0.01
            dg.add_edge(s, d, weight=w)                     # walk from a victim to its (potential) cause
    pers = {n: (a.get(n, 0.0) if n in anom else 0.0) for n in dg.nodes}
    if sum(pers.values()) <= 0:
        return [], None
    ppr = nx.pagerank(dg, alpha=p["damp"], personalization=pers, weight="weight", max_iter=500)
    sc = {s: float(ppr[s] * max(maxcorr(top, s), 0.01)) for s in by_svc}
    ranks = sorted(sc, key=lambda s: -sc[s])
    return [r + "_svc" for r in ranks], {r + "_svc": sc[r] for r in ranks}      # "_svc" suffix keeps the <service>_<metric> convention


RUNNERS = {"baro": run_baro, "e_diagnosis": run_e_diagnosis, "circa": run_circa, "rcd": run_rcd, "microrca": run_microrca}


class _TO(Exception):
    pass


def _alarm(*_):
    raise _TO()


def case_worker(args):
    method, cfg_id, split, suite, cid, out_dir = args
    f = Path(out_dir) / f"{cid}.json"
    if f.exists():
        return cid
    adapter = _load_mod("rcaeval_adapter", "src/rift/external/rcaeval_adapter.py")
    try:
        case = adapter.load_case(VIEWS[suite], cid)
        svcs = adapter.services(case)
    except Exception as exc:  # noqa: BLE001 - recorded with the case id; never retried automatically
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / f"{cid}.json").write_text(json.dumps({"case_id": cid, "system": None, "fault_type": None, "true_root": None,
            "method": method, "config_id": cfg_id, "split": split, "ranked": [], "scores": [], "n_indicators": 0, "runtime_s": 0.0,
            "error": f"LOAD:{type(exc).__name__}:{str(exc)[:200]}", "crash": True}, sort_keys=True))
        return cid
    rec = {"case_id": cid, "system": case.system, "fault_type": case.fault_type, "true_root": case.true_root,
           "method": method, "config_id": cfg_id, "split": split, "ranked": [], "scores": [], "n_indicators": 0, "error": None}
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(CASE_TIMEOUT_S)
    t0 = time.perf_counter()
    try:
        so, se = _quiet()
        with so, se:
            ranks, scores = RUNNERS[method](case, CONFIGS[method][cfg_id])
        rec["n_indicators"] = len(ranks)
        if method == "microrca":
            ranks = [r[:-4] for r in ranks]
            scores = {k[:-4]: v for k, v in scores.items()} if scores else None
            r, s = ranks, [scores[x] for x in ranks] if scores else []
        else:
            r, s = to_services(ranks, scores, svcs)
        rec["ranked"], rec["scores"] = r[:10], s[:10]
    except _TO:
        rec["error"] = f"timeout after {CASE_TIMEOUT_S}s"
    except BaseException as exc:  # noqa: BLE001 - failure = no ranking = abstention
        rec["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    finally:
        signal.alarm(0)
    rec["runtime_s"] = round(time.perf_counter() - t0, 3)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(rec, sort_keys=True))
    os.replace(tmp, f)
    return cid


# ---------------------------------------------------------------------------------------------- abstention
def conf_features(rec):
    """Label-free confidence features from the method's own output (None if nothing ranked)."""
    if rec.get("error") or not rec["ranked"]:
        return None
    s = rec["scores"]
    s1 = s[0]
    s2 = s[1] if len(s) > 1 else s1 - 1.0
    return [float(s1), float(s1 - s2), float(np.log1p(len(s))), float(np.log1p(rec.get("n_indicators", len(s)))),
            float(rec["system"] == "ob"), float(rec["system"] == "ss")]


def load_recs(method, cfg_id, split, ids, allow_missing=False):
    d = stage1_dir(method, cfg_id, split)
    recs = {}
    for _, cid in ids:
        f = d / f"{cid}.json"
        if not f.exists():
            if allow_missing:          # flat/test mode: a missing stage-1 file is a crash, logged by the orchestrator (v4_test_all.py)
                continue
            return None
        recs[cid] = json.load(open(f))
    return recs


def u_metrics(rows):
    n = len(rows)
    ans = [r for r in rows if r["answered"]]
    c = sum(r["correct"] for r in ans)
    return {"coverage": len(ans) / n, "precision_on_answered": (c / len(ans)) if ans else None, "ac1_all": c / n,
            "mean_U": (c - LAM * (len(ans) - c)) / n}


def fit_abstainer(method, cfg_id, ids_calib):
    """Same procedure as v4: attribution_v4.abstain.calibrate on CALIB only (top-1 correct target; max-utility threshold)."""
    from src.rift.attribution_v4.abstain import calibrate
    cal = load_recs(method, cfg_id, "calib", ids_calib)
    if cal is None:
        return None
    cal_ids = [c for _, c in ids_calib]
    confs = [conf_features(cal[c]) for c in cal_ids]
    corr = [bool(cal[c]["ranked"]) and not cal[c].get("error") and cal[c]["ranked"][0] == cal[c]["true_root"] for c in cal_ids]
    if all(c is None for c in confs):                      # nothing ranked on calib -> degenerate always-abstain
        from src.rift.attribution_v4.abstain import Abstainer
        ab = Abstainer([0.0] * 6, [1.0] * 6, [0.0] * 6, -10.0, 1.01, 1.0, "ALWAYS_ABSTAIN")
        return ab, [], 0.0, cal
    ab, curve, best_u = calibrate(confs, corr)
    return ab, curve, best_u, cal


def rows_for(recs, ab=None):
    out = []
    for cid, r in recs.items():
        has = bool(r["ranked"]) and not r.get("error")
        top1 = r["ranked"][0] if has else None
        cf = conf_features(r)
        ans = has if ab is None else bool(ab.decide(cf))
        pred = top1 if ans else None
        o = {"case_id": cid, "system": r["system"], "fault_type": r["fault_type"], "true_root": r["true_root"], "method": r["method"],
             "config_id": r["config_id"], "ranked": r["ranked"], "scores": r["scores"], "runtime_s": r["runtime_s"], "error": r.get("error"),
             "answered": ans, "predicted_root": pred, "n_do": 0}
        o["correct"] = bool(ans and pred == r["true_root"])
        o["unsafe"] = bool(ans and not o["correct"])
        o["top1_ok"] = bool(has and top1 == r["true_root"])
        o["ac3"] = bool(r["true_root"] in r["ranked"][:3])
        o["abstain_score"] = float(ab.score(cf)) if (ab is not None and cf is not None) else None
        out.append(o)
    return out


def git_head():
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()


def log_config(entry):
    entry = dict(entry, ts=dt.datetime.now().astimezone().isoformat(timespec="seconds"), commit=git_head())
    with open(LOG, "a") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


FLAT = False                                      # True for split=test or when --out-root is given (smoke runs on spent data)
TEST_OUT = ART / "test"                              # test: per-case json land in artifacts/v4/test/<label>/ (stage-1 rankings in test/_stage1)


def stage1_dir(method, cfg, split):
    return TEST_OUT / "_stage1" / method / cfg if FLAT else BASE / method / "_cfg" / cfg / split


def write_split(label, split, rows):
    d = TEST_OUT / label if FLAT else BASE / label / split
    d.mkdir(parents=True, exist_ok=True)
    for r in rows:
        (d / f"{r['case_id']}.json").write_text(json.dumps(r, indent=1, sort_keys=True))


def finalize(method, split):
    sys.path.insert(0, str(REPO))
    ids_calib = split_cases("calib")
    if FLAT:
        from src.rift.attribution_v4.abstain import Abstainer
        ch = json.load(open(BASE / method / "chosen_config.json"))
        chosen, ab = ch["config_id"], Abstainer.from_json(ch["abstainer"])      # frozen abstainer (fitted on calib), never refit
        recs = load_recs(method, chosen, split, split_cases(split), allow_missing=True)
        assert recs is not None, "test per-case results missing"
        write_split(method, split, rows_for(recs))
        write_split(method + "_cal", split, rows_for(recs, ab))
        print(method, "test written with frozen config", chosen)
        return
    assert split == "dev"
    ids_dev = split_cases("dev")
    results = []
    for cfg_id, params in CONFIGS[method].items():
        res = fit_abstainer(method, cfg_id, ids_calib)
        dev = load_recs(method, cfg_id, "dev", ids_dev)
        if res is None or dev is None:
            print("skip (incomplete)", cfg_id)
            continue
        ab, curve, best_u, cal = res
        raw, cal_rows = rows_for(dev), rows_for(dev, ab)
        n = len(raw)
        ent = {"method": method, "config_id": cfg_id, "params": params, "n_dev": n, "n_calib": len(ids_calib),
               "dev_ac1_rank": sum(r["top1_ok"] for r in raw) / n, "dev_ac3_rank": sum(r["ac3"] for r in raw) / n,
               "dev_no_abstain_U": u_metrics(raw)["mean_U"], "dev_errors": sum(bool(r["error"]) for r in raw),
               "calib_utility": best_u, "threshold": ab.threshold, "degenerate": ab.degenerate, "dev_cal": u_metrics(cal_rows)}
        results.append((cfg_id, ent, ab, raw, cal_rows))
    if not results:
        sys.exit("no complete configs")
    for _, ent, *_ in results:
        log_config(ent)
    cfg_id, ent, ab, raw, cal_rows = max(results, key=lambda x: (x[1]["dev_cal"]["mean_U"], x[1]["dev_ac1_rank"], x[0] == "default"))
    (BASE / method).mkdir(parents=True, exist_ok=True)
    (BASE / method / "chosen_config.json").write_text(json.dumps(
        {"method": method, "config_id": cfg_id, "params": CONFIGS[method][cfg_id],
         "rule": "max dev utility of the calibrated-abstention variant (tie: dev AC@1, then default)",
         "n_configs_tried": len(results), "abstainer": ab.to_json()}, indent=1, sort_keys=True))
    write_split(method, "dev", raw)
    write_split(method + "_cal", "dev", cal_rows)
    calrecs = load_recs(method, cfg_id, "calib", ids_calib)          # calib rankings in the common schema (needed to refit for test)
    write_split(method, "calib", rows_for(calrecs))
    write_split(method + "_cal", "calib", rows_for(calrecs, ab))
    print(method, "chosen", cfg_id, json.dumps({k: ent[k] for k in ("dev_ac1_rank", "dev_ac3_rank", "dev_no_abstain_U", "dev_cal")}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("method", choices=METHODS)
    ap.add_argument("split", choices=["dev", "calib", "test"])
    ap.add_argument("--config", default="chosen", help="config id, 'all', or 'chosen'")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--finalize", action="store_true")
    ap.add_argument("--out-root", help="flat output root (default for split=test: artifacts/v4/test); lets a smoke run on spent data avoid dev/calib artifacts")
    ap.add_argument("--cases-file", help="json list of case ids (subset; orchestrator retry only)")
    a = ap.parse_args()
    global FLAT, TEST_OUT
    if a.out_root:
        FLAT, TEST_OUT = True, Path(a.out_root)
    if a.split == "test":
        FLAT = True
        split_cases("test")                                  # guard first
    if a.finalize:
        return finalize(a.method, a.split)
    if a.config == "all":
        cfgs = list(CONFIGS[a.method])
    elif a.config == "chosen":
        cfgs = [json.load(open(BASE / a.method / "chosen_config.json"))["config_id"]]
    else:
        cfgs = [a.config]
    cases = split_cases(a.split)
    if a.cases_file:
        keep = set(json.load(open(a.cases_file)))
        cases = [(s_, c) for s_, c in cases if c in keep]
    for cfg in cfgs:
        out_dir = stage1_dir(a.method, cfg, a.split)
        t0 = time.time()
        jobs = [(a.method, cfg, a.split, s, c, str(out_dir)) for s, c in cases]
        with Pool(a.jobs) as pool:
            for k, _ in enumerate(pool.imap_unordered(case_worker, jobs), 1):
                if k % 25 == 0:
                    print(f"{a.method}/{cfg}/{a.split} {k}/{len(jobs)} {time.time()-t0:.0f}s", flush=True)
        print(f"DONE {a.method}/{cfg}/{a.split} {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
