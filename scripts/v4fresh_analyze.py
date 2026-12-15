#!/usr/bin/env python3
"""RIFT v4 FRESH-DATA (RE3) scoring: per-case artifacts -> main table, confirmatory family (P1-P3), exploratory analyses.

  python scripts/v4fresh_analyze.py --root R --out OUT [--B 10000] [--seed 7] [--lam 2] [--kappa 0.05] [--alpha 0.025]

Input layout:  <R>/per_case/<LABEL>/<case_id>.json   (also accepted: <R>/<LABEL>/<case_id>.json, i.e. artifacts/v4/test, the RE2 layout)
Labels: v4 (frozen), v4_1, V3-OBS, ALWAYS-ABSTAIN, baro, baro_cal, microrca(_cal), e_diagnosis(_cal), rcd(_cal), circa(_cal) (+ any other label dir).
Per-case schema: case_id, system, fault_type, true_root, ranking (or ranked), predicted_root, answered, score, correct, unsafe, error;
v4_1 records additionally carry v4_answered, v4_score.

Definitions (identical to scripts/v4_analyze.py, docs/PREREG_V4.md):
  AC@1 = (answered AND predicted_root == true_root) / n   (abstention = miss);  AC@3 = true root in the first 3 of the ranking / n
  coverage = answered / n;  precision = correct / answered;  wrong-answer rate = (answered AND wrong) / n  (= unsafe / n offline)
  U(lam, kappa) = mean(correct - lam * wrong - kappa * n_do);  break-even lambda* = (sum correct - kappa * sum n_do) / sum wrong
  A case whose record carries `error` (crash / timeout) is an ABSTENTION (answered := False, no ranking credit); `completed` = n - crashes.
Cluster bootstrap: clusters = system x fault_type, B resamples of clusters with replacement (ratio estimator), seed 7, percentile 95% CIs.
  Flags: < 6 clusters -> 'CIs unreliable'; a method answering < 10 cases -> 'UNDERPOWERED - do not interpret'.
CONFIRMATORY family (the only three; one-sided; Holm-adjusted across the three; p = (1 + #{boot diff <= 0}) / (B + 1)):
  P1 = U(frozen v4) - U(ALWAYS-ABSTAIN) > 0 at lam=2;  P2 = U(v4_1) - U(ALWAYS-ABSTAIN) > 0;  P3 = coverage(v4_1) - coverage(v4) > 0 (paired by case).
  A confirmatory claim is SUPPORTED only if its Holm-adjusted one-sided p < alpha (0.025, = the two-sided 95% CI level); otherwise FAILED / not supported.
Everything else (paired differences, lambda sweep, risk-coverage / AURC, per-cluster tables, abstention breakdowns) is EXPLORATORY.
"""
from __future__ import annotations

import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")          # <= 2 cores policy
import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

LABEL_ORDER = ["v4", "v4_1", "V3-OBS", "ALWAYS-ABSTAIN", "baro", "baro_cal", "microrca", "microrca_cal", "e_diagnosis", "e_diagnosis_cal",
               "rcd", "rcd_cal", "circa", "circa_cal"]
FROZEN, V41, ABST = "v4", "v4_1", "ALWAYS-ABSTAIN"
UPPER_BOUND = ("ORACLE-ROOT",)            # reference only, never a comparator
LAM_GRID = [round(x, 2) for x in np.arange(0.5, 5.0001, 0.25)]
MIN_CLUSTERS, MIN_ANSWERED = 6, 10
TOL = 1e-12
FLAG_UNDERPOWERED = "UNDERPOWERED - do not interpret"
FLAG_CI = "CIs unreliable"


# ------------------------------------------------------------------------------------------------ loading
def case_dir_of(root):
    root = Path(root)
    return root / "per_case" if (root / "per_case").is_dir() else root


def norm(r):
    ranking = r.get("ranking") if r.get("ranking") is not None else (r.get("ranked") or [])
    crashed = bool(r.get("error"))
    ans = bool(r.get("answered")) and not crashed
    tr, pred = r.get("true_root"), r.get("predicted_root")
    correct = bool(ans and tr is not None and pred == tr)
    sc = r.get("abstain_score") if r.get("abstain_score") is not None else r.get("score")
    sc0 = r.get("scores")[0] if isinstance(r.get("scores"), list) and r.get("scores") else None
    ranking = [] if crashed else list(ranking)
    return {"case_id": r["case_id"], "system": r.get("system"), "fault_type": r.get("fault_type"), "answered": ans, "correct": correct,
            "wrong": bool(ans and not correct), "n_do": float(r.get("n_do", 0) or 0), "ranking": ranking, "score": sc, "score0": sc0,
            "top1_ok": bool(ranking and tr is not None and ranking[0] == tr), "ac3": bool(tr is not None and tr in ranking[:3]),
            "crashed": crashed, "unsafe": (bool(r["unsafe"]) if r.get("unsafe") is not None else None),
            "v4_answered": r.get("v4_answered"), "v4_score": r.get("v4_score")}


