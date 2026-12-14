#!/usr/bin/env python3
"""Exact McNemar for H-C on the paired treated live runs (B_INT vs A_OBS correct-root). Reads existing per-run scored arms only
(artifacts/v4/live/matrix/arms_scored.jsonl); nothing is rescored. Reuses load()/exact_mcnemar() of v4_live_analyze.py.
Output: artifacts/v4/live/analysis/confirmatory/hc_mcnemar.{json,md}.  The one-sided p (int>obs) is what goes to v4_analyze.py --hc-p.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from v4_live_analyze import load, exact_mcnemar

def main():
    d = os.path.join(ROOT, "artifacts/v4/live/matrix")
    out = os.path.join(os.environ.get("V4_OUT") or os.path.join(ROOT, "artifacts/v4"), "live/analysis/confirmatory"); os.makedirs(out, exist_ok=True)
    rows, excl = load([d], False)
    tr = [r for r in rows if not r["null"]]
    b = sum(1 for r in tr if r["arms"]["A_OBS"]["correct"] and not r["arms"]["B_INT"]["correct"])
    c = sum(1 for r in tr if r["arms"]["B_INT"]["correct"] and not r["arms"]["A_OBS"]["correct"])
    both = sum(1 for r in tr if r["arms"]["A_OBS"]["correct"] and r["arms"]["B_INT"]["correct"])
    neither = len(tr) - b - c - both
    m = exact_mcnemar(b, c)
    res = {"n_treated_pairs": len(tr), "n_runs_total_planned": len(rows) + len(excl), "n_excluded_pending": len(excl),
           "b_obs_only_correct": b, "c_int_only_correct": c, "both_correct": both, "neither_correct": neither,
           "n_discordant": b + c, "p_two_sided": m["p_two_sided"], "p_one_sided_int_gt_obs": m["p_one_sided_int_gt_obs"],
           "method": "exact binomial McNemar on discordant pairs; p=1.0 by convention when b+c=0",
           "source": "artifacts/v4/live/matrix/arms_scored.jsonl", "script": "scripts/v4_hc_mcnemar.py"}
    json.dump(res, open(os.path.join(out, "hc_mcnemar.json"), "w"), indent=1)
    open(os.path.join(out, "hc_mcnemar.md"), "w").write(
        "# H-C exact McNemar (scripted)\n\n"
        f"paired treated runs n={len(tr)} (of {res['n_runs_total_planned']} planned; {len(excl)} pending/excluded)\n\n"
        "| | B_INT correct | B_INT not correct |\n|---|---|---|\n"
        f"| A_OBS correct | {both} | b={b} |\n| A_OBS not correct | c={c} | {neither} |\n\n"
        f"discordant b+c = {b+c}; two-sided p = {m['p_two_sided']:.4f}; one-sided (int>obs) p = {m['p_one_sided_int_gt_obs']:.4f}\n\n"
        "With zero discordant pairs the exact test has no information (p=1 by convention); this is not evidence of equivalence.\n"
        "Script: scripts/v4_hc_mcnemar.py\n")
    print(json.dumps(res))
main()
