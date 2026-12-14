#!/usr/bin/env python3
"""RIFT v4 dev runner (dev = RE1 minus calib; calib = RE1 calibration groups; RE2/RE3 test data is NEVER opened).

Per feature config (k, topology): extract features for dev+calib cases in parallel (cached), then for each ranking-weights setting:
calibrate abstention on CALIB only -> apply to DEV -> write artifacts/v4/dev/<config_id>/{per_case/*.json,summary.json,summary.md},
artifacts/v4/calibration/<config_id>/{calibration.json,curve.csv}; append to artifacts/v4/config_log.jsonl (append-only).
Comparators on the same dev cases: frozen V3 (V3-OBS primary; V3-OBS-TOP{10,15,20,30} = same prefilter budget) and ALWAYS-ABSTAIN.
Metrics reuse scripts/external_rcaeval_analyze._metrics (AC@1 = ac1_all, coverage, precision, utility lambda=2 kappa=0.05) and
sprint451 Clusters for the paired cluster bootstrap. AC@3 (true root in the top-3 ranking / n) is new; frozen V3 returns a single
answer so its AC@3 is reported as top-1-only (= AC@1).

  nohup python scripts/v4_run_dev.py --ks 10 15 20 30 --topology 0 1 --weights 1,0,0 1,0.25,0 ... --jobs 14 &
"""
from __future__ import annotations

import argparse, itertools, datetime as dt, importlib.util, json, os, pickle, signal, subprocess, sys, time, warnings
from multiprocessing import Pool
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
DATA_VIEWS = "/root/testproj/data/views/RE1"          # RE1 ONLY
OBS_CACHE = Path("/root/testproj/cache/v4obs")
FEAT_CACHE = Path("/root/testproj/cache/v4feat")
V3_CACHE = Path("/root/testproj/cache/v4v3")
ART = REPO / "artifacts" / "v4"
LOG = ART / "config_log.jsonl"
LAM, KAP = 2.0, 0.05
V3_KS = (10, 15, 20, 30)
CASE_TIMEOUT_S = 900


def _load_mod(name, rel):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def split_ids(roles=("dev", "calib")):
    man = json.load(open(ART / "splits" / "split_manifest.json"))["roles"]
    out = {}
    for r in roles:
        assert r in ("dev", "calib"), "test roles are never loaded here"
        ids = []
        for x in man[r]:
            assert x.startswith("RE1/"), x
            ids.append(x[4:])
        out[r] = ids
    assert not set(out.get("dev", [])) & set(out.get("calib", []))
    return out


def load_obs(cid):
    f = OBS_CACHE / f"{cid}.pkl"
    if not f.exists():
        from src.rift.external import rcaeval_adapter as A
        case = A.load_case(DATA_VIEWS, cid)
        OBS_CACHE.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f".{os.getpid()}.tmp")
        pickle.dump((A.to_rift_obs(case), case.true_root, case.system, case.fault_type), open(tmp, "wb"))
        os.replace(tmp, f)
    return pickle.load(open(f, "rb"))


class _TO(Exception):
    pass


def _alarm(*_):
    raise _TO()


def feat_worker(a):
    cid, kw = a
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[v] = "1"
    from src.rift.attribution_v4.pipeline import V4Config, extract_features
    cfg = V4Config(**kw)
    f = FEAT_CACHE / cfg.feat_id / f"{cid}.json"
    if f.exists():
        return cid
    obs, tr, sy, ft = load_obs(cid)
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(CASE_TIMEOUT_S)
    t0 = time.perf_counter()
    try:
        feat = extract_features(obs, sy, cfg)            # label-free: true_root is not passed
    except _TO:
        feat = {"system": sy, "cfg": {}, "cands": [], "fci": "TIMEOUT", "kept": []}
    except Exception as exc:  # noqa: BLE001
        feat = {"system": sy, "cfg": {}, "cands": [], "fci": f"ERR:{type(exc).__name__}:{exc}"[:200], "kept": []}
    finally:
        signal.alarm(0)
    feat["runtime_s"] = round(time.perf_counter() - t0, 2)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(feat, sort_keys=True))
    os.replace(tmp, f)
    return cid


