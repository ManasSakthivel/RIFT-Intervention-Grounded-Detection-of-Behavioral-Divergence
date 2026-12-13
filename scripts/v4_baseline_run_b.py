#!/usr/bin/env python3
"""RIFT v4 Phase-3 baselines, group B: B0-EARLIEST (+ topology-restricted + calibrated-abstain variants), ALWAYS-ABSTAIN,
ORACLE-ROOT (upper bound, NOT a method), frozen V3-OBS (reused cache of scripts/v4_run_dev.py, computed for calib if missing).
Output: artifacts/v4/baselines/<method>/<split>/{<case_id>.json,summary.json}; common per-case schema
  case_id, system, fault_type, true_root, ranking, answered, score, runtime_s  (+ method, predicted_root, correct, unsafe, n_do).
Splits: dev, calib. test (RE2) is REFUSED unless RIFT_V4_TEST_UNLOCK=1 and artifacts/v4/freeze_hashes.json exists; even then this
script only reads RE1 views, so test requires an RE2 view path wiring done by the lead (see TEST_VIEWS).
Tuning budget: B0 uses the fixed repo constants (|z|>=3, window = incident window): 0 tuned configs. Abstain variant: C in {0.1,1,10}
fit on calib only (3 configs, <=10). Usage: python scripts/v4_baseline_run_b.py --splits dev calib --jobs 8
"""
from __future__ import annotations
import argparse, importlib.util, json, os, sys, time, warnings
from multiprocessing import Pool
from pathlib import Path
warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
ART = REPO / "artifacts" / "v4"
OUT = ART / "baselines"
THETA = 3.0
TEST_VIEWS = "/root/testproj/data/views/RE2"


def guard(splits):
    for s in splits:
        if s == "test":
            if os.environ.get("RIFT_V4_TEST_UNLOCK") != "1" or not (ART / "freeze_hashes.json").exists():
                sys.exit("REFUSED: test split needs RIFT_V4_TEST_UNLOCK=1 and artifacts/v4/freeze_hashes.json")
        elif s not in ("dev", "calib"):
            sys.exit(f"unknown split {s}")


def _dev():
    if "v4_run_dev" in sys.modules:
        return sys.modules["v4_run_dev"]
    spec = importlib.util.spec_from_file_location("v4_run_dev", REPO / "scripts" / "v4_run_dev.py")
    m = importlib.util.module_from_spec(spec); sys.modules["v4_run_dev"] = m; spec.loader.exec_module(m); return m


def onsets(obs, window=None):
    """service -> first time in the incident window with |z|>=3 (None if never). Same rule as run_adversarial_benchmark.EarliestAnomalyBaseline."""
    t0, t1 = obs["incident_window"]
    out = {}
    for s in sorted(obs["metrics"]):
        df = obs["metrics"][s]
        sub = df[(df["time"] >= t0) & (df["time"] <= t1)]
        if sub.empty:
            continue
        b = obs["baseline_stats"].get(s, {})
        z = (sub["value"] - b.get("mean", 0.0)).abs() / (b.get("std", 10.0) + 1e-9)
        a = sub[z >= THETA]
        out[s] = float(a["time"].iloc[0]) if not a.empty else None
    return out, t0, t1


def b0_rank(obs):
    on, t0, t1 = onsets(obs)
    r = sorted(((t, s) for s, t in on.items() if t is not None))
    return [s for _, s in r], [t for t, _ in r], t0


def b0_topo_rank(obs, system):
    """Candidates restricted to documented call-graph services (external knowledge, same file as v4 topology prior): metric nodes are mapped
    to their owning service, unmappable nodes (node exporters, main, IPs) are dropped; owner onset = min over its nodes."""
    from src.rift.attribution_v4.topology import owner_of
    on, t0, t1 = onsets(obs)
    best = {}
    for n, t in on.items():
        if t is None: continue
        o = owner_of(system, n)
        if o is None: continue
        if o not in best or t < best[o]: best[o] = t
    r = sorted((t, s) for s, t in best.items())
    return [s for _, s in r], [t for t, _ in r], t0


def rec(method, cid, sy, ft, tr, ranking, answered, score, rt, pred=None):
    ans = bool(answered) and bool(ranking)
    pred = (ranking[0] if ranking else None) if ans else None
    return {"case_id": cid, "system": sy, "fault_type": ft, "true_root": tr, "ranking": ranking[:5], "answered": ans, "score": score,
            "runtime_s": round(rt, 4), "method": method, "predicted_root": pred, "correct": bool(ans and pred == tr),
            "unsafe": bool(ans and pred != tr), "n_do": 0, "top1_ok": bool(ranking and ranking[0] == tr), "ac3": tr in ranking[:3]}


def conf_vec(times, t0, system):
    """label-free confidence features for the B0 abstainer: onset gap to 2nd, #anomalous, relative first onset."""
    if not times: return None
    gap = (times[1] - times[0]) if len(times) > 1 else 300.0
    return [gap, float(len(times)), times[0] - t0]


def case_worker(a):
    cid, views = a
    D = _dev()
    obs, tr, sy, ft = D.load_obs(cid)
    out = {}
    t = time.perf_counter(); rk, ts, t0 = b0_rank(obs); dt = time.perf_counter() - t
    out["B0-EARLIEST"] = (rec("B0-EARLIEST", cid, sy, ft, tr, rk, True, (1.0 / (1.0 + ts[0] - t0)) if ts else None, dt), conf_vec(ts, t0, sy))
    t = time.perf_counter(); rk, ts, t0 = b0_topo_rank(obs, sy); dt = time.perf_counter() - t
    out["B0-EARLIEST-TOPO"] = (rec("B0-EARLIEST-TOPO", cid, sy, ft, tr, rk, True, (1.0 / (1.0 + ts[0] - t0)) if ts else None, dt), conf_vec(ts, t0, sy))
    out["ALWAYS-ABSTAIN"] = (rec("ALWAYS-ABSTAIN", cid, sy, ft, tr, [], False, None, 0.0), None)
    out["ORACLE-ROOT"] = (rec("ORACLE-ROOT", cid, sy, ft, tr, [tr], True, 1.0, 0.0), None)
    return cid, out


