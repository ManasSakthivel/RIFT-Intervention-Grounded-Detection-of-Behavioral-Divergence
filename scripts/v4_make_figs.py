#!/usr/bin/env python3
"""EXPLORATORY figures from existing artifacts only: risk-coverage curves and utility-vs-lambda (v4 vs BARO vs always-abstain).
Reads artifacts/v4/analysis/test_selective/{risk_coverage_curves,single_operating_points,util_vs_lambda}.csv and analysis/test_extra/paired_vs_baro_breakeven.csv.
Writes PNG+SVG into artifacts/v4/report/figs/ (or $V4_OUT/report/figs).   python scripts/v4_make_figs.py"""
import csv, os, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from v4_common import ART
GEN = Path(os.environ["V4_OUT"]) if os.environ.get("V4_OUT") else ART
OUT = GEN / "report" / "figs"
OUT.mkdir(parents=True, exist_ok=True)
rcsv = lambda p: list(csv.DictReader(open(p, newline="")))
cur = rcsv(GEN / "analysis/test_selective/risk_coverage_curves.csv")
sing = {r["labels"]: r for r in rcsv(GEN / "analysis/test_selective/single_operating_points.csv")}
ul = rcsv(GEN / "analysis/test_selective/util_vs_lambda.csv")
be = {r["baseline"]: r for r in rcsv(GEN / "analysis/test_extra/paired_vs_baro_breakeven.csv")}
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False})
COL = {"v4": "#0072B2", "BARO (cal. score)": "#D55E00", "BARO (raw top-1 score)": "#E69F00", "RCD (cal. score)": "#009E73", "MicroRCA (cal. score)": "#999999",
       "B0-EARLIEST (cal. score)": "#CC79A7"}
fig, ax = plt.subplots(figsize=(7.4, 4.6))
for m in COL:
    r = [x for x in cur if x["method"] == m]
    cv = [float(x["coverage"]) for x in r]
    acc = [float(x["sel_acc"]) for x in r]
    ax.plot(cv, acc, color=COL[m], lw=2.2 if m in ("v4", "BARO (cal. score)") else 1.2, label=m, marker="o" if m == "v4" else None, ms=3)
    if m in ("v4", "BARO (cal. score)"):
        ax.fill_between(cv, [float(x["ci_lo"]) for x in r], [float(x["ci_hi"]) for x in r], color=COL[m], alpha=0.15, lw=0)
for lab, nm, mk in (("V3-OBS", "V3-OBS (one point)", "s"), ("B0-EARLIEST-TOPO", "B0-EARLIEST-TOPO (one point)", "^")):
    s = sing[lab]
    ax.scatter([float(s["coverage"])], [float(s["precision"])], marker=mk, color="k", zorder=5, label=nm)
ax.axvline(72 / 270, color="gray", ls=":", lw=1)
ax.text(72 / 270 + 0.008, 0.05, "v4 coverage 0.267", color="gray", fontsize=8)
ax.set_xlabel("coverage (fraction of the 270 RE2 cases answered, most confident first)")
ax.set_ylabel("selective accuracy (top-1 correct among answered)")
ax.set_ylim(0, 1.03)
ax.set_xlim(0, 1.0)
ax.set_title("EXPLORATORY: risk-coverage on RE2 (n=270); bands = 95% cluster bootstrap for v4 and BARO (cal.)", fontsize=9)
ax.legend(fontsize=7.5, loc="lower right", frameon=False)
fig.tight_layout()
for ext in ("png", "svg"):
    fig.savefig(OUT / f"risk_coverage.{ext}", dpi=170)
plt.close(fig)

fig, ax = plt.subplots(figsize=(7.4, 4.6))
STY = {"v4": ("#0072B2", "-"), "BARO (raw, answers all)": ("#D55E00", "-"), "BARO (cal.)": ("#E69F00", "--"), "V3-OBS": ("#009E73", "-"), "ALWAYS-ABSTAIN": ("k", ":")}
for m, (c, ls) in STY.items():
    r = [x for x in ul if x["method"] == m]
    lam = [float(x["lambda"]) for x in r]
    ax.plot(lam, [float(x["U"]) for x in r], color=c, ls=ls, lw=2 if m in ("v4", "BARO (raw, answers all)") else 1.3, label=m)
    if m in ("v4", "BARO (raw, answers all)"):
        ax.fill_between(lam, [float(x["ci_lo"]) for x in r], [float(x["ci_hi"]) for x in r], color=c, alpha=0.15, lw=0)
ax.axvline(2, color="gray", ls=":", lw=1)
ax.text(2.04, ax.get_ylim()[1] * 0.9, "lambda=2 (H-B)", color="gray", fontsize=8)
b = be["baro"]
ax.axvline(float(b["break_even_lambda"]), color="#D55E00", ls=":", lw=1)
ax.text(float(b["break_even_lambda"]) + 0.04, ax.get_ylim()[0] * 0.6, "v4 = BARO break-even %.2f" % float(b["break_even_lambda"]), color="#D55E00", fontsize=8)
ax.set_xlabel("lambda (cost of a wrong answered root relative to a correct one; kappa=0.05)")
ax.set_ylabel("mean utility per case")
ax.set_title("EXPLORATORY: utility vs lambda on RE2 (n=270); bands = 95% cluster bootstrap", fontsize=9)
ax.legend(fontsize=8, frameon=False)
fig.tight_layout()
for ext in ("png", "svg"):
    fig.savefig(OUT / f"utility_vs_lambda.{ext}", dpi=170)
