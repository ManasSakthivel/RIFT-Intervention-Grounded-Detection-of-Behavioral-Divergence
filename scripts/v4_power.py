#!/usr/bin/env python3
"""Power analysis for H-C (RIFT v4 live testbed).

H-C estimand: paired difference in correct-root accuracy on the SAME live incidents,
interventional v4 (with concurrent control) minus observational v4.
Test: exact McNemar (two-sided binomial test on discordant pairs), alpha .05, power .80.

  delta = p_int - p_obs                  (effect)
  psi   = P(discordant pair)             (nuisance; drives N)
  N_analytic = (z_a*sqrt(psi) + z_b*sqrt(psi - delta^2))^2 / delta^2
Pilot inputs (all optional):
  --pilot-dir  manifest + per-run CSVs from `v4_live_matrix.py --pilot`: gives the control-service
               drift SD and the standardized fault effect (descriptive; documents measurement noise,
               and flags whether faults are even detectable in the metric channel).
  --pilot-outcomes JSON [{"obs":0|1,"int":0|1},...] paired correct-root outcomes, if the pipelines
               have been run on pilot incidents: psi and delta are then estimated (conservative upper
               psi, Jeffreys interval) instead of using the prior scenario.
Target N = the conservative scenario, inflated for design effect (runs of the same
target x fault cell are clustered; ICC prior) and for expected unusable runs, then rounded up
to a whole number of repetitions of the (fault x target) grid.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from typing import Dict, List, Optional

import numpy as np
from scipy import stats

CELLS = 32          # 4 faults x 8 targets
Z = stats.norm.ppf


def n_mcnemar(delta: float, psi: float, alpha: float = 0.05, power: float = 0.80) -> int:
    if delta <= 0 or psi < delta:
        raise ValueError("need 0 < delta <= psi")
    za, zb = Z(1 - alpha / 2), Z(power)
    return math.ceil((za * math.sqrt(psi) + zb * math.sqrt(psi - delta ** 2)) ** 2 / delta ** 2)


def mc_power(n: int, p_obs: float, p_int: float, psi: float, alpha: float = 0.05,
             sims: int = 4000, seed: int = 0) -> float:
    """Monte Carlo power of the exact McNemar test (trinomial discordant counts)."""
    delta = p_int - p_obs
    pc, pb = (psi + delta) / 2, (psi - delta) / 2
    rng = np.random.default_rng(seed)
    draws = rng.multinomial(n, [pc, pb, 1 - pc - pb], size=sims)
    hits = 0
    cache: Dict[tuple, float] = {}
    for c, b, _ in draws:
        k = (int(c), int(b))
        if k not in cache:
            cache[k] = 1.0 if c + b == 0 else stats.binomtest(int(c), int(c + b), 0.5).pvalue
        hits += cache[k] < alpha and c > b
    return hits / sims


def inflate(n: int, reps_hint: int = 4, icc: float = 0.10, unusable: float = 0.10) -> int:
    deff = 1 + (reps_hint - 1) * icc
    return math.ceil(n * deff / (1 - unusable))


def round_reps(n: int, cells: int = CELLS):
    reps = math.ceil(n / cells)
    return reps, reps * cells


# ---------------------------------------------------------------------------- pilot analysis
def _rate(rows, svc, phase):
    pts = [(float(r["t"]), float(r["cpu_usage_usec"])) for r in rows
           if r["service"] == svc and r["phase"] == phase and r["cpu_usage_usec"] != ""]
    if len(pts) < 2 or pts[-1][0] <= pts[0][0]:
        return None
    return (pts[-1][1] - pts[0][1]) / 1e6 / (pts[-1][0] - pts[0][0])     # cores


def _probe_mean(rows, phase):
    v = [float(r["probe_ms"]) for r in rows if r["service"] == "_probe" and r["phase"] == phase
         and r["probe_ms"] != "" and r["probe_status"] == "200"]
    return float(np.mean(v)) if v else None


def analyse_pilot(pilot_dir: str) -> dict:
    man = json.load(open(os.path.join(pilot_dir, "manifest.json")))
    ctl, eff, probe_eff, null_probe = [], [], [], []
    n_done = 0
    for run in man["runs"]:
        if run.get("status") != "done":
            continue
        n_done += 1
        with open(os.path.join(pilot_dir, run["metrics_csv"])) as f:
            rows = list(csv.DictReader(f))
        c_pre, c_f = _rate(rows, run["control_service"], "pre"), _rate(rows, run["control_service"], "fault")
        if c_pre is not None and c_f is not None:
            ctl.append(c_f - c_pre)
        p_pre, p_f = _probe_mean(rows, "pre"), _probe_mean(rows, "fault")
        if run["arm"] == "treated":
            t_pre, t_f = _rate(rows, run["target"], "pre"), _rate(rows, run["target"], "fault")
            if t_pre is not None and t_f is not None:
                eff.append(t_f - t_pre)
            if p_pre and p_f:
                probe_eff.append(p_f - p_pre)
        elif p_pre and p_f:
            null_probe.append(p_f - p_pre)
    sd = lambda v: float(np.std(v, ddof=1)) if len(v) > 1 else None   # noqa: E731
    return {"runs_used": n_done, "control_cpu_drift_sd_cores": sd(ctl),
            "target_cpu_change_mean_cores": float(np.mean(eff)) if eff else None,
            "target_cpu_change_sd_cores": sd(eff),
            "standardized_target_effect": (float(np.mean(eff)) / sd(ctl)) if eff and sd(ctl) else None,
            "probe_latency_change_ms_treated_mean": float(np.mean(probe_eff)) if probe_eff else None,
            "probe_latency_drift_ms_null_mean": float(np.mean(null_probe)) if null_probe else None,
            "probe_latency_drift_ms_null_sd": sd(null_probe),
            "note": "descriptive only; n<=6 so SDs are rough"}


def analyse_outcomes(pairs: List[dict]) -> dict:
    n = len(pairs)
    c = sum(1 for p in pairs if p["int"] and not p["obs"])
    b = sum(1 for p in pairs if p["obs"] and not p["int"])
    psi_hat = (b + c) / n
    # conservative: Jeffreys upper 80% bound on psi, delta shrunk to the lower 80% bound
    psi_up = float(stats.beta.ppf(0.9, b + c + 0.5, n - b - c + 0.5))
    d_hat = (c - b) / n
    return {"n_pairs": n, "c_int_only_correct": c, "b_obs_only_correct": b, "psi_hat": psi_hat,
            "psi_conservative": psi_up, "delta_hat": d_hat,
            "delta_conservative": max(0.0, d_hat - 1.2816 * math.sqrt(max(psi_hat - d_hat ** 2, 1e-9) / n))}


# ---------------------------------------------------------------------------- main
def build(pilot_dir=None, outcomes=None, alpha=0.05, power=0.80, sims=3000, seed=0) -> dict:
    scen = []
    for delta in (0.10, 0.15, 0.20, 0.25):
        for psi in (0.25, 0.35, 0.45):
            if psi < delta:
                continue
            n = n_mcnemar(delta, psi, alpha, power)
            scen.append({"delta": delta, "psi": psi, "n_analytic": n,
                         "n_inflated": inflate(n),
                         "mc_power_at_n": round(mc_power(n, 0.5 - delta / 2, 0.5 + delta / 2, psi, alpha, sims, seed), 3)})
    out: dict = {"hypothesis": "H-C paired difference in correct-root accuracy, interventional v4 (+control) vs observational v4",
                 "test": "exact McNemar, two-sided", "alpha": alpha, "power": power,
                 "design_effect": {"icc_prior": 0.10, "reps_hint": 4, "unusable_frac": 0.10},
                 "scenario_grid": scen}
    delta_c, psi_c, basis = 0.15, 0.35, "prior conservative scenario (smallest effect worth detecting: 15 pts)"
    if pilot_dir:
        out["pilot_variance"] = analyse_pilot(pilot_dir)
    if outcomes:
        o = analyse_outcomes(outcomes)
        out["pilot_outcomes"] = o
        if o["delta_conservative"] > 0.05 and o["n_pairs"] >= 20:
            delta_c, psi_c, basis = max(o["delta_conservative"], 0.10), o["psi_conservative"], "pilot outcomes (conservative bounds)"
    n = n_mcnemar(delta_c, max(psi_c, delta_c), alpha, power)
    n_inf = inflate(n)
    reps, total = round_reps(n_inf)
    out["target"] = {"basis": basis, "delta": delta_c, "psi": psi_c, "n_analytic": n,
                     "n_inflated": n_inf, "reps_per_cell": reps, "target_N_treated_runs": total,
                     "null_windows": max(1, round(0.125 * CELLS)) * reps,
                     "mc_power_at_target": round(mc_power(total, 0.5 - delta_c / 2, 0.5 + delta_c / 2, psi_c, alpha, sims, seed), 3)}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot-dir")
    ap.add_argument("--pilot-outcomes")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                  "artifacts", "v4", "live", "power.json"))
    ap.add_argument("--sims", type=int, default=3000)
    a = ap.parse_args(argv)
    outcomes = json.load(open(a.pilot_outcomes)) if a.pilot_outcomes else None
    res = build(a.pilot_dir, outcomes, sims=a.sims)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(res, open(a.out, "w"), indent=1)
    t = res["target"]
    print(f"target N={t['target_N_treated_runs']} treated runs ({t['reps_per_cell']} reps/cell) "
          f"+{t['null_windows']} null windows; MC power {t['mc_power_at_target']}; -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
