#!/usr/bin/env python3
"""RIFT v4 Phase-3 baselines, group B: B0-EARLIEST (+ topology-restricted + calibrated-abstain variants), ALWAYS-ABSTAIN,
ORACLE-ROOT (upper bound, NOT a method), frozen V3-OBS (reused cache of scripts/v4_run_dev.py, computed for calib if missing).
Output: artifacts/v4/baselines/<method>/<split>/{<case_id>.json,summary.json}; common per-case schema
  case_id, system, fault_type, true_root, ranking, answered, score, runtime_s  (+ method, predicted_root, correct, unsafe, n_do).
Splits: dev, calib. test (RE2) is REFUSED unless RIFT_V4_TEST_UNLOCK=1 and artifacts/v4/freeze_hashes.json exists; even then this
test (RE2) runs through run_test(): frozen abstainer from B0-EARLIEST-ABSTAIN/calibration.json, V3-OBS computed directly
on the RE2 view (no shared RE1 cache: case ids collide across suites), per-case files in artifacts/v4/test/<method>/.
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


sys.path.insert(0, str(REPO / "scripts"))
TEST_OUT = ART / "test"                      # --out-root overrides (smoke runs on spent data)
FLAT = False
CASE_TIMEOUT_S = 1800


def guard(splits):
    for s in splits:
        if s == "test":
            from v4_common import guard_test
            guard_test()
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
            "unsafe": bool(ans and pred != tr), "n_do": 0, "top1_ok": bool(ranking and ranking[0] == tr), "ac3": tr in ranking[:3],
            "error": None}


def conf_vec(times, t0, system):
    """label-free confidence features for the B0 abstainer: onset gap to 2nd, #anomalous, relative first onset."""
    if not times: return None
    gap = (times[1] - times[0]) if len(times) > 1 else 300.0
    return [gap, float(len(times)), times[0] - t0]


def abstain_rec(r, cf, ab):
    """B0-EARLIEST-ABSTAIN record from the B0-EARLIEST record r and its label-free confidence vector cf, using the FROZEN abstainer ab."""
    r = dict(r)
    if cf is not None:
        r["score"] = ab.score(cf); ans = ab.decide(cf)
        r.update(method="B0-EARLIEST-ABSTAIN", answered=bool(ans and r["ranking"]))
        r["predicted_root"] = r["ranking"][0] if r["answered"] else None
        r["correct"] = bool(r["answered"] and r["predicted_root"] == r["true_root"]); r["unsafe"] = bool(r["answered"] and not r["correct"])
    else:
        r.update(method="B0-EARLIEST-ABSTAIN", answered=False, predicted_root=None, correct=False, unsafe=False)
    return r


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
    d = TEST_OUT / method if FLAT else OUT / method / split
    d.mkdir(parents=True, exist_ok=True)
    for r in rows: (d / (r["case_id"] + ".json")).write_text(json.dumps(r, indent=1, sort_keys=True))
    n = len(rows); na = sum(r["answered"] for r in rows); nc = sum(r["correct"] for r in rows)
    s = {"method": method, "split": split, "n": n, "n_errors": sum(bool(r.get("error")) for r in rows), "coverage": na / n, "precision": nc / na if na else None, "ac1_all": nc / n,
         "ac1_rank": sum(r["top1_ok"] for r in rows) / n, "ac3_rank": sum(r["ac3"] for r in rows) / n,
         "unsafe_rate": sum(r["unsafe"] for r in rows) / n, "utility_lam2": (nc - 2.0 * (na - nc)) / n,
         "mean_runtime_s": sum(r["runtime_s"] for r in rows) / n}
    if extra: s.update(extra)
    (d / "summary.json").write_text(json.dumps(s, indent=1, sort_keys=True)); return s


