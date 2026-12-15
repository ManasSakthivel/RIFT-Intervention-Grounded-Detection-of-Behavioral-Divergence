#!/usr/bin/env python3
"""Cache the FROZEN v4 feature extraction + rank() output once per case (label-free computation; labels stored only as metadata).

  python scripts/v4_1_extract_features.py [--jobs 7] [--limit N] [--cache DIR]
Cases: RE1 (roles dev+calib) and RE2 (role test) of artifacts/v4/splits/split_manifest.json.  Output per case:
  <cache>/<suite>/<case_id>.json = {case_id, suite, system, fault_type, true_root, ranking, conf, gates, runtime_s, error}
where ``gates`` = label-free gate quantities from extract_features (fci status, n_nodes, n_div_all, n_edges, n_forbidden, cands[]).
Uses the frozen v4 config (artifacts/v4/frozen_config.json).  Never touches any other dataset.
"""
from __future__ import annotations

import argparse, json, os, signal, sys, time, warnings
from multiprocessing import Pool
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
CACHE = Path("/root/testproj/cache/v4_1_features")
CASE_TIMEOUT_S = 900
VIEWS = {"RE1": "/root/testproj/data/views/RE1", "RE2": "/root/testproj/data/views/RE2"}
_CFG = None


def dev_ids():
    roles = json.load(open(REPO / "artifacts/v4/splits/split_manifest.json"))["roles"]
    ids = [x for r in ("dev", "calib", "test") for x in roles[r]]
    assert all(i.split("/")[0] in VIEWS for i in ids)
    return ids


def work(sid):
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[v] = "1"
    from src.rift.attribution_v4.pipeline import RankWeights, V4Config, extract_features, rank
    from src.rift.external import rcaeval_adapter as A
    cfg, cache = _CFG
    suite, cid = sid.split("/", 1)
    try:
        case = A.load_case(VIEWS[suite], cid)
        obs = A.to_rift_obs(case)
    except Exception as exc:  # noqa: BLE001
        return {"case_id": cid.lower(), "suite": suite, "system": None, "fault_type": None, "true_root": None, "ranking": [], "conf": None,
                "gates": None, "runtime_s": 0.0, "error": f"LOAD:{type(exc).__name__}:{str(exc)[:200]}"}
    vc = V4Config(k=cfg["k"], topology=cfg["topology"], prefilter=cfg.get("prefilter", True), drift=cfg.get("drift", False),
                  fci_robust=cfg.get("fci_robust", False))
    wt, wa, wd = cfg["weights"]
    t0 = time.perf_counter()
    err, gates = None, None
    signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError()))
    signal.alarm(CASE_TIMEOUT_S)
    try:
        feat = extract_features(obs, case.system, vc)
        r = rank(feat, RankWeights(wt, wa, wd))
        gates = {k: feat[k] for k in ("fci", "n_nodes", "n_div_all", "n_edges", "n_forbidden", "cands")}
    except Exception as exc:  # noqa: BLE001
        r, err = {"ranking": [], "conf": None}, f"{type(exc).__name__}"
    finally:
        signal.alarm(0)
    return {"case_id": case.case_id, "suite": suite, "system": case.system, "fault_type": case.fault_type, "true_root": case.true_root,
            "ranking": r["ranking"], "conf": r["conf"], "gates": gates, "runtime_s": round(time.perf_counter() - t0, 3), "error": err}


def main():
    global _CFG
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=7)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cache", default=str(CACHE))
    ap.add_argument("--config", default=str(REPO / "artifacts/v4/frozen_config.json"))
    a = ap.parse_args()
    assert a.jobs <= 7
    cfg = json.load(open(a.config))
    cache = Path(a.cache)
    _CFG = (cfg, cache)
    ids = dev_ids()[: a.limit or None]
    todo = [i for i in ids if not (cache / i.split("/")[0] / f"{i.split('/', 1)[1].lower()}.json").exists()]
    print(f"{len(ids)} cases, {len(todo)} to compute", flush=True)
    with Pool(a.jobs) as pool:
        for k, r in enumerate(pool.imap_unordered(work, todo, chunksize=1)):
            d = cache / r["suite"]
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{r['case_id']}.json").write_text(json.dumps(r, sort_keys=True))
            if r.get("error"):
                print(f"CASE-ERROR {r['case_id']} {r['error']}", flush=True)
            if k % 50 == 0:
                print(f"done {k + 1}/{len(todo)}", flush=True)
    print("finished", flush=True)


if __name__ == "__main__":
    main()