def load_root(root):
    d = case_dir_of(root)
    if not d.is_dir():
        raise SystemExit(f"missing per-case directory: {d}")
    data = {}
    for sub in sorted(p for p in d.iterdir() if p.is_dir() and not p.name.startswith("_")):
        fs = [f for f in sorted(sub.glob("*.json")) if f.name != "summary.json"]
        if fs:
            data[sub.name] = {r["case_id"]: r for r in (norm(json.load(open(f))) for f in fs)}
    order = [l for l in LABEL_ORDER if l in data] + sorted(l for l in data if l not in LABEL_ORDER)
    return {l: data[l] for l in order}


def cluster_of(r):
    return f"{r['system']}|{r['fault_type']}"


# ------------------------------------------------------------------------------------------------ bootstrap
class Boot:
    """Cluster bootstrap; same resampling scheme as scripts/v4_analyze.py::Boot."""

    def __init__(self, cluster_ids, B, seed):
        keys = sorted(set(cluster_ids))
        self.K = len(keys)
        self.keys = keys
        pos = {k: i for i, k in enumerate(keys)}
        self.ix = np.array([pos[c] for c in cluster_ids])
        self.draw = np.random.default_rng(seed).integers(0, self.K, size=(B, self.K))
        self.B = B

    def sums(self, v):
        return np.bincount(self.ix, weights=np.asarray(v, float), minlength=self.K)

    def ratio(self, num, den):
        sn, sd = self.sums(num), self.sums(den)
        pt = sn.sum() / sd.sum() if sd.sum() else float("nan")
        dn, dd = sn[self.draw].sum(1), sd[self.draw].sum(1)
        with np.errstate(divide="ignore", invalid="ignore"):
            return pt, np.where(dd > 0, dn / dd, np.nan)

    def mean(self, v):
        return self.ratio(v, np.ones(len(v)))


def ci(dist):
    d = np.asarray(dist, float)
    d = d[np.isfinite(d)]
    return [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))] if len(d) else [float("nan")] * 2


def p_one_sided(dist):
    """one-sided p for H1: diff > 0  =  (1 + #{b: diff_b <= 0}) / (B + 1)."""
    d = np.asarray(dist, float)
    d = d[~np.isnan(d)]
    return float((1 + np.sum(d <= TOL)) / (len(d) + 1))


def holm(ps):
    """Holm step-down adjusted p-values (monotone, capped at 1)."""
    m = len(ps)
    order = np.argsort(ps, kind="stable")
    adj, run = np.empty(m), 0.0
    for rank, i in enumerate(order):
        run = max(run, (m - rank) * ps[i])
        adj[i] = min(1.0, run)
    return adj.tolist()


# ------------------------------------------------------------------------------------------------ metrics
def vec(rows, f):
    return np.array([float(r[f]) for r in rows])


def utility_vec(rows, lam, kap):
    return np.array([float(r["correct"]) - lam * float(r["wrong"]) - kap * r["n_do"] for r in rows])


def break_even(C, W, N, kap=0.05):
    """lambda* with U = 0:  (C - kap*N) / W ;  inf if never wrong and net-positive, nan if never wrong and not net-positive."""
    if W <= 0:
        return float("inf") if C - kap * N > 0 else float("nan")
    return max(0.0, (C - kap * N) / W)


def underpowered(n_answered, label=None):
    return n_answered < MIN_ANSWERED and label != ABST


def method_flags(label, n_answered, n_clusters, partial):
    f = []
    if n_clusters < MIN_CLUSTERS:
        f.append(FLAG_CI + f" (<{MIN_CLUSTERS} clusters)")
    if underpowered(n_answered, label):
        f.append(FLAG_UNDERPOWERED)
    if partial:
        f.append("PARTIAL (incomplete case set)")
    return f


def be_dist(boot, C, W, N, kap):
    sC, sW, sN = boot.sums(C), boot.sums(W), boot.sums(N)
    c, w, n = sC[boot.draw].sum(1), sW[boot.draw].sum(1), sN[boot.draw].sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(w > 0, np.maximum(0.0, (c - kap * n) / w), np.where(c - kap * n > 0, np.inf, np.nan))
    return out


