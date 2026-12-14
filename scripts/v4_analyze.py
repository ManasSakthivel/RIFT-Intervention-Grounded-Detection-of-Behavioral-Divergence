#!/usr/bin/env python3
"""RIFT v4 analyzer: per-case artifacts of ANY split -> main table, paired comparisons, per-system/per-fault tables, coverage-precision curve.

  python scripts/v4_analyze.py --split dev|calib|test [--B 10000] [--seed 7] [--lam 2] [--kappa 0.05] [--hc-p P]
Reads  test: artifacts/v4/test/<label>/*.json   dev/calib: v4 = artifacts/v4/<split>/<frozen config_id>/per_case, baselines = artifacts/v4/baselines/<label>/<split>
Writes artifacts/v4/analysis/<split>/{main_table.csv, paired.csv, per_system.csv, per_fault.csv, curves.csv, confirmatory.json, report.md, coverage_precision.png}

Definitions (all preregistered, docs/PREREG_V4.md):
  AC@1      = (answered AND predicted_root == true_root) / n            (abstention counts as a miss)
  AC@1-rank = top-1 of the full ranking correct / n                      (ignores abstention; secondary)
  AC@3      = true root in the first 3 of the ranking / n               (single-answer methods: their one entry)
  coverage  = answered / n;  precision = correct / answered;  wrong-answer rate = (answered, wrong) / n
  unsafe rate: n/a offline (no intervention is executed); the wrong-answer rate is the offline proxy that the utility penalises
  U(lam,kappa) = mean( correct - lam * wrong_answered - kappa * n_do ),  break-even lam* = (correct - kappa * sum n_do) / wrong_answered
Cluster bootstrap: clusters = system x fault_type; B resamples of clusters with replacement (ratio estimator: sum over drawn clusters / drawn
case count), fixed seed, percentile 95% CIs.  Paired: both methods on the SAME case set and the SAME resamples.
Bootstrap p (one-sided, diff > 0) = (1 + #{b: diff_b <= 0}) / (B + 1); two-sided = min(1, 2 * min(p_gt, p_lt)).  Holm over each family.
"""
from __future__ import annotations

import argparse, csv, json, sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from v4_common import ALL_LABELS, ART  # noqa: E402

NOT_TESTED = ("ORACLE-ROOT",)          # upper-bound reference, never a comparator
ALPHA_ONE_SIDED = 0.025                # matches the two-sided 95% percentile CI


# ------------------------------------------------------------------------------------------------ loading
def method_dirs(split, root: Path = ART):
    out = {}
    cfg = json.load(open(root / "frozen_config.json"))["config_id"]
    for lab in ALL_LABELS:
        if split == "test":
            d = root / "test" / lab
        elif lab == "v4":
            d = root / split / cfg / "per_case"
            if not d.is_dir():
                d = root / split / f"{cfg}__frozen" / "per_case"
        else:
            d = root / "baselines" / lab / split
        if d.is_dir() and any(d.glob("*.json")):
            out[lab] = d
    return out


def norm(r):
    ranking = r.get("ranking") if r.get("ranking") is not None else r.get("ranked", [])
    ans = bool(r.get("answered"))
    tr = r.get("true_root")
    pred = r.get("predicted_root")
    correct = bool(ans and tr is not None and pred == tr)
    sc = r.get("abstain_score") if r.get("abstain_score") is not None else r.get("score")
    return {"case_id": r["case_id"], "system": r.get("system"), "fault_type": r.get("fault_type"), "answered": ans, "correct": correct,
            "wrong": bool(ans and not correct), "n_do": float(r.get("n_do", 0) or 0), "ranking": ranking, "score": sc,
            "top1_ok": bool(ranking and tr is not None and ranking[0] == tr), "ac3": bool(tr is not None and tr in ranking[:3]),
            "error": r.get("error"), "fci": r.get("fci"), "abstain_reason": r.get("abstain_reason"), "n_services": r.get("n_services"),
            "n_cols": r.get("n_cols")}


def load(dirs):
    return {m: {r["case_id"]: r for r in (norm(json.load(open(f))) for f in sorted(d.glob("*.json")) if f.name != "summary.json")}
            for m, d in dirs.items()}


def cluster_of(r):
    return f"{r['system']}|{r['fault_type']}"


