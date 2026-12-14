#!/usr/bin/env python3
"""c34 EXPLORATORY re-scoring of existing RE2 per-case artifacts (no method runs). Reuses scripts/v4_analyze.py definitions.
(3) paired v4 vs BARO / BARO_cal utility, lambda sweep, break-even lambda of the difference; (4) common-case (CIRCA-completed) table + method inventory.
Writes artifacts/v4/analysis/test_extra/.   python scripts/v4_extra_analysis.py"""
import csv, os, sys
from pathlib import Path
import numpy as np
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import v4_analyze as A
from v4_common import ART

B, SEED, KAP = 10000, 7, 0.05
OUT = (Path(os.environ["V4_OUT"]) if os.environ.get("V4_OUT") else ART) / "analysis" / "test_extra"  # V4_OUT: reproduce_v4.sh redirect
OUT.mkdir(parents=True, exist_ok=True)
dirs = A.method_dirs("test")
data = A.load(dirs)
v4 = data["v4"]
ids_all = sorted(v4)
LAMS = np.round(np.arange(0, 5.0001, 0.25), 2)
f = A.fmt
cif = A.cif


def wcsv(name, rows):
    with open(OUT / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- (3) paired vs BARO
boot = A.Boot([A.cluster_of(v4[c]) for c in ids_all], B, SEED)
comp = lambda m, k: np.array([float(data[m][c][k]) for c in ids_all])
sweep_rows, be_rows, case_rows = [], [], []
for m in ("baro", "baro_cal"):
    assert set(data[m]) >= set(ids_all)
    dC, dW, dN = comp("v4", "correct") - comp(m, "correct"), comp("v4", "wrong") - comp(m, "wrong"), comp("v4", "n_do") - comp(m, "n_do")
    for lam in LAMS:
        pt, dist = boot.mean(dC - lam * dW - KAP * dN)
        lo, hi = A.ci(dist)
        sweep_rows.append({"baseline": m, "lambda": float(lam), "dU": pt, "ci_lo": lo, "ci_hi": hi})
    sC, sW, sN = boot.sums(dC), boot.sums(dW), boot.sums(dN)
    num, den = sC.sum() - KAP * sN.sum(), sW.sum()
    pt = num / den if den != 0 else float("nan")
    if not (den < 0 and num < 0):
        pt = float("nan")      # no crossing at lambda>0 (v4 not behind at lambda=0, or not fewer wrongs): break-even undefined
    bn, bd = sC[boot.draw].sum(1) - KAP * sN[boot.draw].sum(1), sW[boot.draw].sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        be = np.where(bd != 0, bn / bd, np.nan)
    valid = (bd < 0) & (bn < 0)          # v4 has fewer wrong answers and lower U at lambda=0: genuine crossing at lam*>0
    d0 = float(num / len(ids_all))
    be_rows.append({"baseline": m, "n": len(ids_all), "dC_sum": float(dC.sum()), "dW_sum": float(dW.sum()), "dU_at_lambda0": d0,
                    "break_even_lambda": pt,
                    "ci_lo": float(np.percentile(be[valid], 2.5)) if valid.any() else float("nan"),
                    "ci_hi": float(np.percentile(be[valid], 97.5)) if valid.any() else float("nan"),
                    "frac_resamples_genuine_crossing": float(valid.mean()), "frac_resamples_dW_ge_0": float((bd >= 0).mean()),
                    "frac_resamples_dU0_ge_0": float((bn >= 0).mean())})
    for i, c in enumerate(ids_all):
        case_rows.append({"baseline": m, "case_id": c, "cluster": A.cluster_of(v4[c]), "dC": dC[i], "dW": dW[i]})
wcsv("paired_vs_baro_sweep.csv", sweep_rows)
wcsv("paired_vs_baro_breakeven.csv", be_rows)
wcsv("paired_vs_baro_per_case.csv", case_rows)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(7, 4.5))
for i, m in enumerate(("baro", "baro_cal")):
    r = [x for x in sweep_rows if x["baseline"] == m]
    ax.plot([x["lambda"] for x in r], [x["dU"] for x in r], color="C%d" % i, label="v4 - " + m)
    ax.fill_between([x["lambda"] for x in r], [x["ci_lo"] for x in r], [x["ci_hi"] for x in r], color="C%d" % i, alpha=0.2)
