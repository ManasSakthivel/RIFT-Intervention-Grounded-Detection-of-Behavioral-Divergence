#!/usr/bin/env python3
"""Figures (PNG+SVG) for the fresh-data analysis.  EXPLORATORY / DESCRIPTIVE; reads the outputs of scripts/v4fresh_analyze.py.

  python scripts/v4fresh_figs.py --root R --analysis OUT --outdir D [--re2-root artifacts/v4/test] [--B 10000]

  risk_coverage.{png,svg}              selective accuracy vs coverage (scored methods; single operating points for the rest)
  abstention_by_system_fault.{png,svg} abstention rate of v4 and v4_1 per system and per fault type
  coverage_precision_datasets.{png,svg} coverage and precision of v4 and v4_1 per dataset (RE2 committed results, RE3 fresh root; a missing root is skipped with a note)
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v4fresh_analyze as A  # noqa: E402

COL = {"v4": "#0072B2", "v4_1": "#56B4E9", "baro (cal. score)": "#D55E00", "baro (raw top-1 score)": "#E69F00", "rcd (cal. score)": "#009E73",
       "microrca (cal. score)": "#999999", "microrca (raw top-1 score)": "#666666", "B0-EARLIEST (cal. score)": "#CC79A7"}


def rcsv(p):
    p = Path(p)
    return list(csv.DictReader(open(p, newline=""))) if p.exists() else []


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def save(fig, outdir, name):
    for ext in ("png", "svg"):
        fig.savefig(Path(outdir) / f"{name}.{ext}", dpi=170, bbox_inches="tight")


def fig_risk_coverage(analysis, outdir, notes):
    import matplotlib.pyplot as plt
    cur = rcsv(Path(analysis) / "exploratory/risk_coverage_curves.csv")
    sing = rcsv(Path(analysis) / "exploratory/single_operating_points.csv")
    if not cur and not sing:
        notes.append("risk_coverage skipped: no curve / operating-point tables in the analysis dir")
        return
    fig, ax = plt.subplots(figsize=(7.4, 4.8))
    scored = list(dict.fromkeys(r["method"] for r in cur))
    for i, m in enumerate(scored):
        r = [x for x in cur if x["method"] == m]
        cv = [num(x["coverage"]) for x in r]
        col = COL.get(m, f"C{i % 10}")
        hl = m in ("v4", "v4_1")
        ax.plot(cv, [num(x["sel_acc"]) for x in r], color=col, lw=2.2 if hl else 1.1, label=m, ls="--" if m == "v4_1" else "-")
        if hl or m.startswith("baro (cal"):
            ax.fill_between(cv, [num(x["ci_lo"]) for x in r], [num(x["ci_hi"]) for x in r], color=col, alpha=0.13, lw=0)
    names = set(scored)
    for r in sing:
        if r["method"] in names or r["method"] == A.ABST or r["method"] in A.UPPER_BOUND or num(r["coverage"]) == 0:
            continue
        ax.scatter([num(r["coverage"])], [num(r["precision"])], marker="x", s=30, color="k", zorder=4)
        ax.annotate(r["method"], (num(r["coverage"]), num(r["precision"])), fontsize=6, xytext=(3, 3), textcoords="offset points")
    ax.set_xlabel("coverage (fraction of cases answered, most confident first)")
    ax.set_ylabel("selective accuracy (top-1 correct among answered)")
    ax.set_ylim(0, 1.03); ax.set_xlim(0, 1.0)
    ax.set_title("EXPLORATORY: risk-coverage; bands = 95% cluster bootstrap (v4, v4_1, baro cal.); x = single operating point", fontsize=8)
    ax.legend(fontsize=6.5, frameon=False, loc="lower left")
    ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
    fig.tight_layout(); save(fig, outdir, "risk_coverage"); plt.close(fig)


def fig_abstention(analysis, outdir, notes):
    import matplotlib.pyplot as plt
    tabs = {"system": rcsv(Path(analysis) / "exploratory/abstention_by_system.csv"), "fault_type": rcsv(Path(analysis) / "exploratory/abstention_by_fault.csv")}
    if not any(tabs.values()):
        notes.append("abstention figure skipped: no abstention tables")
        return
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.0))
    for ax, (g, rows) in zip(axes, tabs.items()):
        vals = sorted({r[g] for r in rows})
        ms = [m for m in (A.FROZEN, A.V41) if any(r["method"] == m for r in rows)]
        w = 0.8 / max(1, len(ms))
        for j, m in enumerate(ms):
            y = [next((num(r["abstention_rate"]) for r in rows if r["method"] == m and r[g] == v), np.nan) for v in vals]
            ax.bar(np.arange(len(vals)) + j * w - 0.4 + w / 2, y, width=w, color=COL[m], label=m)
        ax.set_xticks(range(len(vals))); ax.set_xticklabels(vals, rotation=35, ha="right", fontsize=8)
        ax.set_ylim(0, 1.02); ax.set_ylabel("abstention rate (abstained incl. crashes / n)")
        ax.set_title(f"DESCRIPTIVE: abstention by {g.replace('_', ' ')}", fontsize=9)
        ax.legend(fontsize=7, frameon=False)
        ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
    fig.tight_layout(); save(fig, outdir, "abstention_by_system_fault"); plt.close(fig)


def dataset_rows(path, B, seed, lam, kap):
    d = A.case_dir_of(path)
    if not d.is_dir() or not any(d.glob("*/*.json")):
        return None
    data = A.load_root(path)
    ctx = A.Ctx(data, B, seed, lam, kap, 0.025)
    out = {}
    for m in (A.FROZEN, A.V41):
        if m in data:
            ids = [c for c in ctx.ref_ids if c in data[m]]
            out[m] = A.method_row(m, [data[m][c] for c in ids], ctx.boot(ids), lam, kap, len(ctx.ref_ids))
    return out or None


def fig_datasets(root, re2_root, outdir, B, seed, lam, kap, notes):
    import matplotlib.pyplot as plt
    ds = {}
    for name, p in (("RE2", re2_root), ("RE3", root)):
        r = dataset_rows(p, B, seed, lam, kap) if p else None
        if r is None:
            notes.append(f"dataset {name} skipped: no per-case records for v4 / v4_1 at the given root")
        else:
            ds[name] = r
    if not ds:
        return
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 3.9))
    for ax, key, title in ((axes[0], "coverage", "coverage (answered / n)"), (axes[1], "precision", "precision when answered")):
        ms = [m for m in (A.FROZEN, A.V41) if any(m in r for r in ds.values())]
        w = 0.8 / max(1, len(ms))
        for j, m in enumerate(ms):
            for i, (name, r) in enumerate(ds.items()):
                if m not in r:
                    continue
                x = i + j * w - 0.4 + w / 2
                v, lo, hi = r[m][key], r[m][key + "_lo"], r[m][key + "_hi"]
                if v == v:
                    ax.bar([x], [v], width=w, color=COL[m], label=m if i == 0 or not any(m in rr for rr in list(ds.values())[:i]) else None)
                    if lo == lo and hi == hi:
                        ax.errorbar([x], [v], yerr=[[max(0, v - lo)], [max(0, hi - v)]], color="k", lw=1, capsize=3)
                    ax.text(x, 0.02, f"n_ans={r[m]['answered']}", rotation=90, fontsize=6.5, color="w", va="bottom", ha="center")
        ax.set_xticks(range(len(ds))); ax.set_xticklabels([f"{n}\n(n={next(iter(r.values()))['n']})" for n, r in ds.items()])
        ax.set_ylim(0, 1.25); ax.set_yticks([0, 0.2, 0.4, 0.6, 0.8, 1.0]); ax.set_ylabel(title); ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
        h, l = ax.get_legend_handles_labels()
        ax.legend(dict(zip(l, h)).values(), dict(zip(l, h)).keys(), fontsize=7, frameon=False, loc="upper left", ncol=2)
    axes[1].axhline(lam / (1 + lam), color="gray", ls=":", lw=1)
    axes[1].text(0.02, lam / (1 + lam) + 0.012, f"break-even precision {lam / (1 + lam):.3f} (lambda={lam:g})", fontsize=6.5, color="gray", transform=axes[1].get_yaxis_transform())
    fig.suptitle("DESCRIPTIVE: v4 and v4_1 per dataset; whiskers = 95% cluster bootstrap", fontsize=9)
    fig.tight_layout(); save(fig, outdir, "coverage_precision_datasets"); plt.close(fig)


def main(argv=None):
    import matplotlib
    matplotlib.use("Agg")
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="fresh (RE3) root")
    ap.add_argument("--analysis", required=True, help="output dir of scripts/v4fresh_analyze.py for --root")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--re2-root", default="artifacts/v4/test", help="committed RE2 per-case results (default artifacts/v4/test)")
    ap.add_argument("--B", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--lam", type=float, default=2.0)
    ap.add_argument("--kappa", type=float, default=0.05)
    a = ap.parse_args(argv)
    Path(a.outdir).mkdir(parents=True, exist_ok=True)
    notes = []
    fig_risk_coverage(a.analysis, a.outdir, notes)
    fig_abstention(a.analysis, a.outdir, notes)
    fig_datasets(a.root, a.re2_root, a.outdir, a.B, a.seed, a.lam, a.kappa, notes)
    (Path(a.outdir) / "figs_notes.txt").write_text("\n".join(notes) + ("\n" if notes else ""))
    print("notes:", notes or "none")


if __name__ == "__main__":
    main()