# ------------------------------------------------------------------------------------------------ bootstrap
class Boot:
    def __init__(self, cluster_ids, B, seed):
        keys = sorted(set(cluster_ids))
        self.K = len(keys)
        pos = {k: i for i, k in enumerate(keys)}
        self.keys = keys
        self.ix = np.array([pos[c] for c in cluster_ids])
        self.draw = np.random.default_rng(seed).integers(0, self.K, size=(B, self.K))   # same scheme as scripts/sprint451 Clusters
        self.B = B

    def sums(self, v):
        return np.bincount(self.ix, weights=np.asarray(v, float), minlength=self.K)

    def ratio(self, num, den):
        """point + bootstrap distribution of sum(num)/sum(den) (num/den per-case vectors)."""
        sn, sd = self.sums(num), self.sums(den)
        pt = sn.sum() / sd.sum() if sd.sum() else float("nan")
        dn, dd = sn[self.draw].sum(1), sd[self.draw].sum(1)
        with np.errstate(divide="ignore", invalid="ignore"):
            return pt, np.where(dd > 0, dn / dd, np.nan)

    def mean(self, v):
        return self.ratio(v, np.ones(len(v)))


def ci(dist):
    d = dist[~np.isnan(dist)]
    return [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))] if len(d) else [float("nan")] * 2


def p_values(dist):
    d = dist[~np.isnan(dist)]
    B = len(d)
    p_gt = (1 + np.sum(d <= 0)) / (B + 1)
    p_lt = (1 + np.sum(d >= 0)) / (B + 1)
    return float(p_gt), float(min(1.0, 2 * min(p_gt, p_lt)))


def holm(ps, alpha=None):
    """Holm step-down adjusted p-values (monotone, capped at 1)."""
    m = len(ps)
    order = np.argsort(ps)
    adj = np.empty(m)
    run = 0.0
    for rank, i in enumerate(order):
        run = max(run, (m - rank) * ps[i])
        adj[i] = min(1.0, run)
    return adj.tolist()


# ------------------------------------------------------------------------------------------------ metrics
def vec(rows, field):
    return np.array([float(r[field]) for r in rows])


def utility_vec(rows, lam, kap):
    return np.array([float(r["correct"]) - lam * float(r["wrong"]) - kap * r["n_do"] for r in rows])


def break_even(C, W, N):
    """lam* where U = 0; inf if never wrong; 0 if no net correct."""
    if W <= 0:
        return float("inf") if C - 0.05 * N > 0 else float("nan")
    return max(0.0, (C - 0.05 * N) / W)


def method_metrics(rows, boot, lam, kap, live=False):
    n = len(rows)
    out = {"n": n}
    for name, f in (("ac1", "correct"), ("ac1_rank", "top1_ok"), ("ac3", "ac3"), ("coverage", "answered"), ("wrong_rate", "wrong")):
        pt, dist = boot.mean(vec(rows, f))
        out[name] = pt; out[name + "_ci"] = ci(dist)
    ans = vec(rows, "answered")
    pt, dist = boot.ratio(vec(rows, "correct"), ans)
    out["precision"] = pt; out["precision_ci"] = ci(dist)
    pt, dist = boot.mean(utility_vec(rows, lam, kap))
    out["U"] = pt; out["U_ci"] = ci(dist)
    C, W, N = vec(rows, "correct"), vec(rows, "wrong"), vec(rows, "n_do")
    out["break_even_lambda"] = break_even(C.sum(), W.sum(), N.sum())
    sC, sW, sN = boot.sums(C), boot.sums(W), boot.sums(N)
    bd = np.array([break_even(sC[d].sum(), sW[d].sum(), sN[d].sum()) for d in boot.draw[:2000]])      # 2000 resamples are plenty for a ratio CI
    out["break_even_lambda_ci"] = ci(np.where(np.isfinite(bd), bd, np.nan)) if np.isfinite(bd).any() else [float("nan")] * 2
    out["break_even_inf_frac"] = float(np.mean(~np.isfinite(bd)))
    out["unsafe_rate"] = float(np.mean(vec(rows, "wrong"))) if live else None      # offline: n/a
    out["n_errors"] = int(sum(bool(r["error"]) for r in rows))
    return out


def subset_metrics(rows):
    n = len(rows)
    a = sum(r["answered"] for r in rows); c = sum(r["correct"] for r in rows); w = sum(r["wrong"] for r in rows)
    return {"n": n, "coverage": a / n, "ac1": c / n, "precision": c / a if a else None, "ac1_rank": sum(r["top1_ok"] for r in rows) / n,
            "wrong_rate": w / n}


