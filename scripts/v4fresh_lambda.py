#!/usr/bin/env python3
"""Utility-vs-lambda figure (PNG+SVG) and the break-even-precision note for RE2 (committed results) and the fresh root.

  python scripts/v4fresh_lambda.py --roots RE2=artifacts/v4/test,RE3=artifacts/v4_fresh --out OUT [--note docs/LAMBDA_NOTE.md] [--B 10000]

--roots: comma-separated list of [NAME=]ROOT; ROOT holds per_case/<LABEL>/*.json or <LABEL>/*.json directly (artifacts/v4/test is the RE2 layout).
A root that is missing or has no per-case records is skipped with a note.  EXPLORATORY: U(lambda) = mean(correct - lambda * wrong - kappa * n_do) for every
method with complete results, 95% cluster-bootstrap CI bands (clusters = system x fault_type); circles mark the break-even lambda* (U = 0, i.e. equal to
always-abstain) where it lies inside the plotted range.
Writes OUT/utility_vs_lambda.{png,svg}, OUT/lambda_sweep_<NAME>.csv, OUT/lambda_breakeven_<NAME>.csv and, with --note, the markdown note
(break-even precision p* = lambda / (1 + lambda); the cost ratio itself is NOT estimated).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v4fresh_analyze as A  # noqa: E402

NOTE_LAMBDAS = [0.5, 1.0, 1.5, 2.0, 2.5, 2.75, 3.0, 4.0, 5.0]
STATEMENT = ("The cost ratio lambda is NOT estimated here. The authors must argue the cost ratio from operations data; "
             "no cost estimate is invented in this note.")
HIGHLIGHT = {"v4": ("#0072B2", "-", 2.4), "v4_1": ("#56B4E9", "-", 2.0), "baro": ("#D55E00", "-", 1.8), "V3-OBS": ("#009E73", "-", 1.8),
             "ALWAYS-ABSTAIN": ("k", ":", 1.4)}


def parse_roots(s):
    out = []
    for i, part in enumerate(x.strip() for x in s.split(",") if x.strip()):
        name, _, path = part.partition("=")
        if not path:
            name, path = Path(part).name or f"root{i}", part
        out.append((name, path))
    return out


def sweep_root(path, B, seed, lam, kap):
    d = A.load_root(path)
    ctx = A.Ctx(d, B, seed, lam, kap, 0.025)
    sweep, cross, _ = A.explor_lambda(ctx)
    rows = {}
    for l in d:
        ids = ctx.ref_ids
        if ctx.complete(l):
            rows[l] = A.method_row(l, ctx.rows(l, ids), ctx.boot(ids), lam, kap, len(ids))
    return ctx, sweep, cross, rows


def plot(results, outdir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, len(results), figsize=(6.6 * len(results) + 2.2, 4.8), squeeze=False)
    for ax, (name, ctx, sweep, cross, rows) in zip(axes[0], results):
        methods = list(dict.fromkeys(r["method"] for r in sweep))
        for i, m in enumerate(methods):
            r = [x for x in sweep if x["method"] == m]
            lam = [x["lambda"] for x in r]
            col, ls, lw = HIGHLIGHT.get(m, (f"C{i % 10}", "-", 0.9))
            ax.plot(lam, [x["U"] for x in r], color=col, ls=ls, lw=lw, label=m, alpha=1.0 if m in HIGHLIGHT else 0.55)
            ax.fill_between(lam, [x["ci_lo"] for x in r], [x["ci_hi"] for x in r], color=col, alpha=0.16 if m in HIGHLIGHT else 0.06, lw=0)
            be = rows[m]["break_even_lambda"]
            if m != A.ABST and m not in A.UPPER_BOUND and be == be and A.LAM_GRID[0] <= be <= A.LAM_GRID[-1]:
                ax.plot([be], [0], "o", color=col, ms=5, zorder=5)
                if m in HIGHLIGHT:
                    ax.annotate(f"{m}: lambda*={be:.2f}", (be, 0), textcoords="offset points", xytext=(4, 7 + 9 * list(HIGHLIGHT).index(m)), fontsize=7, color=col)
        for a in (A.FROZEN, A.V41):
            for c in cross:
                if c["method_a"] == a and c["method_b"] == "baro" and c["crossing_lambda"] == c["crossing_lambda"] and A.LAM_GRID[0] <= c["crossing_lambda"] <= A.LAM_GRID[-1]:
                    ax.axvline(c["crossing_lambda"], color=HIGHLIGHT[a][0], ls="--", lw=0.8)
                    ax.text(c["crossing_lambda"], ax.get_ylim()[0], f" U({a})=U(baro) at {c['crossing_lambda']:.2f}", rotation=90, fontsize=6.5, va="bottom",
                            color=HIGHLIGHT[a][0])
        ax.axvline(ctx.lam, color="gray", ls=":", lw=1)
        ax.axhline(0, color="gray", lw=0.6)
        ax.set_xlabel(f"lambda (cost of a wrong answer relative to a correct one; kappa={ctx.kap:g})")
        ax.set_ylabel("mean utility per case")
        ax.set_title(f"EXPLORATORY: {name}  (n={len(ctx.ref_ids)}, {len({A.cluster_of(ctx.meta[c]) for c in ctx.ref_ids})} clusters); bands = 95% cluster bootstrap", fontsize=8)
        ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
    axes[0][-1].legend(fontsize=6.5, frameon=False, loc="center left", bbox_to_anchor=(1.01, 0.5))
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(Path(outdir) / f"utility_vs_lambda.{ext}", dpi=170, bbox_inches="tight")
    plt.close(fig)


def lambda_table(lams=NOTE_LAMBDAS, kap=0.05):
    rows = []
    for l in lams:
        p = l / (1 + l)
        rows.append({"lambda": l, "p_star": p, "wrong_cancels_correct": l, "required_precision": p, "required_precision_one_do": (l + kap) / (1 + l)})
    return rows


def note_md(results, kap, skipped):
    L = ["# LAMBDA NOTE: break-even precision (generated by scripts/v4fresh_lambda.py)", "",
         "Utility per answered case is `correct - lambda * wrong - kappa * n_do`; abstaining scores 0. With no intervention cost (n_do = 0, the offline setting) an answer "
         "has non-negative expected utility exactly when its precision is at least the break-even precision `p* = lambda / (1 + lambda)`. "
         "One wrong answer cancels lambda correct answers.", "",
         "| lambda | p* = lambda/(1+lambda) | one wrong answer cancels this many correct answers | required precision (n_do = 0) | "
         f"required precision if every answer needs one do-intervention (kappa={kap:g}) |", "|---|---|---|---|---|"]
    for r in lambda_table(kap=kap):
        L.append(f"| {r['lambda']:.2f} | {r['p_star']:.3f} | {r['wrong_cancels_correct']:.2f} | {r['required_precision']:.3f} | {r['required_precision_one_do']:.3f} |")
    L += ["", f"Check values: lambda = 2 gives p* = {2 / 3:.3f}; lambda = 2.75 gives p* = {2.75 / 3.75:.3f}.", "", "## " + "Observed precision against p* (DESCRIPTIVE)", ""]
    if results:
        L += ["| dataset | method | answered | precision [95% CI] | p* at lambda=2 | break-even lambda* [95% CI] |", "|---|---|---|---|---|---|"]
        for name, ctx, sweep, cross, rows in results:
            for m in (A.FROZEN, A.V41, "baro", "V3-OBS"):
                if m in rows:
                    r = rows[m]
                    L.append(f"| {name} | {m} | {r['answered']} | {A.cif(r['precision'], r['precision_lo'], r['precision_hi'])} | {2 / 3:.3f} | "
                             f"{A.cif(r['break_even_lambda'], r['break_even_lambda_lo'], r['break_even_lambda_hi'])} |")
        L.append("")
    for s in skipped:
        L.append(f"Note: {s}")
    L += ["", "## Statement", "", STATEMENT, ""]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--roots", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--note", help="write the markdown note (docs/LAMBDA_NOTE.md) to this path")
    ap.add_argument("--B", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--lam", type=float, default=2.0)
    ap.add_argument("--kappa", type=float, default=0.05)
    a = ap.parse_args(argv)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    results, skipped = [], []
    for name, path in parse_roots(a.roots):
        d = A.case_dir_of(path)
        if not d.is_dir() or not any(d.glob("*/*.json")):
            skipped.append(f"dataset {name} skipped: no per-case records at the given root")
            print(f"SKIP {name}: no per-case records")
            continue
        ctx, sweep, cross, rows = sweep_root(path, a.B, a.seed, a.lam, a.kappa)
        results.append((name, ctx, sweep, cross, rows))
        A.wcsv(out / f"lambda_sweep_{name}.csv", sweep)
        A.wcsv(out / f"lambda_breakeven_{name}.csv", [{"method": m, "break_even_lambda": r["break_even_lambda"], "ci_lo": r["break_even_lambda_lo"],
                                                       "ci_hi": r["break_even_lambda_hi"], "flags": r["flags"]} for m, r in rows.items()])
        A.wcsv(out / f"lambda_crossings_paired_{name}.csv", cross)
    if results:
        plot(results, out)
    if a.note:
        Path(a.note).parent.mkdir(parents=True, exist_ok=True)
        Path(a.note).write_text(note_md(results, a.kappa, skipped))
    print(f"datasets plotted: {[r[0] for r in results]}; skipped: {skipped}")


if __name__ == "__main__":
    main()
