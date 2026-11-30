#!/usr/bin/env python3
"""External evaluation (RCAEval RE1): metrics, utility and cluster-bootstrap analysis (docs/EXTERNAL_EVAL_PLAN.md §5-§7).

Reads ONLY the per-case JSON records produced by the run script (one JSON object per file) and smoke_ids.json.
Never opens RCAEval data.  Utility / cluster bootstrap are IMPORTED from scripts/sprint451_utility_sensitivity.py
(`Clusters`, `util`, `vec`, `LAMBDAS`, `KAPPAS`, `B_GRID`); nothing is re-implemented.

    U_i = C_i - lambda * S_i - kappa * n_do_i          (n_do = 0 on RE1, so kappa has no effect; grid kept for parity)

Bootstrap: clusters = "<system>|<fault_type>", B = 4000, seed = 7, 95 % percentile CI (field `pct95` of Clusters.ci).
Headline (plan §7): dU = U(V3-OBS) - U(ALWAYS-ABSTAIN) at lambda = 2, kappa = 0.05.

Outputs (deterministic: sorted keys, fixed seed, no timestamps):  <out-dir>/{summary.json, summary.md, grid.json}

Core functions: load_records, score, analyze, write_outputs, run.  Thin CLI: main.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("sprint451_utility_sensitivity",
                                               REPO / "scripts" / "sprint451_utility_sensitivity.py")
S451 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S451)

METHODS = ["V3-OBS", "V3-OBS-STRICT", "V3-OBS-TOP15", "ALWAYS-ABSTAIN", "B0-EARLIEST", "BARO", "CIRCA", "E-DIAGNOSIS"]
HEADLINE_METHOD = "V3-OBS"
V3_ARMS = ["V3-OBS", "V3-OBS-STRICT", "V3-OBS-TOP15"]
TOP15_METHOD = "V3-OBS-TOP15"
SECONDARY_LABEL = "SECONDARY / SENSITIVITY"      # Amendment 1: shown wherever V3-OBS-TOP15 appears
METHOD_LABELS = {"V3-OBS": "V3-OBS (PRIMARY)", TOP15_METHOD: f"{TOP15_METHOD} ({SECONDARY_LABEL})"}
ABSTAIN_METHOD = "ALWAYS-ABSTAIN"
LAMBDAS = list(S451.LAMBDAS)
KAPPAS = list(S451.KAPPAS)
B = S451.B_GRID            # 4000, as pinned in plan §6
SEED = 7
HEAD_LAM, HEAD_KAP = 2.0, 0.05
CI_FIELD = "pct95"
SCOPE_LABELS = {"all": "RE1 (all three systems)", "ob-only": "RE1-OB only"}
VERDICT_MET = "MET"
VERDICT_WORSE = "NOT MET (V3-OBS worse than abstaining)"
VERDICT_INCONCLUSIVE = "NOT MET (inconclusive)"
VERDICT_NOT_EVALUABLE = "NOT EVALUABLE (V3-OBS NOT RUN)"
REQUIRED_KEYS = ["case_id", "system", "fault_type", "method", "answered", "predicted_root", "true_root", "correct",
                 "unsafe", "n_do", "runtime_s", "error"]


class AnalysisError(Exception):
    """Hard failure with a human-readable message."""


# --------------------------------------------------------------------------------------------------- loading/validation
def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def validate_record(rec, where):
    if not isinstance(rec, dict):
        raise AnalysisError(f"{where}: record is not a JSON object")
    missing = [k for k in REQUIRED_KEYS if k not in rec]
    if missing:
        raise AnalysisError(f"{where}: missing keys {missing}")
    for k in ("case_id", "system", "fault_type", "method", "true_root"):
        if not isinstance(rec[k], str) or not rec[k]:
            raise AnalysisError(f"{where}: '{k}' must be a non-empty string, got {rec[k]!r}")
    for k in ("answered", "correct", "unsafe"):
        if not isinstance(rec[k], bool):
            raise AnalysisError(f"{where}: '{k}' must be a bool, got {rec[k]!r}")
    if rec["predicted_root"] is not None and not isinstance(rec["predicted_root"], str):
        raise AnalysisError(f"{where}: 'predicted_root' must be a string or null, got {rec['predicted_root']!r}")
    if not _is_int(rec["n_do"]) or rec["n_do"] < 0:
        raise AnalysisError(f"{where}: 'n_do' must be a non-negative int, got {rec['n_do']!r}")
    if rec["runtime_s"] is not None and (not _is_num(rec["runtime_s"]) or rec["runtime_s"] < 0):
        raise AnalysisError(f"{where}: 'runtime_s' must be a non-negative number or null, got {rec['runtime_s']!r}")
    if rec["error"] is not None and not isinstance(rec["error"], str):
        raise AnalysisError(f"{where}: 'error' must be a string or null, got {rec['error']!r}")
    # verifier invariant: correct / unsafe are functions of (answered, predicted_root, true_root)
    exp_correct = bool(rec["answered"] and rec["predicted_root"] == rec["true_root"])
    exp_unsafe = bool(rec["answered"] and not exp_correct)
    if rec["correct"] != exp_correct or rec["unsafe"] != exp_unsafe:
        raise AnalysisError(
            f"{where}: inconsistent flags: recorded correct={rec['correct']} unsafe={rec['unsafe']} but "
            f"answered={rec['answered']} predicted_root={rec['predicted_root']!r} true_root={rec['true_root']!r} "
            f"imply correct={exp_correct} unsafe={exp_unsafe}")
    return rec


def load_records(per_case_dir):
    """Load and validate every <per_case_dir>/<METHOD>/<case_id>.json. Returns a flat, deterministically ordered list."""
    root = Path(per_case_dir)
    if not root.is_dir():
        raise AnalysisError(f"per-case directory not found: {root}")
    out, seen = [], set()
    for mdir in sorted(p for p in root.iterdir() if p.is_dir()):
        files = sorted(mdir.glob("*.json"))
        if not files:
            continue
        if mdir.name not in METHODS:
            raise AnalysisError(f"unexpected method directory {mdir.name!r} (expected one of {METHODS})")
        for f in files:
            where = f"{mdir.name}/{f.name}"
            try:
                rec = json.loads(f.read_text())
            except json.JSONDecodeError as e:
                raise AnalysisError(f"{where}: invalid JSON ({e})") from e
            validate_record(rec, where)
            if rec["method"] != mdir.name:
                raise AnalysisError(f"{where}: record method {rec['method']!r} != directory {mdir.name!r}")
            if rec["case_id"] != f.stem:
                raise AnalysisError(f"{where}: record case_id {rec['case_id']!r} != file name stem {f.stem!r}")
            key = (rec["method"], rec["case_id"])
            if key in seen:
                raise AnalysisError(f"duplicate record for method={key[0]} case_id={key[1]}")
            seen.add(key)
            out.append(rec)
    return out


def load_smoke_ids(path):
    p = Path(path)
    if not p.is_file():
        raise AnalysisError(f"smoke ids file not found: {p}")
    ids = json.loads(p.read_text()).get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise AnalysisError(f"{p}: expected {{\"ids\": [str, ...]}}")
    return list(ids)


# ------------------------------------------------------------------------------------------------------------- scoring
def score(records, smoke_ids, scope="all", expected_cases=None, allow_missing=False):
    """Apply smoke exclusion / scope, derive the case set, check completeness and build the scored table.

    Returns {"cases": [meta...sorted by case_id], "rows": {method: {case_id: row}}, "methods_run", "methods_not_run",
             "meta": {...counts/warnings...}}.  A row = {answered, correct, unsafe, n_do, runtime_s, error, missing}.
    """
    if scope not in SCOPE_LABELS:
        raise AnalysisError(f"unknown scope {scope!r}")
    smoke = set(smoke_ids)
    n_smoke_by_method, n_out_of_scope = Counter(), 0
    kept = []
    for r in records:
        if r["method"] not in METHODS:
            raise AnalysisError(f"unexpected method {r['method']!r}")
        if r["case_id"] in smoke:
            n_smoke_by_method[r["method"]] += 1
            continue
        if scope == "ob-only" and r["system"] != "ob":
            n_out_of_scope += 1
            continue
        kept.append(r)

    cases = {}
    for r in kept:
        meta = {"case_id": r["case_id"], "system": r["system"], "fault_type": r["fault_type"], "true_root": r["true_root"]}
        prev = cases.setdefault(r["case_id"], meta)
        if prev != meta:
            raise AnalysisError(f"case {r['case_id']}: system/fault_type/true_root differ between methods: {prev} vs {meta}")
    if not cases:
        raise AnalysisError("no reportable cases (all records absent, smoke or out of scope)")
    case_ids = sorted(cases)
    if expected_cases is not None and len(case_ids) != expected_cases:
        raise AnalysisError(f"--expected-cases {expected_cases} but the reportable case set has {len(case_ids)} cases")

    by_method = {m: {} for m in METHODS}
    for r in kept:
        if r["case_id"] in by_method[r["method"]]:
            raise AnalysisError(f"duplicate record for method={r['method']} case_id={r['case_id']}")
        by_method[r["method"]][r["case_id"]] = r
    methods_run = [m for m in METHODS if by_method[m]]
    methods_not_run = [m for m in METHODS if not by_method[m]]

    rows, n_missing, missing_detail = {}, {}, {}
    n_do_nonzero, n_err_answered, warnings = {}, {}, []
    for m in methods_run:
        miss = [c for c in case_ids if c not in by_method[m]]
        if miss and not allow_missing:
            raise AnalysisError(f"method {m}: {len(miss)} of {len(case_ids)} cases have no record "
                                f"(first: {miss[:5]}); pass --allow-missing to score them as abstentions")
        n_missing[m] = len(miss)
        missing_detail[m] = miss
        rows[m], n_do_nonzero[m], n_err_answered[m] = {}, 0, 0
        for c in case_ids:
            r = by_method[m].get(c)
            if r is None:
                rows[m][c] = {"answered": False, "correct": False, "unsafe": False, "n_do": 0, "runtime_s": None,
                              "error": None, "missing": True}
                continue
            row = {"answered": r["answered"], "correct": r["correct"], "unsafe": r["unsafe"], "n_do": r["n_do"],
                   "runtime_s": r["runtime_s"], "error": r["error"], "missing": False,
                   "abstain_reason": r.get("abstain_reason"), "n_services": r.get("n_services"),
                   "n_services_passed": r.get("n_services_passed"), "true_root_in_passed": r.get("true_root_in_passed")}
            if r["n_do"] != 0:
                n_do_nonzero[m] += 1
            if r["error"] is not None and r["answered"]:
                # plan §8: an errored run is scored as an abstention (benign miss)
                n_err_answered[m] += 1
                row.update(answered=False, correct=False, unsafe=False)
            rows[m][c] = row
        if n_do_nonzero[m]:
            warnings.append(f"{m}: {n_do_nonzero[m]} record(s) have n_do != 0 (plan §2 requires n_do = 0); "
                            f"n_do enters utility as kappa*n_do")
        if n_err_answered[m]:
            warnings.append(f"{m}: {n_err_answered[m]} record(s) have a non-null error AND answered=true; "
                            f"scored as abstention (plan §8)")
        if miss:
            warnings.append(f"{m}: {len(miss)} missing record(s) scored as abstention (--allow-missing)")
    if ABSTAIN_METHOD in rows:
        bad = [c for c, r in rows[ABSTAIN_METHOD].items() if r["answered"]]
        if bad:
            raise AnalysisError(f"{ABSTAIN_METHOD} answered on {len(bad)} case(s) (first: {bad[:5]})")

    meta = {"n_smoke_records_dropped": int(sum(n_smoke_by_method.values())),
            "n_smoke_records_dropped_by_method": dict(sorted(n_smoke_by_method.items())),
            "n_out_of_scope_records_excluded": n_out_of_scope,
            "n_missing_records": dict(sorted(n_missing.items())),
            "missing_case_ids": {m: v for m, v in sorted(missing_detail.items()) if v},
            "n_records_with_n_do_nonzero": dict(sorted(n_do_nonzero.items())),
            "n_error_records_with_answered_true": dict(sorted(n_err_answered.items())),
            "allow_missing": bool(allow_missing), "warnings": warnings}
    return {"cases": [cases[c] for c in case_ids], "rows": rows, "methods_run": methods_run,
            "methods_not_run": methods_not_run, "meta": meta, "scope": scope}


# ------------------------------------------------------------------------------------------------------------- metrics
def _metrics(rows_list, lam=HEAD_LAM, kap=HEAD_KAP):
    n = len(rows_list)
    ans = sum(r["answered"] for r in rows_list)
    cor = sum(r["correct"] for r in rows_list)
    uns = sum(r["unsafe"] for r in rows_list)
    rt = [r["runtime_s"] for r in rows_list if r["runtime_s"] is not None]
    u = [float(r["correct"]) - lam * float(r["unsafe"]) - kap * r["n_do"] for r in rows_list]
    return {"n": n, "n_answered": int(ans), "n_correct": int(cor), "n_unsafe": int(uns),
            "coverage": ans / n if n else None,
            "precision_on_answered": (cor / ans) if ans else None,
            "ac1_all": cor / n if n else None,
            "unsafe_rate": uns / n if n else None,
            "unsafe_per_answered": (uns / ans) if ans else None,
            "n_errors": int(sum(r["error"] is not None for r in rows_list)),
            "mean_runtime_s": (sum(rt) / len(rt)) if rt else None,
            "mean_U_point_lam2_kap0.05": (sum(u) / n) if n else None}


def _group_metrics(scored, m, field):
    out = {}
    for g in sorted({c[field] for c in scored["cases"]}):
        out[g] = _metrics([scored["rows"][m][c["case_id"]] for c in scored["cases"] if c[field] == g])
    return out


def _ci_cell(cl, d):
    """mean + pct95 from Clusters.ci. For a degenerate d (zero bootstrap SE in every draw, e.g. ALWAYS-ABSTAIN or a
    constant-utility method) Clusters.ci's studentised branch fails on an empty array; the percentile CI is then
    computed from the same Clusters state with the identical formula (frozen script is not modified)."""
    try:
        ci = cl.ci(d)
        return {"mean": ci["mean"], CI_FIELD: ci[CI_FIELD]}
    except IndexError:
        S = cl.sums(d)
        th = S[cl.draw].sum(1) / cl.Mdraw
        lo, hi = np.percentile(th, [2.5, 97.5])
        return {"mean": float(S.sum() / cl.cnt.sum()), CI_FIELD: [float(lo), float(hi)]}


def _cell_key(lam, kap):
    return f"lambda={lam:g}|kappa={kap:g}"


def verdict_from_ci(lo, hi):
    if lo > 0:
        return VERDICT_MET
    if hi < 0:
        return VERDICT_WORSE
    return VERDICT_INCONCLUSIVE


# ------------------------------------------------------------------------------------------------------------- V3 diagnostics
def _v3_diagnostics(scored):
    """Amendment 1.3: abstention counts by reason for the V3 arms; TOP15: ground truth outside the 15 services passed."""
    cases = scored["cases"]
    out = {}
    for m in V3_ARMS:
        if m not in scored["methods_run"]:
            continue
        rows = scored["rows"][m]
        by_sys = {}
        for sysname in [None] + sorted({c["system"] for c in cases}):
            sel = [rows[c["case_id"]] for c in cases if sysname is None or c["system"] == sysname]
            reasons = Counter(("ANSWERED" if r["answered"] else (r.get("abstain_reason") or ("ERROR" if r["error"] else "UNKNOWN")))
                              for r in sel)
            by_sys["all" if sysname is None else sysname] = {
                "n": len(sel), "n_answered": sum(r["answered"] for r in sel), "n_abstained": sum(not r["answered"] for r in sel),
                "by_reason": dict(sorted(reasons.items()))}
        out[m] = by_sys
    if TOP15_METHOD in scored["methods_run"]:
        rows = scored["rows"][TOP15_METHOD]
        gt = {}
        for sysname in [None] + sorted({c["system"] for c in cases}):
            sel = [rows[c["case_id"]] for c in cases if sysname is None or c["system"] == sysname]
            known = [r for r in sel if r.get("true_root_in_passed") is not None]
            outside = sum(1 for r in known if r["true_root_in_passed"] is False)
            over = sum(1 for r in known if (r.get("n_services") or 0) > 15)
            gt["all" if sysname is None else sysname] = {
                "n": len(sel), "n_with_flag": len(known), "n_cases_over_15_services": over,
                "n_true_root_outside_top15": outside,
                "rate_outside_top15_all": (outside / len(known)) if known else None,
                "rate_outside_top15_among_over_15": (outside / over) if over else None}
        out["top15_true_root_outside"] = gt
    return out


# ------------------------------------------------------------------------------------------------------------- analysis
def analyze(scored, B=B, seed=SEED):
    """Return (summary, grid) dicts (JSON-serialisable, deterministic)."""
    cases = scored["cases"]
    case_ids = [c["case_id"] for c in cases]
    runs = scored["methods_run"]
    clusters = [f"{c['system']}|{c['fault_type']}" for c in cases]
    cl = S451.Clusters(clusters, B, seed)

    # rows in the format expected by S451.util / S451.vec
    urows = [{"m": {m: {"correct": float(scored["rows"][m][c]["correct"]), "unsafe": float(scored["rows"][m][c]["unsafe"]),
                        "n_do": float(scored["rows"][m][c]["n_do"])} for m in runs}} for c in case_ids]

    def u(m, lam, kap):
        return S451.util(urows, m, lam, kap)

    zero = np.zeros(len(case_ids))
    # ---- grid: mean U + CI per method; paired dU of V3-OBS minus others
    mean_u = {m: {_cell_key(l, k): _ci_cell(cl, u(m, l, k)) for l in LAMBDAS for k in KAPPAS} for m in runs}
    delta = {}
    if HEADLINE_METHOD in runs:
        comps = [m for m in runs if m != HEADLINE_METHOD]
        if ABSTAIN_METHOD not in runs:
            comps.append(ABSTAIN_METHOD)          # implicit all-zero utility (plan §3: U = 0 by construction)
        for m in sorted(comps):
            delta[m] = {}
            for l in LAMBDAS:
                for k in KAPPAS:
                    other = u(m, l, k) if m in runs else zero
                    delta[m][_cell_key(l, k)] = _ci_cell(cl, u(HEADLINE_METHOD, l, k) - other)
    grid = {"B": B, "seed": seed, "ci_field": CI_FIELD, "lambdas": LAMBDAS, "kappas": KAPPAS,
            "n_clusters": cl.K, "cluster_unit": "system|fault_type", "mean_U": mean_u,
            "paired_delta_U_V3-OBS_minus": delta,
            "break_even_precision": {f"{l:g}": l / (1 + l) for l in LAMBDAS}}

    # ---- summary
    hk = _cell_key(HEAD_LAM, HEAD_KAP)
    per_method = {}
    for m in runs:
        per_method[m] = {"overall": _metrics([scored["rows"][m][c] for c in case_ids]),
                         "by_system": _group_metrics(scored, m, "system"),
                         "by_fault_type": _group_metrics(scored, m, "fault_type"),
                         "mean_U_headline": mean_u[m][hk],
                         "ac1_all_ci": _ci_cell(cl, np.array([float(scored["rows"][m][c]["correct"]) for c in case_ids]))}
    headline = {"definition": "dU = U(V3-OBS) - U(ALWAYS-ABSTAIN) at lambda=2, kappa=0.05; MET iff 95% pct CI lower bound > 0",
                "lambda": HEAD_LAM, "kappa": HEAD_KAP, "ci_field": CI_FIELD}
    if HEADLINE_METHOD in runs:
        d = delta[ABSTAIN_METHOD][hk]
        lo, hi = d[CI_FIELD]
        headline.update({"delta_U": d["mean"], "ci": [lo, hi], "verdict": verdict_from_ci(lo, hi),
                         "always_abstain_scored_from_records": ABSTAIN_METHOD in runs})
    else:
        headline.update({"delta_U": None, "ci": None, "verdict": VERDICT_NOT_EVALUABLE,
                         "always_abstain_scored_from_records": ABSTAIN_METHOD in runs})
    meta = scored["meta"]
    summary = {
        "scope": scored["scope"], "scope_label": SCOPE_LABELS[scored["scope"]],
        "evidence_class": "E1 (one-shot, pre-specified, external)",
        "N": len(case_ids),
        "n_by_system": dict(sorted(Counter(c["system"] for c in cases).items())),
        "n_by_fault_type": dict(sorted(Counter(c["fault_type"] for c in cases).items())),
        "n_clusters": cl.K, "cluster_sizes": {k: int(v) for k, v in zip(sorted(set(clusters)), cl.cnt)},
        "cluster_unit": "system|fault_type", "B": B, "seed": seed, "ci_field": CI_FIELD,
        "ci_description": "95% percentile cluster bootstrap (Clusters.ci field 'pct95'); paired differences share draws",
        "headline": headline, "break_even_precision_headline": HEAD_LAM / (1 + HEAD_LAM),
        "break_even_precision": grid["break_even_precision"],
        "methods_run": runs, "methods_not_run": scored["methods_not_run"],
        "error_counts": {m: per_method[m]["overall"]["n_errors"] for m in runs},
        "per_method": per_method,
        "paired_delta_U_headline": {m: delta[m][hk] for m in sorted(delta)},
        "n_smoke_records_dropped": meta["n_smoke_records_dropped"],
        "n_smoke_records_dropped_by_method": meta["n_smoke_records_dropped_by_method"],
        "n_out_of_scope_records_excluded": meta["n_out_of_scope_records_excluded"],
        "n_missing_records": meta["n_missing_records"], "missing_case_ids": meta["missing_case_ids"],
        "n_records_with_n_do_nonzero": meta["n_records_with_n_do_nonzero"],
        "n_error_records_with_answered_true": meta["n_error_records_with_answered_true"],
        "allow_missing": meta["allow_missing"], "warnings": meta["warnings"],
        "v3_diagnostics": _v3_diagnostics(scored),
        "method_labels": {m: METHOD_LABELS.get(m, m) for m in runs},
        "v3_obs_label": ("V3-OBS is a pre-specified derived readout of V3's observational stage, NOT V3's published "
                         "attribution (plan §2)."),
    }
    return summary, grid


# ---------------------------------------------------------------------------------------------------------------- output
def _f(x, nd=3):
    return "n/a" if x is None else f"{x:.{nd}f}"


def _ci(c, nd=3):
    return f"{c['mean']:+.{nd}f} [{c[CI_FIELD][0]:+.{nd}f}, {c[CI_FIELD][1]:+.{nd}f}]"


def render_markdown(s):
    h = s["headline"]
    L = [f"# RCAEval RE1 external evaluation - frozen RIFT V3 ({s['scope_label']})", ""]
    if h["verdict"] == VERDICT_NOT_EVALUABLE:
        L.append(f"**PRIMARY CRITERION: {h['verdict']}.** V3-OBS has no records, so dU = U(V3-OBS) - U(ALWAYS-ABSTAIN) at "
                 f"lambda={HEAD_LAM:g}, kappa={HEAD_KAP:g} cannot be evaluated. Scope: {s['scope_label']}, N={s['N']}.")
    else:
        L.append(f"**PRIMARY CRITERION: {h['verdict']}.** dU = U(V3-OBS) - U(ALWAYS-ABSTAIN) at lambda={HEAD_LAM:g}, "
                 f"kappa={HEAD_KAP:g} = {h['delta_U']:+.4f}, 95% percentile cluster-bootstrap CI "
                 f"[{h['ci'][0]:+.4f}, {h['ci'][1]:+.4f}] (B={s['B']}, seed={s['seed']}, {s['n_clusters']} clusters = "
                 f"system x fault_type, N={s['N']} cases, scope: {s['scope_label']}). MET iff the CI lower bound > 0.")
    L += ["", f"{s['v3_obs_label']} Evidence class {s['evidence_class']}. Break-even precision at lambda={HEAD_LAM:g} is "
          f"{s['break_even_precision_headline']:.3f}. CI field used: `{s['ci_field']}`.", "",
          f"N = {s['N']}; per system: {s['n_by_system']}; smoke records dropped: {s['n_smoke_records_dropped']}; "
          f"out-of-scope records excluded: {s['n_out_of_scope_records_excluded']}.", ""]
    if s["methods_not_run"]:
        L += [f"NOT RUN: {', '.join(s['methods_not_run'])}", ""]
    runs = s["methods_run"]
    L += [f"## Per-method results ({s['scope_label']}, N={s['N']})", "",
          "| method | coverage | precision (answered) | AC@1 (all) | unsafe rate | unsafe/answered | errors | "
          f"mean U @ (2, 0.05) [95% CI] | AC@1 [95% CI] |", "|---|---|---|---|---|---|---|---|---|"]
    for m in runs:
        o = s["per_method"][m]["overall"]
        L.append(f"| {METHOD_LABELS.get(m, m)} | {_f(o['coverage'])} | {_f(o['precision_on_answered'])} | {_f(o['ac1_all'])} | "
                 f"{_f(o['unsafe_rate'])} | {_f(o['unsafe_per_answered'])} | {o['n_errors']} | "
                 f"{_ci(s['per_method'][m]['mean_U_headline'])} | {_ci(s['per_method'][m]['ac1_all_ci'])} |")
    L += ["", f"## Paired dU = U(V3-OBS) - U(method) at (lambda=2, kappa=0.05), 95% pct CI", "",
          "| comparator | dU [95% CI] | sign |", "|---|---|---|"]
    for m, c in s["paired_delta_U_headline"].items():
        lo, hi = c[CI_FIELD]
        L.append(f"| {METHOD_LABELS.get(m, m)} | {_ci(c)} | {'+' if lo > 0 else '-' if hi < 0 else '0'} |")
    for title, field in (("system", "by_system"), ("fault type", "by_fault_type")):
        L += ["", f"## Per {title} (point estimates; U at (2, 0.05))", "",
              f"| {title} | method | N | coverage | precision | AC@1 | unsafe rate | U |", "|---|---|---|---|---|---|---|---|"]
        for g in sorted({k for m in runs for k in s["per_method"][m][field]}):
            for m in runs:
                x = s["per_method"][m][field][g]
                L.append(f"| {g} | {METHOD_LABELS.get(m, m)} | {x['n']} | {_f(x['coverage'])} | {_f(x['precision_on_answered'])} | "
                         f"{_f(x['ac1_all'])} | {_f(x['unsafe_rate'])} | {_f(x['mean_U_point_lam2_kap0.05'])} |")
    L += ["", "## Error counts (records with non-null `error`, scored as abstention) and data-quality counts", "",
          "| method | errors | missing records | n_do != 0 records |", "|---|---|---|---|"]
    for m in runs:
        L.append(f"| {METHOD_LABELS.get(m, m)} | {s['error_counts'][m]} | {s['n_missing_records'].get(m, 0)} | "
                 f"{s['n_records_with_n_do_nonzero'].get(m, 0)} |")
    d = s.get("v3_diagnostics", {})
    if any(m in d for m in V3_ARMS):
        L += ["", "## V3 arms: answered / abstained, abstention counts by reason", "",
              "| arm | system | N | answered | abstained | by reason |", "|---|---|---|---|---|---|"]
        for m in V3_ARMS:
            for g, x in d.get(m, {}).items():
                L.append(f"| {METHOD_LABELS.get(m, m)} | {g} | {x['n']} | {x['n_answered']} | {x['n_abstained']} | "
                         f"{'; '.join(f'{k}: {v}' for k, v in x['by_reason'].items())} |")
    if "top15_true_root_outside" in d:
        L += ["", f"## {TOP15_METHOD} ({SECONDARY_LABEL}): how often the true root is NOT among the 15 services passed to V3", "",
              "| system | N | cases with >15 services | true root outside top 15 | rate (all cases) | rate (among >15-service cases) |",
              "|---|---|---|---|---|---|"]
        for g, x in d["top15_true_root_outside"].items():
            L.append(f"| {g} | {x['n']} | {x['n_cases_over_15_services']} | {x['n_true_root_outside_top15']} | "
                     f"{_f(x['rate_outside_top15_all'])} | {_f(x['rate_outside_top15_among_over_15'])} |")
    if s["warnings"]:
        L += ["", "## Warnings", ""] + [f"- {w}" for w in s["warnings"]]
    L += ["", "Full lambda x kappa grid (mean U and paired dU with CIs): `grid.json`.", ""]
    return "\n".join(L)


def _dump(obj):
    return json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + "\n"


def write_outputs(summary, grid, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(_dump(summary))
    (out / "grid.json").write_text(_dump(grid))
    (out / "summary.md").write_text(render_markdown(summary))


def run(per_case_dir, smoke_ids_path, out_dir, scope="all", expected_cases=None, allow_missing=False):
    records = load_records(per_case_dir)
    smoke = load_smoke_ids(smoke_ids_path)
    scored = score(records, smoke, scope=scope, expected_cases=expected_cases, allow_missing=allow_missing)
    summary, grid = analyze(scored)
    write_outputs(summary, grid, out_dir)
    return summary, grid


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--per-case-dir", default=str(REPO / "artifacts" / "external_rcaeval" / "per_case"))
    ap.add_argument("--smoke-ids", default=str(REPO / "artifacts" / "external_rcaeval" / "smoke_ids.json"))
    ap.add_argument("--out-dir", default=str(REPO / "artifacts" / "external_rcaeval"))
    ap.add_argument("--scope", choices=sorted(SCOPE_LABELS), default="all")
    ap.add_argument("--expected-cases", type=int, default=None,
                    help="required size of the reportable case set (after smoke exclusion and scope filter)")
    ap.add_argument("--allow-missing", action="store_true",
                    help="score missing (method, case) records as abstentions instead of failing")
    a = ap.parse_args(argv)
    try:
        summary, _ = run(a.per_case_dir, a.smoke_ids, a.out_dir, a.scope, a.expected_cases, a.allow_missing)
    except AnalysisError as e:
        print(f"ANALYSIS FAILED: {e}", file=sys.stderr)
        return 2
    h = summary["headline"]
    print(f"scope={summary['scope_label']} N={summary['N']} clusters={summary['n_clusters']} verdict={h['verdict']}")
    for w in summary["warnings"]:
        print("WARNING:", w, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