# ------------------------------------------------------------------------------------------------ curves
def curve(rows, lam, kap):
    """Sweep the abstention score threshold over cases that have a ranking: (threshold, coverage, precision, U)."""
    sc = [(r["score"], r["top1_ok"]) for r in rows if r["ranking"] and r["score"] is not None]
    n = len(rows)
    if len(sc) < 2 or len({s for s, _ in sc}) < 2:
        return None
    sc.sort(key=lambda t: -t[0])
    out, c = [], 0
    for i, (s, ok) in enumerate(sc, 1):
        c += int(ok)
        if i == len(sc) or sc[i][0] != s:
            out.append({"threshold": s, "coverage": i / n, "precision": c / i, "U": (c - lam * (i - c)) / n})
    return out


# ------------------------------------------------------------------------------------------------ main
def analyze(split, B=10000, seed=7, lam=2.0, kap=0.05, live=False, hc_p=None, root=ART, out_dir=None, dirs=None):
    dirs = dirs or method_dirs(split, root)
    if "v4" not in dirs:
        raise SystemExit(f"no v4 artifacts for split {split}")
    data = load(dirs)
    # common case set = cases present for every method that has the full v4 set; clusters from v4's case set
    base_ids = sorted(data["v4"])
    allc = [cluster_of(data["v4"][c]) for c in base_ids]
    out_dir = Path(out_dir) if out_dir else root / "analysis" / split
    out_dir.mkdir(parents=True, exist_ok=True)
    res = {"split": split, "B": B, "seed": seed, "lam": lam, "kappa": kap, "n_clusters": len(set(allc)), "methods": {}, "paired": [], "missing": {}}
    boots = {}

    def boot_for(ids):
        key = tuple(ids)
        if key not in boots:
            boots[key] = Boot([cluster_of(data["v4"][c]) for c in ids], B, seed)
        return boots[key]
    for m, rows in data.items():
        ids = [c for c in base_ids if c in rows]
        res["missing"][m] = len(base_ids) - len(ids)
        if not ids:
            continue
        rl = [rows[c] for c in ids]
        res["methods"][m] = method_metrics(rl, boot_for(ids), lam, kap, live)
    # paired comparisons v4 vs each baseline, on common cases + common resamples
    fam = {"U": [], "ac1": [], "coverage": []}
    for m in data:
        if m == "v4" or m in NOT_TESTED or m not in res["methods"]:
            continue
        ids = [c for c in base_ids if c in data[m]]
        b = boot_for(ids)
        a_rows, b_rows = [data["v4"][c] for c in ids], [data[m][c] for c in ids]
        ent = {"baseline": m, "n": len(ids)}
        for name, fn in (("U", lambda rs: utility_vec(rs, lam, kap)), ("ac1", lambda rs: vec(rs, "correct")), ("coverage", lambda rs: vec(rs, "answered"))):
            d = fn(a_rows) - fn(b_rows)
            pt, dist = b.mean(d)
            pg, p2 = p_values(dist)
            ent[name] = {"diff": pt, "ci": ci(dist), "p_one_sided": pg, "p_two_sided": p2}
        res["paired"].append(ent)
    for name in ("U", "ac1", "coverage"):
        adj = holm([e[name]["p_two_sided"] for e in res["paired"]])
        adj1 = holm([e[name]["p_one_sided"] for e in res["paired"]])
        for e, p, p1 in zip(res["paired"], adj, adj1):
            e[name]["p_holm_two_sided"] = p; e[name]["p_holm_one_sided"] = p1
    # confirmatory block
    conf = {}
    pr = {e["baseline"]: e for e in res["paired"]}
    if "V3-OBS" in pr:
        e = pr["V3-OBS"]
        conf["H-A"] = {"coverage_diff": e["coverage"], "ac1_diff": e["ac1"], "p_one_sided": max(e["coverage"]["p_one_sided"], e["ac1"]["p_one_sided"]),
                       "rule": "intersection-union: both diffs > 0 (p = max of the two one-sided bootstrap p)"}
    if "ALWAYS-ABSTAIN" in pr:
        e = pr["ALWAYS-ABSTAIN"]
        conf["H-B"] = {"U_diff": e["U"], "ci_lower_gt_0": bool(e["U"]["ci"][0] > 0), "p_one_sided": e["U"]["p_one_sided"]}
    stl = {m: (sum("SubgraphTooLargeError" in f"{r['error']}|{r['fci']}|{r['abstain_reason']}" for r in data[m].values())
               if any(r["fci"] is not None or r["abstain_reason"] is not None or r["error"] for r in data[m].values()) else None)
           for m in ("v4", "V3-OBS") if m in data}          # None = the records carry no reason field (older dev artifacts)
    cols = [r["n_cols"] for r in data["v4"].values() if r["n_cols"] is not None]
    svc = [r["n_services"] for r in data["v4"].values() if r["n_services"] is not None]
    conf["subgraph_too_large"] = {"counts": stl, "v4_zero": stl.get("v4") == 0, "n_cols_range": [min(cols), max(cols)] if cols else None,
                                  "n_services_range": [min(svc), max(svc)] if svc else None}
    fam_p = {k: v["p_one_sided"] for k, v in conf.items() if "p_one_sided" in v}
    if hc_p is not None:
        fam_p["H-C"] = float(hc_p)
    if fam_p:
        adj = holm(list(fam_p.values()))
        for (k, _), p in zip(fam_p.items(), adj):
            if k in conf:
                conf[k]["p_holm_one_sided"] = p
            else:
                conf[k] = {"p_one_sided": fam_p[k], "p_holm_one_sided": p}
            conf[k]["reject_at_0.025_holm_one_sided"] = bool(p < ALPHA_ONE_SIDED)
        conf["holm_family"] = list(fam_p)
    res["confirmatory"] = conf
    # per-system / per-fault
    grp = {"system": [], "fault_type": []}
    for m, rows in data.items():
        for g in grp:
            for val in sorted({r[g] for r in rows.values() if r[g]}):
                grp[g].append({"method": m, g: val, **subset_metrics([r for r in rows.values() if r[g] == val])})
    curves = {m: curve(list(rows.values()), lam, kap) for m, rows in data.items()}
    res["curves"] = {m: c for m, c in curves.items() if c}
    write_outputs(res, grp, curves, data, out_dir)
    return res


