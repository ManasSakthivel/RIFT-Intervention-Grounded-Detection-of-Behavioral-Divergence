#!/usr/bin/env python3
"""v4.1 model selection: <=40 distinct candidate decision rules, leave-one-cluster-out CV on RE1+RE2 (645 dev cases, clusters = system x fault_type).

  python scripts/v4_1_select.py [--cache DIR] [--write-final]
Criterion (fixed in advance): maximise pooled mean dev utility U = mean(correct - 2*wrong) (kappa*n_do = 0 offline) under LOCO CV; first max wins.
Every configuration is appended to artifacts/v4_1/config_log.jsonl (append-only; configs whose hash is already in the log are skipped).
The frozen v4 decision (abstainer refit in the same LOCO manner) is the reference arm (logged with arm=v4_reference, not a candidate).
--write-final fits the best config on ALL dev data and writes artifacts/v4_1/{frozen_config,calibration}.json + cv_results.json.
"""
from __future__ import annotations

import argparse, json, sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.rift.attribution_v4_1.cv import CACHE, load_records, log_config, loco  # noqa: E402
from src.rift.attribution_v4_1.rule import DecisionRule, canonical_config, config_hash, config_id  # noqa: E402

ART = REPO / "artifacts" / "v4_1"
P = 2.0 / 3.0                      # lambda/(1+lambda): break-even answer probability at lambda=2


def candidates():
    c = []
    for f, C in (("base", 1.0), ("ext", 0.1), ("ext", 1.0)):
        c.append(canonical_config(f, C, "thr_in"))
    for mode in ("thr_oof", "bayes", "bayes_sys", "thr_oof_sys"):
        for f in ("base", "ext"):
            for C in (0.1, 1.0):
                c.append(canonical_config(f, C, mode, P if mode.startswith("bayes") else None))
    for p in (0.6, 0.75):
        for f in ("base", "ext"):
            c.append(canonical_config(f, 1.0, "bayes_sys", p))
    base = ("ext", 1.0, "bayes_sys", P)
    for g in ({"min_tgap": 1.0}, {"min_margin": 0.03}, {"require_fci": True}, {"min_tgap": 1.0, "require_fci": True}):
        c.append(canonical_config(*base, gate=g))
    c.append(canonical_config("ext", 1.0, "thr_oof", None, gate={"min_tgap": 1.0}))
    c.append(canonical_config("base", 0.1, "thr_oof", None, gate={"min_tgap": 1.0}))
    seen, out = set(), []
    for x in c:
        h = config_hash(x)
        if h not in seen:
            seen.add(h)
            out.append(x)
    assert len(out) <= 40, len(out)
    return out


def paired_boot(records, ans_a, ans_b, B=5000, seed=7):
    """cluster bootstrap of mean utility difference (a - b); descriptive only."""
    cl = np.asarray([f"{r['system']}|{r['fault_type']}" for r in records])
    ok = np.asarray([bool(r["ranking"]) and r["ranking"][0] == r["true_root"] for r in records])
    u = lambda a: (a & ok).astype(float) - 2.0 * (a & ~ok)
    d = u(ans_a) - u(ans_b)
    ids = sorted(set(cl))
    rng = np.random.default_rng(seed)
    s = np.array([d[cl == c].sum() for c in ids]); n = np.array([(cl == c).sum() for c in ids])
    draws = rng.integers(0, len(ids), (B, len(ids)))
    dist = s[draws].sum(1) / n[draws].sum(1)
    return float(d.mean()), [float(np.percentile(dist, 2.5)), float(np.percentile(dist, 97.5))], float(np.mean(dist > 0))