def method_row(label, rows, boot, lam, kap, n_ref):
    n = len(rows)
    C, W, N, A = vec(rows, "correct"), vec(rows, "wrong"), vec(rows, "n_do"), vec(rows, "answered")
    crashed = int(sum(r["crashed"] for r in rows))
    out = {"method": label, "n": n, "n_ref": n_ref, "missing": n_ref - n, "completed": n - crashed, "crashed": crashed,
           "answered": int(A.sum()), "correct": int(C.sum()), "wrong": int(W.sum()),
           "unsafe_field": (int(sum(bool(r["unsafe"]) for r in rows)) if all(r["unsafe"] is not None for r in rows) else None),
           "n_clusters": boot.K}

    def put(name, pt, dist):
        lo, hi = ci(dist)
        out[name], out[name + "_lo"], out[name + "_hi"] = pt, lo, hi
    put("coverage", *boot.mean(A))
    put("precision", *boot.ratio(C, A))
    put("wrong_rate", *boot.mean(W))
    put("ac1", *boot.mean(C))
    put("ac3", *boot.mean(vec(rows, "ac3")))
    put("ac1_rank", *boot.mean(vec(rows, "top1_ok")))
    put("U", *boot.mean(utility_vec(rows, lam, kap)))
    bd = be_dist(boot, C, W, N, kap)
    out["break_even_lambda"] = break_even(C.sum(), W.sum(), N.sum(), kap)
    fin = bd[np.isfinite(bd)]
    out["break_even_lambda_lo"], out["break_even_lambda_hi"] = ci(fin)
    out["break_even_inf_frac"] = float(np.mean(np.isposinf(bd)))
    flags = method_flags(label, out["answered"], boot.K, n < n_ref)
    out["flags"] = "; ".join(flags)
    out["underpowered"] = underpowered(out["answered"], label)
    out["ci_unreliable"] = boot.K < MIN_CLUSTERS
    out["complete"] = n == n_ref
    return out


# ------------------------------------------------------------------------------------------------ analysis driver
class Ctx:
    def __init__(self, data, B, seed, lam, kap, alpha):
        self.data, self.B, self.seed, self.lam, self.kap, self.alpha = data, B, seed, lam, kap, alpha
        self.ref = FROZEN if FROZEN in data else next(iter(data))
        self.ref_ids = sorted(data[self.ref])
        self.meta = {}
        for rows in data.values():
            for c, r in rows.items():
                self.meta.setdefault(c, r)
        self._boots = {}

    def boot(self, ids):
        key = tuple(ids)
        if key not in self._boots:
            self._boots[key] = Boot([cluster_of(self.meta[c]) for c in ids], self.B, self.seed)
        return self._boots[key]

    def ids_of(self, *labels):
        ids = [c for c in self.ref_ids if all(c in self.data[l] for l in labels if l in self.data)]
        return ids

    def rows(self, label, ids):
        return [self.data[label][c] for c in ids]

    def complete(self, label):
        return label in self.data and all(c in self.data[label] for c in self.ref_ids)


def paired(ctx, a, b, ids, kind):
    """paired a - b on ids for kind in U / coverage / ac1: (pt, dist)."""
    ra, rb = ctx.rows(a, ids), ctx.rows(b, ids)
    fn = {"U": lambda rs: utility_vec(rs, ctx.lam, ctx.kap), "coverage": lambda rs: vec(rs, "answered"), "ac1": lambda rs: vec(rs, "correct")}[kind]
    return ctx.boot(ids).mean(fn(ra) - fn(rb))


def abstain_u_vec(ctx, ids):
    if ABST in ctx.data and all(c in ctx.data[ABST] for c in ids):
        return utility_vec(ctx.rows(ABST, ids), ctx.lam, ctx.kap), False
    return np.zeros(len(ids)), True