ax.axhline(0, color="k", lw=0.8)
ax.axvline(2, color="gray", ls=":")
ax.set_xlabel("lambda")
ax.set_ylabel("paired mean U difference (v4 - baseline)")
ax.set_title("EXPLORATORY: v4 vs BARO utility, RE2 n=270 (95% cluster-bootstrap)", fontsize=9)
ax.legend()
fig.tight_layout()
fig.savefig(OUT / "paired_vs_baro_lambda.png", dpi=150)

# ---------------------------------------------------------------- (4) common-222
circa_ids = sorted(set(data["circa"]) & set(v4))
cb = A.Boot([A.cluster_of(v4[c]) for c in circa_ids], B, SEED)
common = []
for m, rows in data.items():
    if not all(c in rows for c in circa_ids):
        continue
    mm = A.method_metrics([rows[c] for c in circa_ids], cb, 2.0, KAP)
    r = {"method": m, "n": mm["n"]}
    for k, x in mm.items():
        if k.endswith("_ci"):
            r[k + "_lo"], r[k + "_hi"] = x
        elif k != "n":
            r[k] = x
    common.append(r)
wcsv("common_circa_table.csv", common)
pc = []
for m in data:
    if m in ("v4", "ORACLE-ROOT") or not all(c in data[m] for c in circa_ids):
        continue
    d = A.utility_vec([v4[c] for c in circa_ids], 2.0, KAP) - A.utility_vec([data[m][c] for c in circa_ids], 2.0, KAP)
    pt, dist = cb.mean(d)
    pg, p2 = A.p_values(dist)
    lo, hi = A.ci(dist)
    pc.append({"baseline": m, "n": len(circa_ids), "dU_lam2": pt, "ci_lo": lo, "ci_hi": hi, "p_two_sided": p2})
wcsv("common_circa_paired_U.csv", pc)


def ncases(lab):
    d = ART / "test" / lab
    return sum(1 for p in d.glob("*.json") if p.name != "summary.json") if d.is_dir() else 0


inv_spec = [
    ("v4", ["v4"], "frozen config k10_topo1_wt1_wa0.3_wd0_C0.1, observational on RE2 (no interventions)"),
    ("V3-OBS", ["V3-OBS"], "frozen V3 (tag v3-frozen), observational, first target = single answer"),
    ("V3 strict", [], "ABSENT: no separate V3-strict arm exists in artifacts/v4/test or the prereg"),
    ("BARO", ["baro", "baro_cal"], "RCAEval implementation; raw (answers all) and _cal (abstains)"),
    ("CIRCA", ["circa", "circa_cal"], "RCAEval implementation; PARTIAL (compute limit, Fisher-z singular-matrix errors/timeouts), default config only; _cal degenerate (always abstains)"),
    ("E-Diagnosis", ["e_diagnosis", "e_diagnosis_cal"], "RCAEval implementation; _cal degenerate"),
    ("B0-EARLIEST", ["B0-EARLIEST"], "earliest-onset heuristic"),
    ("B0-EARLIEST-TOPO", ["B0-EARLIEST-TOPO"], "call-graph restricted variant (external knowledge)"),
    ("B0-EARLIEST-ABSTAIN", ["B0-EARLIEST-ABSTAIN"], "calibrated-abstain variant"),
    ("RCD", ["rcd", "rcd_cal"], "RCAEval implementation, default config only (compute limit)"),
    ("MicroRCA", ["microrca", "microrca_cal"], "RE-IMPLEMENTATION (RCAEval ships none), scripts/v4_baseline_run.py"),
    ("Sieve", [], "NOT OBTAINABLE (no runnable public code); not run, no re-implementation"),
    ("ORACLE-ROOT", ["ORACLE-ROOT"], "upper bound, never a comparator"),
    ("ALWAYS-ABSTAIN", ["ALWAYS-ABSTAIN"], "trivial, U = 0"),
]
inv = []
for name, labs, note in inv_spec:
    inv.append({"method": name, "labels": "+".join(labs) or "-",
                "n_completed_of_270": "/".join(str(ncases(l)) for l in labs) if labs else "0",
                "n_of_common": "/".join(str(sum(c in data[l] for c in circa_ids)) for l in labs) if labs else "0", "notes": note})
wcsv("method_inventory.csv", inv)

