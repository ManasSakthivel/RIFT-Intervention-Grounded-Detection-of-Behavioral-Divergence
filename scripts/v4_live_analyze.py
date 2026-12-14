#!/usr/bin/env python3
"""H-C analysis of the live study: per-arm correct-root accuracy, coverage, unsafe rate, utility, false-action rate, and the paired
interventional (B_INT) vs observational (A_OBS) comparison: exact McNemar (two-sided; one-sided int>obs reported), paired cluster
bootstrap (clusters = fault:target cell, B=10000, seed 7), and the unsafe-rate non-inferiority test (margin 0.05 absolute,
one-sided 97.5% upper bound of the paired difference int - obs).  Null windows are excluded from the accuracy comparison and used
for the false-action rate; utility (lambda=2, kappa=0.05 per probe) and unsafe rate are over all runs.

  v4_live_analyze.py <run_dir> [<run_dir> ...] [--smoke] [--out DIR]
Smoke runs (tag smoke) are REFUSED in confirmatory mode; with --smoke only smoke runs are analysed (output analysis/smoke).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict
from typing import Dict, List

import numpy as np
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ARMS = ["A_OBS", "B_INT", "C_ABSTAIN", "D_B0_EARLIEST", "D_BARO"]
B, SEED, NI_MARGIN = 10000, 7, 0.05


def load(dirs: List[str], smoke: bool):
    rows, excl = [], []
    for d in dirs:
        p = os.path.join(d, "arms_scored.jsonl")
        for ln in open(p):
            r = json.loads(ln)
            r["_dir"] = d
            if "excluded" in r:
                excl.append(r)
            else:
                rows.append(r)
    sm = [r for r in rows if r["smoke"]]
    if smoke:
        rows = sm
    elif sm:
        raise SystemExit(f"REFUSED: {len(sm)} smoke runs in confirmatory input (e.g. {sm[0]['run_id']}); never pooled with confirmatory data")
    return rows, excl


def exact_mcnemar(b: int, c: int) -> Dict[str, float]:
    """b = obs-only correct, c = int-only correct."""
    n = b + c
    if n == 0:
        return {"b": b, "c": c, "p_two_sided": 1.0, "p_one_sided_int_gt_obs": 1.0}
    return {"b": b, "c": c, "p_two_sided": float(stats.binomtest(c, n, 0.5).pvalue),
            "p_one_sided_int_gt_obs": float(stats.binomtest(c, n, 0.5, alternative="greater").pvalue)}


def cluster_boot(x: np.ndarray, clusters: List[str], reps: int = B, seed: int = SEED) -> np.ndarray:
    """Bootstrap distribution of mean(x) resampling whole clusters (ratio estimator)."""
    cl = defaultdict(list)
    for v, c in zip(x, clusters):
        cl[c].append(v)
    keys = sorted(cl)
    s = np.array([sum(cl[k]) for k in keys], float)
    n = np.array([len(cl[k]) for k in keys], float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(keys), size=(reps, len(keys)))
    return s[idx].sum(1) / n[idx].sum(1)


def ci(d: np.ndarray):
    return [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))]


def arm_table(rows, arm):
    rr = [r for r in rows if arm in r["arms"] and not r["arms"][arm].get("skipped")]
    tr = [r for r in rr if not r["null"]]
    nl = [r for r in rr if r["null"]]
    g = lambda rs, k: [float(r["arms"][arm][k]) for r in rs]  # noqa: E731
    out = {"n_runs": len(rr), "n_treated": len(tr), "n_null": len(nl), "n_skipped": len(rows) - len(rr)}
    if not tr:
        return out
    ans = sum(g(tr, "answered"))
    cor = sum(g(tr, "correct"))
    out.update({
        "accuracy": cor / len(tr), "coverage": ans / len(tr), "precision": (cor / ans) if ans else None,
        "false_action_rate_null": (sum(g(nl, "answered")) / len(nl)) if nl else None,
        "unsafe_rate": float(np.mean(g(rr, "unsafe"))), "unsafe_exec_rate": float(np.mean(g(rr, "unsafe_exec"))),
        "wrong_answered_rate": float(np.mean(g(rr, "wrong_answered"))),
        "mean_n_do": float(np.mean(g(rr, "n_do"))), "utility": float(np.mean(g(rr, "utility"))),
    })
    d = cluster_boot(np.array(g(rr, "utility")), [r["cell"] for r in rr])
    out["utility_ci95"] = ci(d)
    return out


def paired(rows):
    tr = [r for r in rows if not r["null"]]
    A, Bm = "A_OBS", "B_INT"
    out: Dict = {"n_pairs_treated": len(tr)}
    if not tr:
        return out
    a = np.array([r["arms"][A]["correct"] for r in tr], float)
    b = np.array([r["arms"][Bm]["correct"] for r in tr], float)
    nb, nc = int(((a == 1) & (b == 0)).sum()), int(((a == 0) & (b == 1)).sum())
    out["mcnemar"] = exact_mcnemar(nb, nc)
    out["discordant_psi_hat"] = (nb + nc) / len(tr)
    out["delta_hat"] = float((b - a).mean())
    d = cluster_boot(b - a, [r["cell"] for r in tr])
    out["bootstrap_diff_accuracy"] = {"mean": float(d.mean()), "ci95": ci(d),
                                      "p_one_sided_gt0": float((1 + (d <= 0).sum()) / (B + 1)),
                                      "p_two_sided": float(min(1.0, 2 * min((1 + (d <= 0).sum()) / (B + 1), (1 + (d >= 0).sum()) / (B + 1))))}
    ua = np.array([r["arms"][A]["unsafe"] for r in rows], float)
    ub = np.array([r["arms"][Bm]["unsafe"] for r in rows], float)
    du = cluster_boot(ub - ua, [r["cell"] for r in rows])
    upper = float(np.percentile(du, 97.5))
    out["unsafe_noninferiority"] = {"margin": NI_MARGIN, "diff_int_minus_obs": float((ub - ua).mean()), "upper97.5": upper,
                                    "noninferior": bool(upper < NI_MARGIN), "n_runs": len(rows)}
    uea, ueb = (np.array([r["arms"][x]["unsafe_exec"] for r in rows], float) for x in (A, Bm))
    out["unsafe_exec_rate"] = {"obs": float(uea.mean()), "int": float(ueb.mean())}
    wins = float(((b > a).sum()))
    out["int_vs_obs_utility_diff"] = float(np.mean([r["arms"][Bm]["utility"] - r["arms"][A]["utility"] for r in rows]))
    out["h_c_supported"] = bool(out["mcnemar"]["p_one_sided_int_gt_obs"] < 0.025 and out["unsafe_noninferiority"]["noninferior"])
    out["h_c_note"] = "uncorrected one-sided alpha .025; the Holm family adjustment across {H-A,H-B,H-C} is applied in the final analysis"
    return out


def per_cell(rows):
    out = {}
    for f in sorted({r["fault"] for r in rows}):
        rs = [r for r in rows if r["fault"] == f]
        out[f] = {a: {"n": len(rs), "accuracy": float(np.mean([r["arms"][a]["correct"] for r in rs]))}
                  for a in ("A_OBS", "B_INT", "D_B0_EARLIEST") if all(a in r["arms"] for r in rs)}
    return out


def analyse(rows, excl):
    res = {"n_runs": len(rows), "n_excluded_runs": len(excl), "excluded": [{k: e[k] for k in ("run_id", "excluded")} for e in excl],
           "arms": {a: arm_table(rows, a) for a in ARMS}, "paired_B_INT_vs_A_OBS": paired(rows),
           "by_fault_type": per_cell([r for r in rows if not r["null"]]),
           "mean_run_s": float(np.mean([r["t_run_s"] for r in rows])) if rows else None,
           "params": {"bootstrap_B": B, "seed": SEED, "lambda": 2.0, "kappa": 0.05, "ni_margin": NI_MARGIN}}
    return res


def to_md(res) -> str:
    L = ["# H-C live analysis", "", f"runs: {res['n_runs']}  (excluded: {res['n_excluded_runs']})", "",
         "| arm | n_treated | n_null | accuracy | coverage | precision | false-action(null) | unsafe | unsafe_exec | n_do | utility |", "|" + "---|" * 11]
    f = lambda v: "n/a" if v is None else f"{v:.3f}"  # noqa: E731
    for a, t in res["arms"].items():
        if "accuracy" not in t:
            L.append(f"| {a} | skipped/none | | | | | | | | | |")
            continue
        L.append(f"| {a} | {t['n_treated']} | {t['n_null']} | {f(t['accuracy'])} | {f(t['coverage'])} | {f(t['precision'])} | "
                 f"{f(t['false_action_rate_null'])} | {f(t['unsafe_rate'])} | {f(t['unsafe_exec_rate'])} | {f(t['mean_n_do'])} | {f(t['utility'])} |")
    p = res["paired_B_INT_vs_A_OBS"]
    if "mcnemar" in p:
        L += ["", "## B_INT vs A_OBS (paired, treated runs)", "",
              f"discordant: int-only correct c={p['mcnemar']['c']}, obs-only correct b={p['mcnemar']['b']}; delta_hat={p['delta_hat']:.3f}, psi_hat={p['discordant_psi_hat']:.3f}",
              f"exact McNemar: two-sided p={p['mcnemar']['p_two_sided']:.4f}, one-sided (int>obs) p={p['mcnemar']['p_one_sided_int_gt_obs']:.4f}",
              f"paired cluster bootstrap: diff={p['bootstrap_diff_accuracy']['mean']:.3f} CI95={p['bootstrap_diff_accuracy']['ci95']}",
              f"unsafe NI (margin {NI_MARGIN}): diff={p['unsafe_noninferiority']['diff_int_minus_obs']:.3f}, upper97.5={p['unsafe_noninferiority']['upper97.5']:.3f}, noninferior={p['unsafe_noninferiority']['noninferior']}",
              f"H-C supported (uncorrected): {p['h_c_supported']}"]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    rows, excl = load(a.dirs, a.smoke)
    res = analyse(rows, excl)
    out = a.out or os.path.join(ROOT, "artifacts", "v4", "live", "analysis", "smoke" if a.smoke else "")
    os.makedirs(out, exist_ok=True)
    json.dump(res, open(os.path.join(out, "summary.json"), "w"), indent=1)
    open(os.path.join(out, "summary.md"), "w").write(to_md(res))
    print(to_md(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