def confirmatory(ctx):
    d, lam, kap = ctx.data, ctx.lam, ctx.kap
    res = {}

    def entry(pid, hyp, a, b_desc, ids, vec_diff, labels, extra=None):
        boot = ctx.boot(ids)
        pt, dist = boot.mean(vec_diff)
        e = {"id": pid, "hypothesis": hyp, "evaluable": True, "n": len(ids), "n_clusters": boot.K, "effect": pt, "effect_ci": ci(dist),
             "p_one_sided": p_one_sided(dist), "effect_name": b_desc}
        flags = []
        if boot.K < MIN_CLUSTERS:
            flags.append(FLAG_CI)
        for l in labels:
            na = int(sum(r["answered"] for r in ctx.rows(l, ids)))
            e.setdefault("answered", {})[l] = na
            if underpowered(na, l):
                flags.append(f"{l}: {FLAG_UNDERPOWERED}")
        e["flags"] = flags
        e.update(extra or {})
        return e

    if FROZEN in d:
        ids = ctx.ids_of(FROZEN)
        av, synth = abstain_u_vec(ctx, ids)
        res["P1"] = entry("P1", f"U(v4) > U(ALWAYS-ABSTAIN) at lambda={lam:g}", FROZEN, f"U_v4 - U_abstain (lambda={lam:g}, kappa={kap:g})", ids,
                          utility_vec(ctx.rows(FROZEN, ids), lam, kap) - av, [FROZEN],
                          {"abstain_reference": "synthetic zero-utility (no ALWAYS-ABSTAIN records)" if synth else "ALWAYS-ABSTAIN per-case records"})
    else:
        res["P1"] = {"id": "P1", "evaluable": False, "reason": "no frozen v4 records"}
    if V41 in d:
        ids = ctx.ids_of(V41)
        av, synth = abstain_u_vec(ctx, ids)
        res["P2"] = entry("P2", f"U(v4_1) > U(ALWAYS-ABSTAIN) at lambda={lam:g}", V41, f"U_v4_1 - U_abstain (lambda={lam:g}, kappa={kap:g})", ids,
                          utility_vec(ctx.rows(V41, ids), lam, kap) - av, [V41],
                          {"abstain_reference": "synthetic zero-utility (no ALWAYS-ABSTAIN records)" if synth else "ALWAYS-ABSTAIN per-case records"})
    else:
        res["P2"] = {"id": "P2", "evaluable": False, "reason": "no v4_1 records"}
    if V41 in d and FROZEN in d:
        ids = ctx.ids_of(V41, FROZEN)
        res["P3"] = entry("P3", "coverage(v4_1) > coverage(v4), paired by case", V41, "coverage_v4_1 - coverage_v4", ids,
                          vec(ctx.rows(V41, ids), "answered") - vec(ctx.rows(FROZEN, ids), "answered"), [V41, FROZEN])
    else:
        res["P3"] = {"id": "P3", "evaluable": False, "reason": "needs both v4 and v4_1 records"}
    ps = [res[k]["p_one_sided"] if res[k]["evaluable"] else 1.0 for k in ("P1", "P2", "P3")]
    adj = holm(ps)
    for k, a in zip(("P1", "P2", "P3"), adj):
        e = res[k]
        e["p_holm_one_sided"] = a
        if not e["evaluable"]:
            e["verdict"] = "NOT EVALUABLE"
        else:
            e["verdict"] = "SUPPORTED" if a < ctx.alpha else "FAILED / not supported"
            if e["flags"]:
                e["verdict"] += " [flagged: " + "; ".join(e["flags"]) + "]"
    res["_meta"] = {"family": ["P1", "P2", "P3"], "one_sided": True, "adjustment": "Holm over the three (non-evaluable tests enter with p=1)",
                    "alpha_one_sided": ctx.alpha, "B": ctx.B, "seed": ctx.seed, "lambda": lam, "kappa": kap,
                    "p_definition": "(1 + #{bootstrap diff <= 0}) / (B + 1)"}
    return res


# ---- exploratory: paired differences ---------------------------------------------------------------------------------------------------------
def explor_paired(ctx):
    rows = []
    for a in (FROZEN, V41):
        if a not in ctx.data:
            continue
        for b in ctx.data:
            if b == a or b in UPPER_BOUND or b == ABST:
                continue
            ids = ctx.ids_of(a, b)
            if not ids:
                continue
            na = int(sum(r["answered"] for r in ctx.rows(a, ids))); nb = int(sum(r["answered"] for r in ctx.rows(b, ids)))
            for kind in ("U", "coverage", "ac1"):
                pt, dist = paired(ctx, a, b, ids, kind)
                lo, hi = ci(dist)
                fl = []
                if ctx.boot(ids).K < MIN_CLUSTERS:
                    fl.append(FLAG_CI)
                if underpowered(na, a) or underpowered(nb, b):
                    fl.append(FLAG_UNDERPOWERED)
                if len(ids) < len(ctx.ref_ids):
                    fl.append("PARTIAL (common cases only)")
                rows.append({"method_a": a, "method_b": b, "metric": kind + (f"@lambda={ctx.lam:g}" if kind == "U" else ""), "n_common": len(ids),
                             "answered_a": na, "answered_b": nb, "diff_a_minus_b": pt, "ci_lo": lo, "ci_hi": hi, "flags": "; ".join(fl)})
    return rows


# ---- exploratory: lambda sweep -----------------------------------------------------------------------------------------------------------------
def util_dist_grid(boot, C, W, N, lams, kap):
    sC, sW, sN = boot.sums(C), boot.sums(W), boot.sums(N)
    c, w, n = sC[boot.draw].sum(1), sW[boot.draw].sum(1), sN[boot.draw].sum(1)
    nn = np.bincount(boot.ix, minlength=boot.K)[boot.draw].sum(1)
    pt = np.array([(C.sum() - l * W.sum() - kap * N.sum()) / len(C) for l in lams])
    dist = np.stack([(c - l * w - kap * n) / nn for l in lams], 1)
    return pt, dist