def fmt(x, nd=3):
    if x is None:
        return "n/a"
    if isinstance(x, float) and x == float("inf"):
        return "inf"
    if isinstance(x, float) and np.isnan(x):
        return "nan"
    return f"{x:.{nd}f}"


def cif(pt, c, nd=3):
    return f"{fmt(pt, nd)} [{fmt(c[0], nd)}, {fmt(c[1], nd)}]"


def write_outputs(res, grp, curves, data, out):
    def wcsv(name, rows):
        if not rows:
            return
        keys = list(rows[0])
        with open(out / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys); w.writeheader(); w.writerows(rows)
    flat = []
    for m, v in res["methods"].items():
        row = {"method": m, "n": v["n"], "missing_vs_v4": res["missing"][m]}
        for k, x in v.items():
            if k.endswith("_ci"):
                row[k + "_lo"], row[k + "_hi"] = x
            elif k != "n":
                row[k] = x
        flat.append(row)
    wcsv("main_table.csv", flat)
    wcsv("paired.csv", [{"baseline": e["baseline"], "n": e["n"], **{f"{k}_{kk if kk != 'ci' else 'ci'}": (vv if kk != "ci" else f"{vv[0]:.4f}..{vv[1]:.4f}")
                         for k in ("U", "ac1", "coverage") for kk, vv in e[k].items()}} for e in res["paired"]])
    wcsv("per_system.csv", grp["system"]); wcsv("per_fault.csv", grp["fault_type"])
    wcsv("curves.csv", [{"method": m, **p} for m, c in curves.items() if c for p in c])
    (out / "confirmatory.json").write_text(json.dumps(res["confirmatory"], indent=1, default=str))
    (out / "results.json").write_text(json.dumps({k: v for k, v in res.items() if k != "curves"}, indent=1, default=str))
    L = [f"# v4 analysis: split `{res['split']}`", "",
         f"B={res['B']} cluster-bootstrap resamples (clusters = system x fault_type, {res['n_clusters']} clusters), seed {res['seed']}, "
         f"lambda={res['lam']:g}, kappa={res['kappa']:g}. 95% percentile CIs. Unsafe rate: n/a (offline); `wrong` = answered and wrong.", "",
         "## Main table", "",
         "| method | n | AC@1 | AC@3 | coverage | precision | wrong rate | U | break-even lambda | AC@1-rank |", "|---|---|---|---|---|---|---|---|---|---|"]
    for m, v in res["methods"].items():
        L.append(f"| {m} | {v['n']} | {cif(v['ac1'], v['ac1_ci'])} | {cif(v['ac3'], v['ac3_ci'])} | {cif(v['coverage'], v['coverage_ci'])} | "
                 f"{cif(v['precision'], v['precision_ci'])} | {cif(v['wrong_rate'], v['wrong_rate_ci'])} | {cif(v['U'], v['U_ci'])} | "
                 f"{cif(v['break_even_lambda'], v['break_even_lambda_ci'], 2)} | {fmt(v['ac1_rank'])} |")
    L += ["", "## Paired comparisons (v4 minus baseline, same cases and resamples; Holm within each metric family)", "",
          "| baseline | n | dU [CI] | p(two) | p Holm | dAC@1 [CI] | p Holm | dCoverage [CI] | p Holm |", "|---|---|---|---|---|---|---|---|---|"]
    for e in res["paired"]:
        L.append(f"| {e['baseline']} | {e['n']} | {cif(e['U']['diff'], e['U']['ci'])} | {fmt(e['U']['p_two_sided'], 4)} | {fmt(e['U']['p_holm_two_sided'], 4)} | "
                 f"{cif(e['ac1']['diff'], e['ac1']['ci'])} | {fmt(e['ac1']['p_holm_two_sided'], 4)} | "
                 f"{cif(e['coverage']['diff'], e['coverage']['ci'])} | {fmt(e['coverage']['p_holm_two_sided'], 4)} |")
    L += ["", "## Confirmatory block", "", "```json", json.dumps(res["confirmatory"], indent=1, default=str), "```", ""]
    for g, title in (("system", "Per system"), ("fault_type", "Per fault type")):
        L += [f"## {title}", "", f"| method | {g} | n | coverage | AC@1 | precision | wrong rate |", "|---|---|---|---|---|---|---|"]
        for r in grp[g]:
            L.append(f"| {r['method']} | {r[g]} | {r['n']} | {fmt(r['coverage'])} | {fmt(r['ac1'])} | {fmt(r['precision'])} | {fmt(r['wrong_rate'])} |")
        L.append("")
    (out / "report.md").write_text("\n".join(L))
    plot(res, curves, out)