def v3_worker(cid):
    """Frozen V3 arms on one dev case (cached): V3-OBS and V3-OBS-TOP{k}. V3 code untouched."""
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[v] = "1"
    f = V3_CACHE / f"{cid}.json"
    if f.exists():
        return cid
    from src.rift.external import methods as M
    obs, tr, sy, ft = load_obs(cid)

    class C:  # minimal case view for make_record
        case_id, system, fault_type, true_root = cid, sy, ft, tr
    recs = {}
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(CASE_TIMEOUT_S * 2)
    try:
        r = M.run_v3_front(obs, cid)
        recs["V3-OBS"] = M.make_record(C, "V3-OBS", r["reached"], r["first_target"], r["runtime_s"])
        for k in V3_KS:
            if len(obs["metrics"]) <= k:
                rk = r
            else:
                rk = M.run_v3_front(M.restrict_obs(obs, M.top_services(obs, k)), cid)
            recs[f"V3-OBS-TOP{k}"] = M.make_record(C, f"V3-OBS-TOP{k}", rk["reached"], rk["first_target"], rk["runtime_s"])
    except _TO:
        for m in ["V3-OBS"] + [f"V3-OBS-TOP{k}" for k in V3_KS]:
            recs[m] = M.make_record(C, m, False, None, CASE_TIMEOUT_S, "timeout")
    finally:
        signal.alarm(0)
    V3_CACHE.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(recs, sort_keys=True))
    os.replace(tmp, f)
    return cid


def git_head():
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()


def log_config(entry):
    entry = dict(entry, ts=dt.datetime.now().astimezone().isoformat(timespec="seconds"), commit=git_head())
    with open(LOG, "a") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


def summarize(rows_by_method, cases, AN, S451, B=4000):
    """rows_by_method[m][cid] -> record. Returns overall + per-system metrics and paired dU CIs vs every other method."""
    import numpy as np
    out = {"overall": {}, "per_system": {}}
    clusters = [f"{c['system']}|{c['fault_type']}" for c in cases]
    cl = S451.Clusters(clusters, B, 7)

    def uvec(m):
        return np.array([float(r["correct"]) - LAM * float(r["unsafe"]) - KAP * r["n_do"]
                         for r in (rows_by_method[m][c["case_id"]] for c in cases)])

    def ci(d):
        S = cl.sums(d)
        th = S[cl.draw].sum(1) / cl.Mdraw
        return {"mean": float(S.sum() / cl.cnt.sum()), "pct95": [float(x) for x in np.percentile(th, [2.5, 97.5])]}
    for m, rows in rows_by_method.items():
        rl = [rows[c["case_id"]] for c in cases]
        mm = AN._metrics(rl)
        n = len(rl)
        mm["ac3_all"] = sum(bool(r.get("ac3")) for r in rl) / n if m.startswith("V4") else (mm["ac1_all"] if m != "ALWAYS-ABSTAIN" else 0.0)
        mm["ac1_rank"] = (sum(bool(r.get("top1_ok")) for r in rl) / n) if m.startswith("V4") else None   # ranking-only AC@1 (ignores abstention)
        mm["ac3_note"] = "top-3 of full ranking" if m.startswith("V4") else "top-1-only method: AC@3 = AC@1"
        mm["U_ci95"] = ci(uvec(m))["pct95"]
        out["overall"][m] = mm
        out["per_system"][m] = {}
        for s in sorted({c["system"] for c in cases}):
            sl = [rows[c["case_id"]] for c in cases if c["system"] == s]
            sm = AN._metrics(sl)
            sm["ac3_all"] = (sum(bool(r.get("ac3")) for r in sl) / len(sl)) if m.startswith("V4") else (sm["ac1_all"] if m != "ALWAYS-ABSTAIN" else 0.0)
            out["per_system"][m][s] = sm
    out["paired_dU"] = {}
    for m in rows_by_method:
        if m.startswith("V4"):
            out["paired_dU"][m] = {o: ci(uvec(m) - uvec(o)) for o in rows_by_method if o != m}
    return out