def explor_lambda(ctx):
    sweep, cross, psweep = [], [], []
    complete = [l for l in ctx.data if ctx.complete(l)]
    ids = ctx.ref_ids
    boot = ctx.boot(ids)
    for l in complete:
        rs = ctx.rows(l, ids)
        C, W, N = vec(rs, "correct"), vec(rs, "wrong"), vec(rs, "n_do")
        pt, dist = util_dist_grid(boot, C, W, N, LAM_GRID, ctx.kap)
        for j, lam in enumerate(LAM_GRID):
            lo, hi = ci(dist[:, j])
            sweep.append({"method": l, "lambda": lam, "U": float(pt[j]), "ci_lo": lo, "ci_hi": hi, "n": len(ids),
                          "flags": "; ".join(method_flags(l, int(vec(rs, "answered").sum()), boot.K, False))})
    for a in (FROZEN, V41):
        if a not in complete:
            continue
        ra = ctx.rows(a, ids)
        Ca, Wa, Na = vec(ra, "correct"), vec(ra, "wrong"), vec(ra, "n_do")
        for b in complete:
            if b == a or b == ABST or b in UPPER_BOUND:
                continue
            rb = ctx.rows(b, ids)
            Cb, Wb, Nb = vec(rb, "correct"), vec(rb, "wrong"), vec(rb, "n_do")
            pt, dist = util_dist_grid(boot, Ca - Cb, Wa - Wb, Na - Nb, LAM_GRID, ctx.kap)
            for j, lam in enumerate(LAM_GRID):
                lo, hi = ci(dist[:, j])
                psweep.append({"method_a": a, "method_b": b, "lambda": lam, "diff_a_minus_b": float(pt[j]), "ci_lo": lo, "ci_hi": hi})
            # crossing: U_a(l) = U_b(l)  <=>  l = ((Ca-Cb) - kap (Na-Nb)) / (Wa-Wb)
            sC, sW, sN = boot.sums(Ca - Cb), boot.sums(Wa - Wb), boot.sums(Na - Nb)
            c, w, n = sC[boot.draw].sum(1), sW[boot.draw].sum(1), sN[boot.draw].sum(1)
            dw = (Wa - Wb).sum()
            with np.errstate(divide="ignore", invalid="ignore"):
                xs = np.where(np.abs(w) > 0, (c - ctx.kap * n) / w, np.nan)
            x = ((Ca - Cb).sum() - ctx.kap * (Na - Nb).sum()) / dw if dw != 0 else float("nan")
            lo, hi = ci(xs)
            cross.append({"method_a": a, "method_b": b, "crossing_lambda": x, "ci_lo": lo, "ci_hi": hi,
                          "boot_undefined_frac": float(np.mean(~np.isfinite(xs))),
                          "U_a_minus_U_b_slope_sign": ("positive (A gains as lambda grows)" if dw < 0 else "negative (A loses as lambda grows)" if dw > 0 else "zero"),
                          "note": "no crossing (equal wrong-answer counts)" if dw == 0 else ("crossing outside lambda >= 0" if x < 0 else "")})
    return sweep, cross, psweep


# ---- exploratory: selective prediction ----------------------------------------------------------------------------------------------------------
COV_GRID = [round(x, 2) for x in np.arange(0.05, 1.0001, 0.05)]


def scored_methods(ctx):
    """name -> (err vec, score vec, note) for complete methods with >= 2 distinct usable scores."""
    d, ids = ctx.data, ctx.ref_ids
    out, notes = {}, {}

    def add(name, rank_lab, score_fn, note):
        err = np.array([0.0 if d[rank_lab][c]["top1_ok"] else 1.0 for c in ids])
        sc = np.array([(-np.inf if (s := score_fn(c)) is None else float(s)) for c in ids])
        if len({x for x in sc if np.isfinite(x)}) >= 2:
            out[name] = (err, sc, note)
        else:
            notes[name] = "no usable score (fewer than 2 distinct values): single operating point only"
    for lab in d:
        if not ctx.complete(lab) or lab in UPPER_BOUND or lab == ABST or lab.endswith("-ABSTAIN"):
            continue
        if lab in (FROZEN, V41):
            add(lab, lab, lambda c, l=lab: d[l][c]["score"], f"{lab} own abstain score")
            continue
        if lab.endswith("_cal"):
            if lab[:-4] in d:
                continue
            add(lab, lab, lambda c, l=lab: d[l][c]["score"], "own abstain score")
            continue
        cal = lab + "_cal" if lab + "_cal" in d else (lab + "-ABSTAIN" if lab + "-ABSTAIN" in d else None)
        if cal and ctx.complete(cal):
            same = sum(d[lab][c]["ranking"] == d[cal][c]["ranking"] for c in ids)
            add(f"{lab} (cal. score)", lab, lambda c, k=cal: d[k][c]["score"], f"abstain score of {cal} on the {lab} ranking (rankings equal on {same}/{len(ids)})")
        if any(d[lab][c]["score0"] is not None for c in ids):
            add(f"{lab} (raw top-1 score)", lab, lambda c, l=lab: d[l][c]["score0"], "method's own raw top-1 service score, uncalibrated")
    return out, notes