def loco_answers(records, config=None, reference=False):
    # re-run LOCO returning the answer vector (cheap)
    from src.rift.attribution_v4_1.cv import cluster_of, v4_reference_decisions
    cl = np.asarray([cluster_of(r) for r in records]); ans = np.zeros(len(records), bool)
    for c in sorted(set(cl)):
        te, tr = np.where(cl == c)[0], np.where(cl != c)[0]
        train, test = [records[i] for i in tr], [records[i] for i in te]
        if reference:
            ans[te] = v4_reference_decisions(train, test)
        else:
            rule = DecisionRule(config).fit(train)
            ans[te] = [rule.decide(r)["answer"] for r in test]
    return ans


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=CACHE)
    ap.add_argument("--write-final", action="store_true")
    a = ap.parse_args()
    ART.mkdir(parents=True, exist_ok=True)
    log = ART / "config_log.jsonl"
    done = {json.loads(l)["config_hash"] for l in open(log)} if log.exists() else set()
    R = load_records(a.cache)
    assert len(R) == 645, len(R)
    ref = loco(R, reference=True)
    results = {}
    if not (log.exists() and any(json.loads(l).get("arm") == "v4_reference" for l in open(log))):
        log_config(str(log), None, ref, arm="v4_reference")
    for cfg in candidates():
        h = config_hash(cfg)
        res = loco(R, cfg)
        results[h] = {"config": cfg, "config_id": config_id(cfg), **{k: v for k, v in res.items() if k != "per_cluster"}, "per_cluster": res["per_cluster"]}
        if h not in done:
            log_config(str(log), cfg, res)
        print(f"{config_id(cfg):55s} U={res['utility']:.4f} Uclu={res['utility_cluster_avg']:.4f} cov={res['coverage']:.3f} prec={res['precision']}", flush=True)
    rows = [json.loads(l) for l in open(log)]
    n_distinct = len({r["config_hash"] for r in rows if r["arm"] == "candidate"})
    best_h = max(results, key=lambda h: (round(results[h]["utility"], 12), -list(results).index(h)))
    best = results[best_h]
    print(f"reference v4 LOCO U={ref['utility']:.4f} cov={ref['coverage']:.3f} prec={ref['precision']:.3f}")
    print(f"BEST {best['config_id']} U={best['utility']:.4f}; distinct candidate configs logged: {n_distinct}")
    if a.write_final:
        ans_v41 = loco_answers(R, best["config"]); ans_v4 = loco_answers(R, reference=True)
        diff, ci, pgt = paired_boot(R, ans_v41, ans_v4)
        rule = DecisionRule(best["config"]).fit(R)
        cid = best["config_id"]
        frozen = {"config_id": cid, "version": "v4.1", "config_hash": best_h, "config": best["config"], "v4_config": "artifacts/v4/frozen_config.json",
                  "selection": {"criterion": "max pooled mean dev utility (lambda=2, kappa=0.05, n_do=0) under leave-one-cluster-out CV, clusters=system x fault_type, RE1+RE2 pooled (645 cases, 15 clusters); first max wins",
                                "n_distinct_candidate_configs": n_distinct, "cv_utility": best["utility"], "cv_coverage": best["coverage"], "cv_precision": best["precision"],
                                "v4_reference_cv_utility": ref["utility"], "dev_not_confirmatory": True}}
        (ART / "frozen_config.json").write_text(json.dumps(frozen, indent=1, sort_keys=True))
        cal = rule.to_json()
        cal["fit"] = {"n_cases": len(R), "suites": ["RE1", "RE2"], "n_clusters": len({f"{r['system']}|{r['fault_type']}" for r in R})}
        (ART / "calibration.json").write_text(json.dumps(cal, indent=1, sort_keys=True))
        out = {"reference_v4_refit": ref, "candidates": results, "best": best_h, "n_distinct_candidate_configs": n_distinct,
               "paired_cluster_bootstrap_v41_minus_v4": {"mean_diff": diff, "ci95": ci, "frac_gt0": pgt, "B": 5000, "note": "descriptive; selection-biased (best of N)"}}
        (ART / "cv_results.json").write_text(json.dumps(out, indent=1, sort_keys=True))
        print("paired diff", diff, ci, pgt)


if __name__ == "__main__":
    main()