def test_worker(a):
    """One RE2 test case through B0, B0-TOPO, ALWAYS-ABSTAIN, ORACLE-ROOT, B0-ABSTAIN (frozen abstainer) and the frozen V3 front end.
    Own loader (RE2 view, no cache shared with the RE1 dev cache: case ids collide across suites).  Files are written immediately."""
    import signal
    suite, cid = a
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[v] = "1"
    from src.rift.external import rcaeval_adapter as A, methods as M
    from src.rift.attribution_v4.abstain import Abstainer
    ab = Abstainer.from_json(json.load(open(OUT / "B0-EARLIEST-ABSTAIN" / "calibration.json"))["abstainer"])
    cid = cid.lower()
    try:
        case = A.load_case(f"/root/testproj/data/views/{suite}", cid)
        obs = A.to_rift_obs(case)
    except Exception as exc:  # noqa: BLE001 - crash is logged by the orchestrator (error LOAD:*), never retried here
        return cid, f"LOAD:{type(exc).__name__}:{str(exc)[:200]}"
    tr, sy, ft = case.true_root, case.system, case.fault_type
    meta = {"suite": suite, "n_services": len(obs["metrics"]), "n_cols": int(sum(1 for c in case.raw.columns if c != "time"))}
    out = {}
    for m, fn in (("B0-EARLIEST", lambda: b0_rank(obs)), ("B0-EARLIEST-TOPO", lambda: b0_topo_rank(obs, sy))):
        t = time.perf_counter(); rk, ts, t0 = fn(); dt = time.perf_counter() - t
        out[m] = (rec(m, cid, sy, ft, tr, rk, True, (1.0 / (1.0 + ts[0] - t0)) if ts else None, dt), conf_vec(ts, t0, sy))
    out["B0-EARLIEST-ABSTAIN"] = (abstain_rec(out["B0-EARLIEST"][0], out["B0-EARLIEST"][1], ab), None)
    out["ALWAYS-ABSTAIN"] = (rec("ALWAYS-ABSTAIN", cid, sy, ft, tr, [], False, None, 0.0), None)
    out["ORACLE-ROOT"] = (rec("ORACLE-ROOT", cid, sy, ft, tr, [tr], True, 1.0, 0.0), None)

    class _TO(Exception):
        pass

    def _alarm(*_):
        raise _TO()
    signal.signal(signal.SIGALRM, _alarm); signal.alarm(CASE_TIMEOUT_S)
    t = time.perf_counter(); err = None; r3 = {"reached": False, "first_target": None, "abstain_reason": None}
    try:
        r3 = M.run_v3_front(obs, cid)
    except _TO:
        err = "timeout"
    except Exception as exc:  # noqa: BLE001
        err = f"{type(exc).__name__}"
    finally:
        signal.alarm(0)
    ans = bool(r3["reached"]) and err is None
    p3 = r3["first_target"]
    v = rec("V3-OBS", cid, sy, ft, tr, [p3] if ans and p3 else [], ans, 1.0 if ans else None, time.perf_counter() - t)
    v["error"] = err; v["abstain_reason"] = err or r3["abstain_reason"]
    out["V3-OBS"] = (v, None)
    for m, (r, _) in out.items():
        r.update(meta)
        d = TEST_OUT / m; d.mkdir(parents=True, exist_ok=True)
        (d / f"{cid}.json").write_text(json.dumps(r, indent=1, sort_keys=True))
    return cid, None


def run_test(jobs, split="test", cases_file=None, limit=0):
    from v4_common import guarded_ids
    ids = guarded_ids(split)[: limit or None]
    if cases_file:
        keep = set(json.load(open(cases_file))); ids = [i for i in ids if i[1] in keep]
    with Pool(jobs) as pool:
        for cid, err in pool.imap_unordered(test_worker, ids, chunksize=1):
            if err: print(f"CASE-ERROR {cid} {err}", flush=True)
    for m in ("B0-EARLIEST", "B0-EARLIEST-TOPO", "B0-EARLIEST-ABSTAIN", "ALWAYS-ABSTAIN", "ORACLE-ROOT", "V3-OBS"):
        rows = [json.load(open(f)) for f in sorted((TEST_OUT / m).glob("*.json")) if f.name != "summary.json"]
        if rows:
            s = write(m, split, rows, {"frozen": True}); print(m, {k: s[k] for k in ("n", "coverage", "n_errors")})


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--splits", nargs="+", default=["dev", "calib"]); ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--cases-file", help="json list of case ids (orchestrator retry only; test)")
    ap.add_argument("--out-root", help="flat output root: run the frozen-test code path on ONE split (calib/dev smoke) into this dir")
    ap.add_argument("--limit", type=int, default=0, help="smoke only (not with test)")
    a = ap.parse_args(); guard(a.splits)
    global FLAT, TEST_OUT
    if a.out_root:
        FLAT, TEST_OUT = True, Path(a.out_root)
    if "test" in a.splits:
        if a.splits != ["test"] or a.limit: sys.exit("test must be run on its own, without --limit")
        FLAT = True
        return run_test(a.jobs, "test", a.cases_file)
    if a.out_root:
        if len(a.splits) != 1: sys.exit("--out-root needs exactly one split")
        return run_test(a.jobs, a.splits[0], a.cases_file, a.limit)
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
        rows = [abstain_rec(*res[sp][c]["B0-EARLIEST"], ab) for c in ids[sp]]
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