def explor_selective(ctx):
    ids, n = ctx.ref_ids, len(ctx.ref_ids)
    sm, notes = scored_methods(ctx)
    names = list(sm)
    refs = {}
    for a in (FROZEN, V41):
        if a in ctx.data and ctx.complete(a):
            cov = sum(ctx.data[a][c]["answered"] for c in ids) / n
            if cov > 0:
                refs[a] = cov
    res = {"tables": [], "curves": [], "paired": [], "single": [], "notes": notes, "matched_coverage": refs, "scored": names}
    boot = ctx.boot(ids)
    if names:
        ERR = np.array([sm[m][0] for m in names]); SC = np.array([sm[m][1] for m in names])
        tie = np.random.default_rng(ctx.seed + 1).random(n)
        cl_idx = [np.where(boot.ix == k)[0] for k in range(boot.K)]
        rl = list(refs)

        def stats(idx):
            nb = len(idx)
            kst = [max(1, int(round(refs[r] * nb))) for r in rl]
            kg = np.array([max(1, int(round(g * nb))) for g in COV_GRID])
            out = np.empty((len(names), 1 + 2 * len(rl) + len(COV_GRID)))
            for i in range(len(names)):
                o = np.lexsort((tie[idx], -SC[i][idx]))
                risk = np.cumsum(ERR[i][idx][o]) / np.arange(1, nb + 1)
                out[i, 0] = risk.mean()
                for j, k in enumerate(kst):
                    out[i, 1 + 2 * j] = 1.0 - risk[k - 1]
                    out[i, 2 + 2 * j] = risk[:k].mean()
                out[i, 1 + 2 * len(rl):] = 1.0 - risk[kg - 1]
            return out
        pt = stats(np.arange(n))
        dist = np.empty((ctx.B, len(names), pt.shape[1]))
        for b in range(ctx.B):
            dist[b] = stats(np.concatenate([cl_idx[k] for k in boot.draw[b]]))
        for i, m in enumerate(names):
            r = {"method": m, "n": n, "n_scored": int(np.isfinite(SC[i]).sum()), "distinct_scores": len({x for x in SC[i] if np.isfinite(x)}), "note": sm[m][2]}
            lo, hi = ci(dist[:, i, 0]); r["AURC"], r["AURC_lo"], r["AURC_hi"] = pt[i, 0], lo, hi
            for j, rr in enumerate(rl):
                for off, key in ((1, "sel_acc_at_cov_" + rr), (2, "AURC_le_cov_" + rr)):
                    lo, hi = ci(dist[:, i, off + 2 * j]); r[key], r[key + "_lo"], r[key + "_hi"] = pt[i, off + 2 * j], lo, hi
            res["tables"].append(r)
            for g, cv in enumerate(COV_GRID):
                c = 1 + 2 * len(rl) + g
                lo, hi = ci(dist[:, i, c])
                res["curves"].append({"method": m, "coverage": cv, "sel_acc": pt[i, c], "ci_lo": lo, "ci_hi": hi})
        for a in (FROZEN, V41):
            if a not in names:
                continue
            ia = names.index(a)
            for m in names:
                if m == a:
                    continue
                im = names.index(m)
                r = {"method_a": a, "method_b": m}
                cols = [("AURC", 0)] + [(k + rr, 1 + 2 * j + o) for j, rr in enumerate(rl) for k, o in (("sel_acc_at_cov_", 0), ("AURC_le_cov_", 1))]
                for key, c in cols:
                    dd = dist[:, ia, c] - dist[:, im, c]
                    lo, hi = ci(dd)
                    r[key + "_diff"], r[key + "_lo"], r[key + "_hi"] = pt[ia, c] - pt[im, c], lo, hi
                res["paired"].append(r)
    for l, rows in ctx.data.items():
        rs = [rows[c] for c in ctx.ref_ids if c in rows]
        if not rs:
            continue
        b = ctx.boot([c for c in ctx.ref_ids if c in rows])
        A, C = vec(rs, "answered"), vec(rs, "correct")
        pa, da = b.ratio(A, np.ones(len(rs))); pp, dp = b.ratio(C, A); pc, dc = b.ratio(C, np.ones(len(rs)))
        res["single"].append({"method": l, "n": len(rs), "answered": int(A.sum()), "correct": int(C.sum()), "coverage": pa, "coverage_lo": ci(da)[0],
                              "coverage_hi": ci(da)[1], "precision": pp, "precision_lo": ci(dp)[0], "precision_hi": ci(dp)[1], "ac1": pc,
                              "flags": "; ".join(method_flags(l, int(A.sum()), b.K, len(rs) < len(ctx.ref_ids)))})
    return res


# ---- exploratory / descriptive: per-cluster and abstention tables ---------------------------------------------------------------------------
def per_cluster_tables(ctx):
    rows = []
    for a in (FROZEN, V41):
        if a not in ctx.data:
            continue
        cl = sorted({cluster_of(r) for r in ctx.data[a].values()})
        for c in cl:
            rs = [r for r in ctx.data[a].values() if cluster_of(r) == c]
            an = sum(r["answered"] for r in rs); co = sum(r["correct"] for r in rs)
            s, f = c.split("|", 1)
            rows.append({"method": a, "system": s, "fault_type": f, "n": len(rs), "answered": an, "coverage": an / len(rs), "correct": co,
                         "precision": (co / an if an else None), "wrong": sum(r["wrong"] for r in rs), "crashed": sum(r["crashed"] for r in rs)})
    return rows