def plot(res, curves, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 5))
    mk = "osv^D<>pPhX*+x"
    for i, (m, v) in enumerate(res["methods"].items()):
        if m == "ALWAYS-ABSTAIN" or v["coverage"] == 0 or v["precision"] is None or np.isnan(v["precision"]):
            continue
        c = curves.get(m)
        col = f"C{i % 10}"
        if c:
            ax.plot([p["coverage"] for p in c], [p["precision"] for p in c], "-", color=col, lw=1.2, alpha=0.8)
        ax.scatter([v["coverage"]], [v["precision"]], marker=mk[i % len(mk)], color=col, s=45, label=m, zorder=3)
    be = res["lam"] / (1 + res["lam"])
    ax.axhline(be, ls=":", color="gray")
    ax.text(0.01, be + 0.01, f"break-even precision (lambda={res['lam']:g})", fontsize=7, color="gray")
    ax.set_xlabel("coverage (answered / n)"); ax.set_ylabel("precision when answered (top-1)")
    ax.set_xlim(0, 1.02); ax.set_ylim(0, 1.02); ax.set_title(f"Coverage vs precision, split={res['split']}")
    ax.legend(fontsize=6, ncol=2, loc="lower left")
    fig.tight_layout(); fig.savefig(out / "coverage_precision.png", dpi=150); plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", required=True, choices=["dev", "calib", "test"])
    ap.add_argument("--B", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--lam", type=float, default=2.0)
    ap.add_argument("--kappa", type=float, default=0.05)
    ap.add_argument("--live", action="store_true", help="records come from a live run: report the unsafe rate")
    ap.add_argument("--hc-p", type=float, help="one-sided p of the live H-C test, to include it in the Holm family")
    ap.add_argument("--out-dir")
    a = ap.parse_args(argv)
    r = analyze(a.split, a.B, a.seed, a.lam, a.kappa, a.live, a.hc_p, out_dir=a.out_dir)
    print(json.dumps(r["confirmatory"], indent=1, default=str))


if __name__ == "__main__":
    main()
