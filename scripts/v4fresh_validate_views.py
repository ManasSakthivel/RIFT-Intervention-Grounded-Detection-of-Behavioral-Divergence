#!/usr/bin/env python3
"""v4-fresh view verification + faithful-reproduction check (non-test-mode; mirrors scripts/v4_run_split.py::work()).

  v4fresh_validate_views.py ids RE1|RE2        # manifest ids all resolve through the adapter, manifest sha256 checked
  v4fresh_validate_views.py repro RE1|RE2 [N]  # run frozen v4 on N cases, compare to committed per-case results
Never used on RE3.  Writes nothing.
"""
from __future__ import annotations

import hashlib, json, sys, warnings
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
ART = REPO / "artifacts" / "v4"
VIEWS = "/root/testproj/data/views"


def manifest():
    p = ART / "splits" / "split_manifest.json"
    want = (ART / "splits" / "split_manifest.json.sha256").read_text().split()[0]
    return json.loads(p.read_text()), want == hashlib.sha256(p.read_bytes()).hexdigest()


def manifest_ids(suite, m):
    roles = ("dev", "calib") if suite == "RE1" else ("test",)
    return sorted(x.split("/", 1)[1] for r in roles for x in m["roles"][r] if x.startswith(suite + "/"))


def ids(suite):
    m, ok = manifest()
    xs = manifest_ids(suite, m)
    from src.rift.external import rcaeval_adapter as A
    have = set(A.list_case_ids(f"{VIEWS}/{suite}"))
    missing = [x for x in xs if x not in have]
    extra = sorted(have - set(xs))
    print(f"{suite}: manifest_sha256_ok={ok} manifest_ids={len(xs)} adapter_ids={len(have)} missing={len(missing)} extra={len(extra)}")
    for x in missing[:10]:
        print("MISSING", x)
    for x in extra[:10]:
        print("EXTRA", x)
    return not missing and not extra and ok


def run_case(suite, cid, cfg, cal):
    from src.rift.attribution_v4.abstain import Abstainer
    from src.rift.attribution_v4.pipeline import RankWeights, V4Config, extract_features, rank
    from src.rift.external import rcaeval_adapter as A
    case = A.load_case(f"{VIEWS}/{suite}", cid)
    obs = A.to_rift_obs(case)
    ab = Abstainer.from_json(cal["abstainer"])
    if cfg.get("abstain_mode", "calibrated") != "calibrated":
        ab.threshold, ab.degenerate = (0.5 if cfg["abstain_mode"] == "fixed" else 0.0), None
    vc = V4Config(k=cfg["k"], topology=cfg["topology"], prefilter=cfg.get("prefilter", True), drift=cfg.get("drift", False),
                  fci_robust=cfg.get("fci_robust", False))
    wt, wa, wd = cfg["weights"]
    feat = extract_features(obs, case.system, vc)
    r = rank(feat, RankWeights(wt, wa, wd))
    return {"ranking": r["ranking"], "score": ab.score(r["conf"]) if r["conf"] else None,
            "answered": bool(ab.decide(r["conf"])), "n_cols": int(sum(1 for c in case.raw.columns if c != "time")),
            "n_services": len(obs["metrics"])}


def repro(suite, n):
    import numpy as np
    cfg = json.load(open(ART / "frozen_config.json"))
    cal = json.load(open(ART / "calibration" / cfg["config_id"] / "calibration.json"))
    m, _ = manifest()
    xs = manifest_ids(suite, m)
    base = ART / ("dev" / Path(cfg["config_id"]) / "per_case" if suite == "RE1" else Path("test") / "v4")
    from src.rift.external import rcaeval_adapter as A
    have = set(A.list_case_ids(f"{VIEWS}/{suite}"))
    xs = [x for x in xs if (base / f"{x}.json").exists() and x in have]
    if sys.argv[4:5] == ["--system"]:
        xs = [x for x in xs if x.split("_")[0] == sys.argv[5]]
    pick = [xs[int(i)] for i in np.linspace(0, len(xs) - 1, n).astype(int)]
    allok = True
    for cid in pick:
        ref = json.load(open(base / f"{cid}.json"))
        got = run_case(suite, cid, cfg, cal)
        same_rank = got["ranking"][:len(ref["ranking"])] == ref["ranking"]  # dev per-case files store the top-5 only; RE2 files the full ranking
        ds = abs(got["score"] - ref["score"]) if got["score"] is not None and ref["score"] is not None else (0.0 if got["score"] == ref["score"] else 9.0)
        ok = same_rank and ds < 1e-9 and got["answered"] == ref["answered"] and got["n_cols"] == ref.get("n_cols", got["n_cols"]) \
            and got["n_services"] == ref.get("n_services", got["n_services"])
        allok &= ok
        print(f"{cid}: rank_equal={same_rank} score_diff={ds:.2e} answered={got['answered']}/{ref['answered']} "
              f"n_cols={got['n_cols']}/{ref.get('n_cols')} n_svc={got['n_services']}/{ref.get('n_services')} {'OK' if ok else 'MISMATCH'}")
    print(suite, "REPRO", "PASS" if allok else "FAIL")
    return allok


if __name__ == "__main__":
    mode, suite = sys.argv[1], sys.argv[2]
    if mode == "ids":
        sys.exit(0 if ids(suite) else 1)
    sys.exit(0 if repro(suite, int(sys.argv[3]) if len(sys.argv) > 3 else 6) else 1)