def abstention_tables(ctx):
    out = {"system": [], "fault_type": []}
    for l, rows in ctx.data.items():
        if l in UPPER_BOUND:
            continue
        for g in out:
            for v in sorted({r[g] for r in rows.values() if r[g]}):
                rs = [r for r in rows.values() if r[g] == v]
                an = sum(r["answered"] for r in rs)
                out[g].append({"method": l, g: v, "n": len(rs), "answered": an, "abstained": len(rs) - an, "abstained_by_crash": sum(r["crashed"] for r in rs),
                               "coverage": an / len(rs), "abstention_rate": 1 - an / len(rs)})
    return out


def integrity(ctx):
    d, out = ctx.data, {}
    if V41 in d and FROZEN in d:
        both = [c for c in d[V41] if c in d[FROZEN]]
        ma = sum(1 for c in both if d[V41][c]["v4_answered"] is not None and bool(d[V41][c]["v4_answered"]) != d[FROZEN][c]["answered"])
        ms = sum(1 for c in both if d[V41][c]["v4_score"] is not None and d[FROZEN][c]["score"] is not None
                 and abs(float(d[V41][c]["v4_score"]) - float(d[FROZEN][c]["score"])) > 1e-9)
        out["v4_1_vs_v4"] = {"common_cases": len(both), "v4_answered_mismatch": ma, "v4_score_mismatch": ms,
                             "v4_1_records_with_v4_answered": sum(d[V41][c]["v4_answered"] is not None for c in both)}
    out["case_set"] = {l: {"n": len(rows), "not_in_reference": sum(c not in ctx.data[ctx.ref] for c in rows),
                           "missing_vs_reference": sum(c not in rows for c in ctx.ref_ids)} for l, rows in d.items()}
    out["unsafe_field_vs_wrong_mismatch"] = {l: sum(1 for r in rows.values() if r["unsafe"] is not None and r["unsafe"] != r["wrong"]) for l, rows in d.items()}
    return out


# ------------------------------------------------------------------------------------------------ io
def fmtnum(x):
    if isinstance(x, (float, np.floating)):
        if np.isnan(x):
            return "nan"
        if np.isposinf(x):
            return "inf"
        if np.isneginf(x):
            return "-inf"
        return repr(float(x))
    return "" if x is None else x


def wcsv(path, rows):
    rows = list(rows)
    if not rows:
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: fmtnum(r.get(k)) for k in keys})


def f3(x):
    if x is None:
        return "n/a"
    if isinstance(x, float) and np.isposinf(x):
        return "inf"
    if isinstance(x, float) and np.isnan(x):
        return "nan"
    return f"{x:.3f}"


def pf(p):
    return "n/a" if p is None else ("<0.001" if p < 0.001 else f"{p:.3f}")


def cif(pt, lo, hi):
    return f"{f3(pt)} [{f3(lo)}, {f3(hi)}]"


def conf_md(conf, ctx_meta):
    L = ["# CONFIRMATORY family (PREREGISTERED: the only three tests)", "",
         f"One-sided; cluster bootstrap B={ctx_meta['B']}, seed {ctx_meta['seed']}; Holm-adjusted across the three; supported only if Holm-adjusted p < {ctx_meta['alpha']:.3f}; "
         "p = (1 + #{bootstrap diff <= 0}) / (B + 1).", "",
         "| test | hypothesis | n | clusters | effect [95% CI] | one-sided p | Holm p | verdict |", "|---|---|---|---|---|---|---|---|"]
    for k in ("P1", "P2", "P3"):
        e = conf[k]
        if not e["evaluable"]:
            L.append(f"| {k} | - | - | - | - | - | {pf(e['p_holm_one_sided'])} | NOT EVALUABLE ({e['reason']}) |")
        else:
            L.append(f"| {k} | {e['hypothesis']} | {e['n']} | {e['n_clusters']} | {cif(e['effect'], *e['effect_ci'])} | {pf(e['p_one_sided'])} | "
                     f"{pf(e['p_holm_one_sided'])} | {e['verdict']} |")
    return "\n".join(L) + "\n"