def md(summary, cid, ns):
    L = [f"# {cid}", "", "| method | cov | prec | AC@1 | AC@3 | U(2,0.05) | U 95% CI |", "|---|---|---|---|---|---|---|"]
    f = lambda x: "-" if x is None else f"{x:.3f}"
    for m, v in summary["overall"].items():
        L.append(f"| {m} | {f(v['coverage'])} | {f(v['precision_on_answered'])} | {f(v['ac1_all'])} | {f(v['ac3_all'])} | "
                 f"{v['mean_U_point_lam2_kap0.05']:+.3f} | [{v['U_ci95'][0]:+.3f},{v['U_ci95'][1]:+.3f}] |")
    for s in sorted(next(iter(summary["per_system"].values()))):
        L += ["", f"## {s}", "| method | cov | prec | AC@1 | AC@3 | U |", "|---|---|---|---|---|---|"]
        for m, v in summary["per_system"].items():
            x = v[s]
            L.append(f"| {m} | {f(x['coverage'])} | {f(x['precision_on_answered'])} | {f(x['ac1_all'])} | {f(x['ac3_all'])} | {x['mean_U_point_lam2_kap0.05']:+.3f} |")
    return "\n".join(L) + "\n"


def cfg_kwargs(a):
    import itertools
    return [dict(k=k, topology=bool(t), prefilter=bool(pf), drift=bool(dr), fci_robust=bool(fr))
            for k, t, pf, dr, fr in itertools.product(a.ks, a.topology, a.prefilter, a.drift, a.fci_robust)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ks", type=int, nargs="+", default=[15])
    ap.add_argument("--topology", type=int, nargs="+", default=[0])
    ap.add_argument("--weights", nargs="+", default=["1,0,0"], help="w_t,w_a,w_d triples")
    ap.add_argument("--C", type=float, nargs="+", default=[1.0], help="abstainer L2 strength grid")
    ap.add_argument("--prefilter", type=int, nargs="+", default=[1], help="ablation: 0 = V3-style cap instead of EBD top-k")
    ap.add_argument("--drift", type=int, nargs="+", default=[0], help="ablation: 1 = drift_fn hook (drift_correct) on")
    ap.add_argument("--fci-robust", type=int, nargs="+", default=[0], help="1 = prune constant/duplicate columns before FCI")
    ap.add_argument("--abstain", nargs="+", default=["calibrated"], choices=["calibrated", "fixed", "all"],
                    help="calibrated = threshold chosen on calib; fixed = 0.5 on the calibrated-LR score; all = never abstain")
    ap.add_argument("--jobs", type=int, default=14)
    ap.add_argument("--skip-v3", action="store_true")
    a = ap.parse_args()
    from src.rift.attribution_v4.abstain import calibrate
    from src.rift.attribution_v4.pipeline import RankWeights, V4Config, rank
    from src.rift.external import methods as M
    AN = _load_mod("ext_an", "scripts/external_rcaeval_analyze.py")
    S451 = AN.S451
    ids = split_ids()
    allids = ids["dev"] + ids["calib"]
    with Pool(min(a.jobs, 14)) as pool:
        pool.map(load_obs, allids, chunksize=4)
        if not a.skip_v3:
            pool.map(v3_worker, ids["dev"], chunksize=2)
        for kw in cfg_kwargs(a):
            t0 = time.time()
            pool.map(feat_worker, [(c, kw) for c in allids], chunksize=2)
            print(f"features {kw} done in {time.time()-t0:.0f}s", flush=True)
    meta = {c: load_obs(c) for c in allids}

    class Case:
        def __init__(s, cid):
            _, s.true_root, s.system, s.fault_type = meta[cid]
            s.case_id = cid
    cases_dev = [{"case_id": c, "system": meta[c][2], "fault_type": meta[c][3]} for c in ids["dev"]]
    v3 = {c: json.load(open(V3_CACHE / (c + ".json"))) for c in ids["dev"]} if (V3_CACHE / (ids["dev"][0] + ".json")).exists() else {}
    for kw in cfg_kwargs(a):
        if True:
            cfg = V4Config(**kw)
            k, topo = cfg.k, int(cfg.topology)
            feats = {c: json.load(open(FEAT_CACHE / cfg.feat_id / f"{c}.json")) for c in allids}
            for wstr, Cc, abm in itertools.product(a.weights, a.C, a.abstain):
                wt, wa, wd = (float(x) for x in wstr.split(","))
                w = RankWeights(wt, wa, wd)
                if True:
                    config_id = f"{cfg.feat_id}_{w.wid}_C{Cc:g}" + ("" if abm == "calibrated" else f"_ab{abm}")
                    rk = {c: rank(feats[c], w) for c in allids}
                    # ---- calibrate on CALIB only
                    cal_ids = ids["calib"]
                    confs = [rk[c]["conf"] for c in cal_ids]
                    corr = [bool(rk[c]["ranking"]) and rk[c]["ranking"][0] == meta[c][1] for c in cal_ids]
                    ab, curve, best_u = calibrate(confs, corr, C=Cc)
                    if abm != "calibrated":                      # ablation: threshold NOT calibrated
                        ab.threshold, ab.degenerate = (0.5 if abm == "fixed" else 0.0), None
                    cdir = ART / "calibration" / config_id
                    cdir.mkdir(parents=True, exist_ok=True)
                    (cdir / "calibration.json").write_text(json.dumps(
                        {"config_id": config_id, "split": "calib", "n_calib": len(cal_ids), "abstainer": ab.to_json(),
                         "calib_utility_at_threshold": best_u, "lambda": LAM, "kappa": KAP,
                         "calib_always_correct_top1": sum(corr) / len(corr)}, indent=1, sort_keys=True))
                    with open(cdir / "curve.csv", "w") as fh:
                        fh.write("threshold,coverage,precision,n_answered,n_correct,utility\n")
                        for r in curve:
                            fh.write(f"{r['threshold']},{r['coverage']},{r['precision'] if r['precision'] is not None else ''},{r['n_answered']},{r['n_correct']},{r['utility']}\n")
                    # ---- apply to DEV
                    v4rows = {}
                    for c in ids["dev"]:
                        ranking = rk[c]["ranking"]
                        ans = ab.decide(rk[c]["conf"])
                        r = M.make_record(Case(c), "V4", ans, ranking[0] if ranking else None, feats[c].get("runtime_s", 0.0),
                                          None, ranking=ranking[:5], top1_ok=bool(ranking and ranking[0] == meta[c][1]), ac3=bool(meta[c][1] in ranking[:3]),
                                          score=(ab.score(rk[c]["conf"]) if rk[c]["conf"] else None), fci=feats[c].get("fci"))
                        v4rows[c] = r
                    rows = {"V4": v4rows}
                    if v3:
                        for m in ["V3-OBS"] + [f"V3-OBS-TOP{kk}" for kk in V3_KS]:
                            rows[m] = {c: v3[c][m] for c in ids["dev"]}
                    rows["ALWAYS-ABSTAIN"] = {c: M.always_abstain_record(Case(c)) for c in ids["dev"]}
                    summ = summarize(rows, cases_dev, AN, S451)
                    ddir = ART / "dev" / config_id
                    (ddir / "per_case").mkdir(parents=True, exist_ok=True)
                    for c, r in v4rows.items():
                        (ddir / "per_case" / f"{c}.json").write_text(json.dumps(r, indent=1, sort_keys=True))
                    summ["config"] = {"config_id": config_id, "k": k, "topology": bool(topo), "weights": [wt, wa, wd], "C": Cc,
                                      "prefilter": cfg.prefilter, "drift": cfg.drift, "fci_robust": cfg.fci_robust, "abstain_mode": abm,
                                      "abstain_threshold": ab.threshold, "abstain_degenerate": ab.degenerate}
                    (ddir / "summary.json").write_text(json.dumps(summ, indent=1, sort_keys=True))
                    (ddir / "summary.md").write_text(md(summ, config_id, len(cases_dev)))
                    ov = summ["overall"]["V4"]
                    log_config({"config_id": config_id, "k": k, "topology": bool(topo), "weights": [wt, wa, wd], "C": Cc,
                                "prefilter": cfg.prefilter, "drift": cfg.drift, "fci_robust": cfg.fci_robust, "abstain_mode": abm,
                                "tt_dev": {x: summ["per_system"]["V4"]["tt"][x] for x in ("coverage", "precision_on_answered", "ac1_all", "ac3_all")},
                                "n_dev": len(cases_dev), "n_calib": len(cal_ids), "calib_utility": best_u,
                                "threshold": ab.threshold, "degenerate": ab.degenerate,
                                "dev": {x: ov[x] for x in ("coverage", "precision_on_answered", "ac1_all", "ac3_all", "mean_U_point_lam2_kap0.05")}})
                    print(config_id, {x: (round(ov[x], 3) if ov[x] is not None else None) for x in ("coverage", "precision_on_answered", "ac1_all", "ac3_all", "mean_U_point_lam2_kap0.05")}, flush=True)
    if v3:
        print("V3 dev:", {m: (round(v["coverage"], 3), round(v["ac1_all"], 3), round(v["mean_U_point_lam2_kap0.05"], 3)) for m, v in summ["overall"].items() if m.startswith("V3")})


if __name__ == "__main__":
    main()