# ---------------------------------------------------------------- md
L = ["# v4 extra analysis on RE2 test (re-scoring only; no new method runs)", "",
     "B=%d cluster-bootstrap (system x fault_type clusters), seed %d, kappa=%g, 95%% percentile CIs; same Boot class as scripts/v4_analyze.py." % (B, SEED, KAP), "",
     "## (3) Paired v4 vs BARO utility, lambda sweep", "",
     "**Label: EXPLORATORY.** docs/PREREG_V4.md section 3 defines break-even lambda only per method, as (correct - kappa*sum n_do)/wrong_answered, i.e. the lambda at which that "
     "method's own U equals ALWAYS-ABSTAIN (U=0); the confirmatory test H-B is v4 vs ALWAYS-ABSTAIN at lambda=2 only. A per-baseline paired break-even lambda (v4 vs BARO / BARO_cal) and the lambda sweep 0..5 are NOT specified in the prereg.", "",
     "Break-even of the paired difference: lambda* = (dC - kappa dN)/dW with d = v4 minus baseline (sums over the 270 cases); D(lambda) = mean U_v4 - mean U_baro is linear in lambda. "
     "CI = percentile over resamples where the crossing is genuine (v4 has fewer wrong answers and lower U at lambda=0, so lambda*>0); the fraction of such resamples is reported. nan point estimate = no crossing at lambda>=0 (for baro_cal v4 has more corrects AND fewer wrong answers, i.e. it is ahead at every lambda>=0 in point estimate; dU(0) CI includes 0 and dominance is not established in about 85% of resamples).", "",
     "| baseline | dC | dW | dU at lambda=0 | break-even lambda* | 95% CI | frac genuine crossing | frac dW>=0 |", "|---|---|---|---|---|---|---|---|"]
for r in be_rows:
    L.append("| %s | %.0f | %.0f | %s | %s | [%s, %s] | %s | %s |" % (r["baseline"], r["dC_sum"], r["dW_sum"], f(r["dU_at_lambda0"]), f(r["break_even_lambda"], 2),
             f(r["ci_lo"], 2), f(r["ci_hi"], 2), f(r["frac_resamples_genuine_crossing"], 3), f(r["frac_resamples_dW_ge_0"], 3)))
L += ["", "Sweep (dU = v4 - baseline [95% CI]); full grid in paired_vs_baro_sweep.csv; plot paired_vs_baro_lambda.png.", "", "| lambda | v4-baro | v4-baro_cal |", "|---|---|---|"]
for lam in LAMS[::2]:
    g = lambda m: [x for x in sweep_rows if x["baseline"] == m and x["lambda"] == float(lam)][0]
    a, b = g("baro"), g("baro_cal")
    L.append("| %g | %s | %s |" % (lam, cif(a["dU"], [a["ci_lo"], a["ci_hi"]]), cif(b["dU"], [b["ci_lo"], b["ci_hi"]])))
L += ["", "## (4a) Common-case table: the %d cases CIRCA completed (cases in artifacts/v4/test/circa), lambda=2" % len(circa_ids), "",
      "| method | n | AC@1 | AC@3 | coverage | precision | wrong rate | U | break-even lambda |", "|---|---|---|---|---|---|---|---|---|"]
for r in common:
    c = lambda k, nd=3: cif(r[k], [r[k + "_ci_lo"], r[k + "_ci_hi"]], nd)
    L.append("| %s | %d | %s | %s | %s | %s | %s | %s | %s |" % (r["method"], r["n"], c("ac1"), c("ac3"), c("coverage"), c("precision"), c("wrong_rate"), c("U"), cif(r["break_even_lambda"], [r["break_even_lambda_ci_lo"], r["break_even_lambda_ci_hi"]], 2)))
L += ["", "Paired U(lambda=2), v4 minus each method on these cases (exploratory; no multiplicity adjustment):", "", "| baseline | dU [CI] | p two-sided |", "|---|---|---|"]
for r in pc:
    L.append("| %s | %s | %s |" % (r["baseline"], cif(r["dU_lam2"], [r["ci_lo"], r["ci_hi"]]), f(r["p_two_sided"], 4)))
L += ["", "## (4b) Method inventory (RE2; per-case files in artifacts/v4/test/<label>/, excluding summary.json)", "",
      "| method | labels | N completed /270 | N among the 222 common | notes |", "|---|---|---|---|---|"]
for r in inv:
    L.append("| %s | %s | %s | %s | %s |" % (r["method"], r["labels"], r["n_completed_of_270"], r["n_of_common"], r["notes"]))
L += ["", "Note: a per-case file carrying an error field counts as completed (scored as abstention per prereg); CIRCA has files for 222 cases only."]
(OUT / "report.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