def v3_rec(cid, meta, v3):
    obs_tr, sy, ft = meta
    r = v3["V3-OBS"]
    ans = bool(r["answered"]); p = r["predicted_root"]
    return rec("V3-OBS", cid, sy, ft, obs_tr, [p] if ans and p else [], ans, 1.0 if ans else None, r["runtime_s"])


def write(method, split, rows, extra=None):
    d = OUT / method / split; d.mkdir(parents=True, exist_ok=True)
    for r in rows: (d / (r["case_id"] + ".json")).write_text(json.dumps(r, indent=1, sort_keys=True))
    n = len(rows); na = sum(r["answered"] for r in rows); nc = sum(r["correct"] for r in rows)
    s = {"method": method, "split": split, "n": n, "coverage": na / n, "precision": nc / na if na else None, "ac1_all": nc / n,
         "ac1_rank": sum(r["top1_ok"] for r in rows) / n, "ac3_rank": sum(r["ac3"] for r in rows) / n,
         "unsafe_rate": sum(r["unsafe"] for r in rows) / n, "utility_lam2": (nc - 2.0 * (na - nc)) / n,
         "mean_runtime_s": sum(r["runtime_s"] for r in rows) / n}
    if extra: s.update(extra)
    (d / "summary.json").write_text(json.dumps(s, indent=1, sort_keys=True)); return s


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--splits", nargs="+", default=["dev", "calib"]); ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(); guard(a.splits)
    if "test" in a.splits: sys.exit("test wiring intentionally not implemented here: lead supplies RE2 loader after freeze")
    D = _dev(); ids = D.split_ids(); res = {}
    from src.rift.attribution_v4.abstain import calibrate
    with Pool(a.jobs) as pool:
        for sp in a.splits:
            pool.map(D.load_obs, ids[sp], chunksize=4)
        if "calib" in a.splits:
            miss = [c for c in ids["calib"] if not (D.V3_CACHE / f"{c}.json").exists()]
            pool.map(D.v3_worker, miss, chunksize=2)   # frozen V3 front end on calib (cache shared with v4_run_dev)
        for sp in a.splits:
            res[sp] = dict(pool.map(case_worker, [(c, None) for c in ids[sp]], chunksize=4))
    # abstain variant: calibrate on calib only (C grid of 3), then apply
    best = None
    cal_rows = [res["calib"][c]["B0-EARLIEST"] if "calib" in res else None for c in ids["calib"]] if "calib" in res else None
    if cal_rows is None:
        # calib not requested: need calib results to fit; compute quickly
        with Pool(a.jobs) as pool:
            cr = dict(pool.map(case_worker, [(c, None) for c in ids["calib"]], chunksize=4))
        cal_rows = [cr[c]["B0-EARLIEST"] for c in ids["calib"]]
    confs = [x[1] for x in cal_rows]; corr = [x[0]["correct"] for x in cal_rows]
    for C in (0.1, 1.0, 10.0):
        ab, curve, u = calibrate(confs, corr, C=C)
        if best is None or u > best[2] + 1e-12: best = (ab, C, u)
    ab, Cb, ub = best
    (OUT / "B0-EARLIEST-ABSTAIN").mkdir(parents=True, exist_ok=True)
    (OUT / "B0-EARLIEST-ABSTAIN" / "calibration.json").write_text(json.dumps({"abstainer": ab.to_json(), "C": Cb, "calib_utility": ub, "n_calib": len(ids["calib"]), "n_configs": 3, "features": ["onset_gap_s", "n_anomalous", "first_onset_rel_s"]}, indent=1))
    for sp in a.splits:
        for m in ["B0-EARLIEST", "B0-EARLIEST-TOPO", "ALWAYS-ABSTAIN", "ORACLE-ROOT"]:
            print(sp, write(m, sp, [res[sp][c][m][0] for c in ids[sp]], {"tuned_configs": 0}))
        rows = []
        for c in ids[sp]:
            r, cf = res[sp][c]["B0-EARLIEST"]; r = dict(r)
            if cf is not None:
                r["score"] = ab.score(cf); ans = ab.decide(cf)
                r.update(method="B0-EARLIEST-ABSTAIN", answered=bool(ans and r["ranking"]))
                r["predicted_root"] = r["ranking"][0] if r["answered"] else None
                r["correct"] = bool(r["answered"] and r["predicted_root"] == r["true_root"]); r["unsafe"] = bool(r["answered"] and not r["correct"])
            else:
                r.update(method="B0-EARLIEST-ABSTAIN", answered=False, predicted_root=None, correct=False, unsafe=False)
            rows.append(r)
        print(sp, write("B0-EARLIEST-ABSTAIN", sp, rows, {"tuned_configs": 3, "C": Cb}))
        # frozen V3-OBS from shared cache
        meta = {c: D.load_obs(c) for c in ids[sp]}
        vr = []
        for c in ids[sp]:
            f = D.V3_CACHE / f"{c}.json"
            v3 = json.load(open(f)); vr.append(v3_rec(c, (meta[c][1], meta[c][2], meta[c][3]), v3))
        print(sp, write("V3-OBS", sp, vr, {"tuned_configs": 0, "note": "frozen V3 front end, single answer = first intervention target; ranking has 1 entry"}))


if __name__ == "__main__":
    main()