def analyze(root, out, B=10000, seed=7, lam=2.0, kap=0.05, alpha=0.025):
    data = load_root(root)
    if not data:
        raise SystemExit(f"no per-case records under {case_dir_of(root)}")
    ctx = Ctx(data, B, seed, lam, kap, alpha)
    out = Path(out); ex = out / "exploratory"
    ex.mkdir(parents=True, exist_ok=True)
    # main table
    main = []
    for l, rows in data.items():
        ids = [c for c in ctx.ref_ids if c in rows]
        if ids:
            main.append(method_row(l, [rows[c] for c in ids], ctx.boot(ids), lam, kap, len(ctx.ref_ids)))
    wcsv(out / "main_table.csv", main)
    # confirmatory
    conf = confirmatory(ctx)
    (out / "confirmatory.json").write_text(json.dumps(conf, indent=1, default=fmtnum, sort_keys=True) + "\n")
    wcsv(out / "confirmatory.csv", [{"test": k, **{kk: (vv if not isinstance(vv, (list, dict)) else json.dumps(vv, default=fmtnum)) for kk, vv in conf[k].items()}}
                                    for k in ("P1", "P2", "P3")])
    (out / "confirmatory.md").write_text(conf_md(conf, {"B": B, "seed": seed, "alpha": alpha}))
    # exploratory
    wcsv(ex / "paired_differences.csv", explor_paired(ctx))
    sweep, cross, psweep = explor_lambda(ctx)
    wcsv(ex / "lambda_sweep.csv", sweep); wcsv(ex / "lambda_crossings_paired.csv", cross); wcsv(ex / "lambda_paired_sweep.csv", psweep)
    sel = explor_selective(ctx)
    wcsv(ex / "selective_table.csv", sel["tables"]); wcsv(ex / "risk_coverage_curves.csv", sel["curves"])
    wcsv(ex / "selective_paired.csv", sel["paired"]); wcsv(ex / "single_operating_points.csv", sel["single"])
    wcsv(ex / "per_cluster.csv", per_cluster_tables(ctx))
    ab = abstention_tables(ctx)
    wcsv(ex / "abstention_by_system.csv", ab["system"]); wcsv(ex / "abstention_by_fault.csv", ab["fault_type"])
    meta = {"B": B, "seed": seed, "lambda": lam, "kappa": kap, "alpha_one_sided": alpha, "reference_label": ctx.ref, "n_reference_cases": len(ctx.ref_ids),
            "n_clusters": len(set(cluster_of(ctx.meta[c]) for c in ctx.ref_ids)), "labels": list(data),
            "ci_unreliable": len(set(cluster_of(ctx.meta[c]) for c in ctx.ref_ids)) < MIN_CLUSTERS,
            "selective": {"matched_coverage": sel["matched_coverage"], "scored_methods": sel["scored"], "notes": sel["notes"]},
            "integrity": integrity(ctx), "lambda_grid": LAM_GRID,
            "min_answered_for_interpretation": MIN_ANSWERED, "min_clusters_for_cis": MIN_CLUSTERS}
    (out / "results.json").write_text(json.dumps(meta, indent=1, default=fmtnum, sort_keys=True) + "\n")
    L = [f"# v4 fresh-data analysis ({len(ctx.ref_ids)} reference cases, {meta['n_clusters']} clusters)", "", conf_md(conf, {"B": B, "seed": seed, "alpha": alpha}),
         "# Main table (DESCRIPTIVE; 95% cluster-bootstrap CIs)", "",
         "| method | n | completed | coverage | precision | wrong rate | AC@1 | AC@3 | U(lambda=%g) | break-even lambda | flags |" % lam, "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in main:
        L.append(f"| {r['method']} | {r['n']} | {r['completed']} | {cif(r['coverage'], r['coverage_lo'], r['coverage_hi'])} | {cif(r['precision'], r['precision_lo'], r['precision_hi'])} | "
                 f"{cif(r['wrong_rate'], r['wrong_rate_lo'], r['wrong_rate_hi'])} | {cif(r['ac1'], r['ac1_lo'], r['ac1_hi'])} | {cif(r['ac3'], r['ac3_lo'], r['ac3_hi'])} | "
                 f"{cif(r['U'], r['U_lo'], r['U_hi'])} | {cif(r['break_even_lambda'], r['break_even_lambda_lo'], r['break_even_lambda_hi'])} | {r['flags']} |")
    (out / "report.md").write_text("\n".join(L) + "\n")
    return {"main": main, "confirmatory": conf, "meta": meta}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", required=True, help="dir with per_case/<LABEL>/<case>.json (or <LABEL>/<case>.json directly)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--B", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--lam", type=float, default=2.0)
    ap.add_argument("--kappa", type=float, default=0.05)
    ap.add_argument("--alpha", type=float, default=0.025, help="one-sided level for the Holm-adjusted confirmatory decision")
    a = ap.parse_args(argv)
    r = analyze(a.root, a.out, a.B, a.seed, a.lam, a.kappa, a.alpha)
    print((Path(a.out) / "confirmatory.md").read_text())
    for m in r["main"]:
        print(f"{m['method']:20s} n={m['n']:4d} completed={m['completed']:4d} cov={f3(m['coverage'])} prec={f3(m['precision'])} U={f3(m['U'])} {m['flags']}")


if __name__ == "__main__":
    main()
