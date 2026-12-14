#!/usr/bin/env python3
"""Generate docs/RESULTS_FOR_PAPER.md from the v4 csv/json artifacts (no hand-typed numbers; narrative text is static).

Reads only existing artifacts; runs no method.  Two artifact roots:
  --gen DIR  root holding the (re)generated analyses: analysis/test, analysis/test_extra, live/analysis/confirmatory,
             live/arm_breakdown.csv   (default artifacts/v4; scripts/reproduce_v4.sh points it at the reproduced tree)
  --art DIR  root holding the per-case artifacts and static logs: test/, live/matrix, dev analysis, report/, config logs,
             environment.json, freeze_hashes.json   (default artifacts/v4)
Usage: python scripts/v4_make_results_md.py [--gen DIR] [--art DIR] [--out FILE] [--claims-out FILE] [--data-sums FILE]
Also writes docs/CLAIMS.md (--claims-out).
"""
import argparse, csv, hashlib, json, math, os, sys
from collections import Counter, OrderedDict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser()
ap.add_argument("--gen", default=str(REPO / "artifacts/v4"))
ap.add_argument("--art", default=str(REPO / "artifacts/v4"))
ap.add_argument("--out", default=str(REPO / "docs/RESULTS_FOR_PAPER.md"))
ap.add_argument("--claims-out", default=str(REPO / "docs/CLAIMS.md"))
ap.add_argument("--data-sums", default=os.environ.get("V4_DATA_SUMS", "/root/testproj/data/SHA256SUMS"))
a = ap.parse_args()
GEN, ART = Path(a.gen), Path(a.art)


# ------------------------------------------------------------------ helpers
def rcsv(p):
    with open(p, newline="") as fh:
        return list(csv.DictReader(fh))


def rj(p):
    return json.load(open(p))


def rjl(p):
    return [json.loads(x) for x in open(p) if x.strip()]


def num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(v)) else v


def f(x, d=3):
    v = num(x)
    if v is None:
        return "n/a"
    if math.isinf(v):
        return "inf"
    return f"{v:.{d}f}"


def fci(v, lo, hi, d=3):
    if num(v) is None:
        return "n/a"
    return f"{f(v, d)} [{f(lo, d)}, {f(hi, d)}]"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for ch in iter(lambda: fh.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def tree_hash(root):
    """sha256 over sorted 'relpath<TAB>sha256' lines, one per file, each newline-terminated (same as reproduce_v4.sh)."""
    root = Path(root)
    rels = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    body = "".join(f"{r}\t{sha(root / r)}\n" for r in rels)
    return hashlib.sha256(body.encode()).hexdigest(), len(rels)


def table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return out


# ------------------------------------------------------------------ load
T = GEN / "analysis" / "test"
X = GEN / "analysis" / "test_extra"
L = GEN / "live" / "analysis" / "confirmatory"
main = OrderedDict((r["method"], r) for r in rcsv(T / "main_table.csv"))
paired = {r["baseline"]: r for r in rcsv(T / "paired.csv")}
conf = rj(T / "confirmatory.json")
per_sys, per_fault = rcsv(T / "per_system.csv"), rcsv(T / "per_fault.csv")
common = OrderedDict((r["method"], r) for r in rcsv(X / "common_circa_table.csv"))
common_u = rcsv(X / "common_circa_paired_U.csv")
sweep = rcsv(X / "paired_vs_baro_sweep.csv")
be = {r["baseline"]: r for r in rcsv(X / "paired_vs_baro_breakeven.csv")}
inv = rcsv(X / "method_inventory.csv")
abst = rcsv(X / "abstention_breakdown.csv")
summ = rj(L / "summary.json")
hc = rj(L / "hc_mcnemar.json")
armb = rcsv(GEN / "live" / "arm_breakdown.csv")
res_json = rj(T / "results.json")

rep = ART / "report"
fail = rj(rep / "failure_summary.json")
runtime = {r["method"]: r for r in rcsv(rep / "runtime_cost.csv")}
cfg_v4 = rjl(ART / "config_log.jsonl")
cfg_bl = rjl(ART / "baseline_config_log.jsonl")
cfg_live = rjl(ART / "live" / "config_log.jsonl")
abl_live = rcsv(rep / "ablation_live_dev.csv")
dev_main = OrderedDict((r["method"], r) for r in rcsv(ART / "analysis" / "dev" / "main_table.csv"))
live_dev = rj(ART / "live" / "analysis" / "live_dev" / "summary.json")
env = rj(ART / "environment.json")
frozen = rj(ART / "frozen_config.json")

M = main
v4, v3, baro = M["v4"], M["V3-OBS"], M["baro"]
HA, HB = conf["H-A"], conf["H-B"]
n_all = int(v4["n"])
n_circa = int(M["circa"]["n"])
runs_done, runs_excl = summ["n_runs"], summ["n_excluded_runs"]
runs_planned = runs_done + runs_excl
n_tr, n_nl = summ["arms"]["A_OBS"]["n_treated"], summ["arms"]["A_OBS"]["n_null"]

# ------------------------------------------------------------------ derived counts (configs / duplicates)
def dup_rows(rows):
    c = Counter(json.dumps({k: v for k, v in r.items() if k != "ts"}, sort_keys=True) for r in rows)
    return sum(v - 1 for v in c.values() if v > 1)


v4_cfg = [r for r in cfg_v4 if r.get("type") != "gate_definition"]
bl_cfg = [r for r in cfg_bl if "method" in r]
bl_notes = len(cfg_bl) - len(bl_cfg)
bl_rows = Counter(r["method"] for r in bl_cfg)
bl_distinct = {m: len({r["config_id"] for r in bl_cfg if r["method"] == m}) for m in bl_rows}
bl_dups = dup_rows(bl_cfg)
v4_dups = dup_rows(v4_cfg)
live_distinct = len({r["config_id"] for r in cfg_live})

# ------------------------------------------------------------------ hashes
tests_hash, n_test_files = tree_hash(ART / "test")
matrix_hash, n_matrix_files = tree_hash(ART / "live" / "matrix")
data_sums = Path(a.data_sums)
data_sums_info = (f"`sha256(data/SHA256SUMS)` = `{sha(data_sums)}` ({sum(1 for _ in open(data_sums))} lines; the file lives outside the repo, next to the datasets)"
                  if data_sums.exists() else "`data/SHA256SUMS` not available in this checkout (datasets are outside the repo); reference hash not recorded in this run")
freeze_sha = sha(ART / "freeze_hashes.json")
n_frozen = len(rj(ART / "freeze_hashes.json")["files"])
split_sha = sha(ART / "splits" / "split_manifest.json")

DISPLAY_SKIP = {"ORACLE-ROOT"}  # reference upper bound, shown separately
EXCL_SIEVE = "Sieve was not obtainable (docs/V4_SIEVE.md); it is excluded from every table and no method carries its name."

o = []
w = o.append

# ================================================================== header
w("# RIFT v4: results for the paper")
w("")
w("GENERATED FILE. Produced by `scripts/v4_make_results_md.py` from the csv/json artifacts under `artifacts/v4/`; do not edit by hand "
  "(`make reproduce-v4` regenerates it and diffs it against the committed copy). Every number below is read from an artifact; the narrative text is static.")
w("")
w("## 0. Summary and status of each result")
w("")
w("Study type: negative-results / evaluation-methodology study (PREREG_V4 section 6, decision-tree branch 3: H-A fails, H-B holds).")
w("")
w("Wording rule used throughout: v4 is **not** shown to be better than V3-OBS or BARO on accuracy or coverage. On RE2 it has lower AC@1 and lower coverage than both. "
  "Its only advantages are (i) precision when it answers and (ii) utility at lambda = 2 versus ALWAYS-ABSTAIN, which comes from abstaining. Interventions are not shown to help.")
w("")
w("| Item | Status | Value |")
w("|---|---|---|")
w(f"| H-A (coverage and AC@1 over V3-OBS) | **FAILED** (preregistered, confirmatory) | coverage diff {f(HA['coverage_diff']['diff'])} [{f(HA['coverage_diff']['ci'][0])}, {f(HA['coverage_diff']['ci'][1])}]; AC@1 diff {f(HA['ac1_diff']['diff'])} [{f(HA['ac1_diff']['ci'][0])}, {f(HA['ac1_diff']['ci'][1])}]; Holm one-sided p = {f(HA['p_holm_one_sided'])} |")
w(f"| H-B (U > 0 at lambda = 2 vs ALWAYS-ABSTAIN) | **HOLDS** (preregistered, confirmatory); abstention-driven | U diff {f(HB['U_diff']['diff'])} [{f(HB['U_diff']['ci'][0])}, {f(HB['U_diff']['ci'][1])}]; Holm one-sided p = {f(HB['p_holm_one_sided'], 4)} |")
w(f"| H-C (interventional > observational, live) | **INCONCLUSIVE** (not supported under the preregistered rule) | stopped at {runs_done} of {runs_planned} runs; discordant pairs {hc['n_discordant']}; exact McNemar one-sided p = {f(hc['p_one_sided_int_gt_obs'])} |")
w(f"| v4 vs BARO / break-even lambda | **EXPLORATORY** (secondary in PREREG section 5; other lambda values are explicitly exploratory) | U diff at lambda = 2: {fci(paired['baro']['U_diff'], *[x for x in paired['baro']['U_ci'].split('..')])}; not significant |")
w("| common-222 table, abstention-gate breakdown, method inventory | **EXPLORATORY / descriptive** (post hoc re-scoring of existing per-case artifacts; no method re-run) | see sections 2 and 5 |")
w(f"| CIRCA | **PARTIAL**: {n_circa} of {n_all} cases | see deviations |")
w("")

# ================================================================== (a)
w("## 1. (a) Main RE2 table (confirmatory scoring, n = %d cases, 18 clusters)" % n_all)
w("")
w("Source: `artifacts/v4/analysis/test/main_table.csv` (`scripts/v4_analyze.py --split test`). Cluster bootstrap (system x fault type clusters), B = 10000, seed 7, 95%% percentile CIs. "
  "Utility U = mean(correct - 2 * wrong_answered - 0.05 * n_do), lambda = 2, kappa = 0.05 (n_do = 0 offline). AC@1 and AC@3 count an abstention as a miss. "
  "Precision = correct among answered. Unsafe rate is n/a offline (measurable only live). "
  "CIRCA is **PARTIAL (n = %d of %d)**; its row is not comparable to the n = %d rows (see the common-case table in section 2). %s" % (n_circa, n_all, n_all, EXCL_SIEVE))
w("")
rows = []
for m, r in M.items():
    if m in DISPLAY_SKIP:
        continue
    lab = m + (f" (PARTIAL, n={r['n']})" if int(r["n"]) != n_all else "")
    rows.append([lab, r["n"], fci(r["coverage"], r["coverage_ci_lo"], r["coverage_ci_hi"]), fci(r["precision"], r["precision_ci_lo"], r["precision_ci_hi"]),
                 fci(r["ac1"], r["ac1_ci_lo"], r["ac1_ci_hi"]), fci(r["ac3"], r["ac3_ci_lo"], r["ac3_ci_hi"]),
                 f(r["wrong_rate"]), "n/a (offline)" if num(r["unsafe_rate"]) is None else f(r["unsafe_rate"]), fci(r["U"], r["U_ci_lo"], r["U_ci_hi"])])
o += table(["method", "n", "coverage", "precision when answered", "AC@1", "AC@3", "wrong-answer rate", "unsafe rate", "U (lambda=2, kappa=0.05)"], rows)
if "ORACLE-ROOT" in M:
    r = M["ORACLE-ROOT"]
    w("")
    w(f"Reference upper bound (never a comparator): ORACLE-ROOT AC@1 {f(r['ac1'])}, U {f(r['U'])}.")
w("")
w("Reading (descriptive):")
w("")
w(f"* v4 answers {f(v4['coverage'])} of cases with precision {f(v4['precision'])}; V3-OBS answers {f(v3['coverage'])} (precision {f(v3['precision'])}); BARO answers {f(baro['coverage'])} (precision {f(baro['precision'])}).")
w(f"* AC@1: v4 {f(v4['ac1'])} vs V3-OBS {f(v3['ac1'])} vs BARO {f(baro['ac1'])}. v4 has lower AC@1 and lower coverage than both V3-OBS and BARO; accuracy and coverage are not v4 advantages.")
w(f"* U at lambda = 2: v4 {f(v4['U'])}, V3-OBS {f(v3['U'])}, BARO {f(baro['U'])}. Paired v4 minus V3-OBS U diff {f(paired['V3-OBS']['U_diff'])} (CI {paired['V3-OBS']['U_ci']}; Holm two-sided p {f(paired['V3-OBS']['U_p_holm_two_sided'])}, secondary) and v4 minus BARO {f(paired['baro']['U_diff'])} (CI {paired['baro']['U_ci']}; Holm two-sided p {f(paired['baro']['U_p_holm_two_sided'])}): no preregistered evidence that v4 beats either on utility.")
w(f"* H-A (iii): `SubgraphTooLargeError` v4 = {conf['subgraph_too_large']['counts']['v4']}, V3-OBS = {conf['subgraph_too_large']['counts']['V3-OBS']} of {n_all}; but v4 abstains on {fail['n_abstain']} of {fail['n_v4_cases']} cases ({fail['fci_status'].get('ERR:ValueError', 0)} FCI ValueError cases counted as abstention).")
w("")
w("Runtime (mean s per case; `artifacts/v4/report/runtime_cost.csv`): " + ", ".join(f"{m} {f(runtime[m]['runtime_mean_s'], 2)}" for m in ("v4", "baro", "microrca", "e_diagnosis", "V3-OBS", "rcd", "circa") if m in runtime) + f" (CIRCA over {runtime['circa']['n']} cases).")
w("")

# ================================================================== (b)
w("## 2. (b) Common-222 table (cases CIRCA completed)")
w("")
w("**EXPLORATORY / post hoc** (not preregistered; re-scoring of existing per-case artifacts, no new method runs). Source: `artifacts/v4/analysis/test_extra/common_circa_table.csv`, `common_circa_paired_U.csv` "
  "(`scripts/v4_extra_analysis.py`). All methods are scored on the same %s cases, so CIRCA is comparable. Same bootstrap as section 1." % next(iter(common.values()))["n"])
w("")
rows = []
for m, r in common.items():
    if m in DISPLAY_SKIP:
        continue
    rows.append([m, r["n"], fci(r["coverage"], r["coverage_ci_lo"], r["coverage_ci_hi"]), fci(r["precision"], r["precision_ci_lo"], r["precision_ci_hi"]),
                 fci(r["ac1"], r["ac1_ci_lo"], r["ac1_ci_hi"]), fci(r["ac3"], r["ac3_ci_lo"], r["ac3_ci_hi"]), "n/a (offline)", fci(r["U"], r["U_ci_lo"], r["U_ci_hi"])])
o += table(["method", "n", "coverage", "precision when answered", "AC@1", "AC@3", "unsafe rate", "U (lambda=2)"], rows)
w("")
w("Paired U difference at lambda = 2, v4 minus each method on these cases (no multiplicity adjustment):")
w("")
o += table(["baseline", "n", "dU", "95% CI", "p (two-sided)"], [[r["baseline"], r["n"], f(r["dU_lam2"]), f"[{f(r['ci_lo'])}, {f(r['ci_hi'])}]", f(r["p_two_sided"], 4)] for r in common_u])
w("")
cv, cb, cc = common["v4"], common["baro"], common["circa"]
w(f"On the common cases v4 coverage {f(cv['coverage'])} and AC@1 {f(cv['ac1'])} are below BARO ({f(cb['coverage'])}, {f(cb['ac1'])}) and CIRCA ({f(cc['coverage'])}, {f(cc['ac1'])}); "
  f"v4 precision when answered is {f(cv['precision'])}. v4 minus CIRCA U diff is not significant (CI includes 0).")
w("")
w("Method inventory (`method_inventory.csv`):")
w("")
o += table(["method", "labels", "completed / 270", "among common", "notes"], [[r["method"], r["labels"], r["n_completed_of_270"], r["n_of_common"], r["notes"]] for r in inv])
w("")

# ================================================================== (c)
w("## 3. (c) Lambda sweep and break-even table: EXPLORATORY")
w("")
w("**Preregistration status: EXPLORATORY.** PREREG_V4 section 5 lists paired comparisons of v4 against every baseline and utility sensitivity at other lambda values as secondary/exploratory; "
  "the paired break-even lambda of v4 versus BARO is a post hoc analysis (`scripts/v4_extra_analysis.py`, written after the test results were seen) and is not part of any confirmatory family. "
  "The only confirmatory utility claim is H-B at lambda = 2 versus ALWAYS-ABSTAIN. Source: `artifacts/v4/analysis/test_extra/paired_vs_baro_sweep.csv`, `paired_vs_baro_breakeven.csv`.")
w("")
w("Paired difference D(lambda) = U_v4 - U_baseline (n = %d), 95%% cluster-bootstrap CI:" % n_all)
w("")
sw = {}
for r in sweep:
    sw.setdefault(float(r["lambda"]), {})[r["baseline"]] = r
lams = {0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0}
rows = []
for l in sorted(sw):
    if l not in lams:
        continue
    rows.append([f(l, 1)] + [fci(sw[l][b]["dU"], sw[l][b]["ci_lo"], sw[l][b]["ci_hi"]) if b in sw[l] else "n/a" for b in ("baro", "baro_cal")])
o += table(["lambda", "v4 - baro", "v4 - baro_cal"], rows)
w("")
w("Break-even lambda of the paired difference, lambda* = (dC - kappa dN) / dW with d = v4 minus baseline:")
w("")
o += table(["baseline", "n", "dC (sum)", "dW (sum)", "dU at lambda=0", "break-even lambda", "95% CI", "frac. resamples with a genuine crossing"],
           [[b, r["n"], f(r["dC_sum"], 0), f(r["dW_sum"], 0), f(r["dU_at_lambda0"]), f(r["break_even_lambda"], 2), f"[{f(r['ci_lo'], 2)}, {f(r['ci_hi'], 2)}]", f(r["frac_resamples_genuine_crossing"], 3)] for b, r in be.items()])
w("")
sb = sw[2.0]["baro"]
w(f"At the preregistered lambda = 2 the v4 minus BARO difference is {fci(sb['dU'], sb['ci_lo'], sb['ci_hi'])}: not significant. "
  f"The sign flips only below about lambda = {f(be['baro']['break_even_lambda'], 2)} (CI [{f(be['baro']['ci_lo'], 2)}, {f(be['baro']['ci_hi'], 2)}]). "
  "This says v4 is less costly than BARO only when wrong answers are penalised more heavily than about 1.5 correct answers; it does not say v4 diagnoses better. "
  "BARO answers every case, so its U falls with lambda; v4 trades accuracy and coverage for fewer wrong answers.")
w("")
w("Each method's own break-even lambda (utility equals zero; `main_table.csv`, descriptive):")
w("")
o += table(["method", "break-even lambda", "95% CI"], [[m, f(r["break_even_lambda"], 2), f"[{f(r['break_even_lambda_ci_lo'], 2)}, {f(r['break_even_lambda_ci_hi'], 2)}]"] for m, r in M.items() if m not in DISPLAY_SKIP])
w("")

# ================================================================== (d)
w("## 4. (d) Per-system and per-fault-type tables")
w("")
w("Source: `artifacts/v4/analysis/test/per_system.csv`, `per_fault.csv` (secondary, descriptive; 3 systems, 6 fault types, 15 cases per cell). "
  "Each cell: coverage / AC@1 / precision when answered. CIRCA covers only the cases it completed (see the n column in section 1).")
w("")
methods = [m for m in M if m not in DISPLAY_SKIP and not m.endswith("_cal") and m != "ALWAYS-ABSTAIN"]


def pivot(rows_, key):
    groups = sorted({r[key] for r in rows_})
    idx = {(r["method"], r[key]): r for r in rows_}
    out = []
    for m in methods:
        cells = []
        for g in groups:
            r = idx.get((m, g))
            cells.append("n/a" if r is None else f"{f(r['coverage'], 2)} / {f(r['ac1'], 2)} / {f(r['precision'], 2)}")
        out.append([m] + cells)
    n_per = {g: next(r["n"] for r in rows_ if r["method"] == "v4" and r[key] == g) for g in groups}
    return [f"{g} (n={n_per[g]})" for g in groups], out


h, rws = pivot(per_sys, "system")
w("By system (ob = Online Boutique, ss = Sock Shop, tt = Train Ticket):")
w("")
o += table(["method"] + h, rws)
w("")
h, rws = pivot(per_fault, "fault_type")
w("By fault type (`socket` is unseen in dev):")
w("")
o += table(["method"] + h, rws)
w("")
w(f"v4 Train Ticket: answered {fail['train_ticket_answered']} of {fail['train_ticket_n']}; unseen socket fault: answered {fail['socket_answered']} of {fail['socket_n']} ({fail['socket_correct']} correct; gold root in the ranking top-1 for {fail['socket_rank_top1_any']}).")
w("")

# ================================================================== (e)
w("## 5. (e) Abstention-gate table (v4, descriptive)")
w("")
w("Source: `artifacts/v4/analysis/test_extra/abstention_breakdown.csv` (`scripts/v4_abstention_breakdown.py`; recorded fields only, no pipeline recomputation; EXPLORATORY/descriptive). "
  "v4 has two abstention paths in code (empty candidate set; score below the calibrated threshold). Identifiability and corroboration are not gates in v4 (0 by construction). "
  "FCI-error cases are labelled but their abstention is still a score-below-threshold event.")
w("")
gate_cols = [c for c in abst[0] if c.startswith("gate:")]
hdr = ["by", "group", "n", "answered", "abstained"] + [c[5:] for c in gate_cols] + ["answered top-1 correct", "abstained, top-1 correct if answered"]
o += table(hdr, [[r["by"], r["group"], r["n"], r["answered"], r["abstained"]] + [r[c] for c in gate_cols] + [r["answered_top1_correct"], r["abstained_top1_correct_if_answered"]] for r in abst])
w("")
tot = next((r for r in abst if r["group"] == "ALL"), None)
if tot:
    w(f"Overall: {tot['answered']} answered, {tot['abstained']} abstained of {tot['n']}; of the abstained, {tot['gate:score below threshold']} are score below threshold and {tot['gate:FCI error']} carry an FCI error; none had an empty candidate set. "
      f"Would-be top-1 correct among abstained cases: {tot['abstained_top1_correct_if_answered']} of {tot['abstained']} (what the ranking would have got right had v4 answered; this is not a v4 result).")
w("")

# ================================================================== (f)
w("## 6. (f) Live-run summary (H-C): INCONCLUSIVE")
w("")
w(f"Source: `artifacts/v4/live/analysis/confirmatory/summary.json`, `hc_mcnemar.json`, `artifacts/v4/live/arm_breakdown.csv` (`scripts/v4_live_analyze.py`, `v4_hc_mcnemar.py`, `v4_live_arm_breakdown.py`). "
  f"**{runs_done} of {runs_planned} planned runs completed** ({n_tr} treated, {n_nl} null); {runs_excl} runs `pending`/excluded. Run order is seeded-random, so the {runs_done} are a random subset. Mean run time {f(summ['mean_run_s'], 1)} s.")
w("")
arms = summ["arms"]
o += table(["arm", "treated", "null", "accuracy", "coverage", "precision", "false-action (null)", "unsafe rate", "mean n_do", "U"],
           [[k, v["n_treated"], v["n_null"], f(v["accuracy"]), f(v["coverage"]), f(v["precision"]), f(v["false_action_rate_null"]), f(v["unsafe_rate"]), f(v["mean_n_do"], 2),
             fci(v["utility"], *v["utility_ci95"])] for k, v in arms.items()])
w("")


def cls_counts(key):
    c = Counter(r[key] for r in armb if r["null"].lower() != "true")
    return [c.get("abstained", 0), c.get("correct", 0), c.get("wrong", 0)]


w("Arm breakdown on the treated runs (`arm_breakdown.csv`):")
w("")
o += table(["arm", "abstained", "correct", "wrong"], [["A_OBS (observational)"] + cls_counts("obs"), ["B_INT (interventional)"] + cls_counts("int")])
w("")
n_do_pos = sum(1 for r in armb if float(r["n_do"]) > 0)
n_differ = sum(1 for r in armb if r["outcomes_differ"].lower() == "true")
n_do_tot = sum(float(r["n_do"]) for r in armb)
w(f"Probes ran (n_do > 0) in {n_do_pos} of {len(armb)} runs ({f(n_do_tot, 0)} probes); the two arms produced different outcomes in {n_differ} of {len(armb)} runs.")
w("")
w("Exact McNemar (B_INT vs A_OBS correct-root, treated pairs):")
w("")
o += table(["treated pairs", "A_OBS only correct (b)", "B_INT only correct (c)", "both", "neither", "discordant", "p one-sided (int > obs)", "p two-sided"],
           [[hc["n_treated_pairs"], hc["b_obs_only_correct"], hc["c_int_only_correct"], hc["both_correct"], hc["neither_correct"], hc["n_discordant"], f(hc["p_one_sided_int_gt_obs"]), f(hc["p_two_sided"])]])
w("")
pb = summ["paired_B_INT_vs_A_OBS"]
w(f"Paired bootstrap accuracy difference {f(pb['bootstrap_diff_accuracy']['mean'])} CI [{f(pb['bootstrap_diff_accuracy']['ci95'][0])}, {f(pb['bootstrap_diff_accuracy']['ci95'][1])}]. "
  f"Unsafe-rate non-inferiority (margin {f(pb['unsafe_noninferiority']['margin'])}): diff {f(pb['unsafe_noninferiority']['diff_int_minus_obs'])}, upper 97.5% {f(pb['unsafe_noninferiority']['upper97.5'])}, non-inferior = {pb['unsafe_noninferiority']['noninferior']} "
  f"(vacuous: both arms nearly always abstain, coverage {f(arms['A_OBS']['coverage'])}). "
  f"Uncorrected H-C supported = {pb['h_c_supported']}. With zero discordant pairs the exact test carries no information (p = 1 by convention): H-C is neither supported nor refuted, "
  "and the data cannot show that interventions help or do not help. Interventions are not shown to help.")
w("")
w(f"Passed to the Holm family: `--hc-p {f(hc['p_one_sided_int_gt_obs'])}` (read from `hc_mcnemar.json`); H-C Holm one-sided p = {f(conf['H-C']['p_holm_one_sided'])}, reject = {conf['H-C']['reject_at_0.025_holm_one_sided']}.")
w("")
w("Live-dev (20 runs, used for design; not evidence), `live/analysis/live_dev/summary.json`:")
w("")
ld = live_dev["arms"]
o += table(["arm", "treated", "null", "accuracy", "coverage", "false-action (null)", "mean n_do", "U"],
           [[k, v["n_treated"], v["n_null"], f(v["accuracy"]), f(v["coverage"]), f(v["false_action_rate_null"]), f(v["mean_n_do"], 2), f(v["utility"])] for k, v in ld.items()])
w("")

# ================================================================== (g)
w("## 7. (g) Ablations and tuning logs that exist (dev only, spent data; not evidence for any claim)")
w("")
w(f"* **v4 dev/calibration configurations** (`artifacts/v4/config_log.jsonl`, `report/ablation_v4_dev.csv`): {len(v4_cfg)} config records ({len(v4_cfg)} + 1 `gate_definition` = {len(cfg_v4)} lines), "
  f"{len({r['config_id'] for r in v4_cfg})} distinct config ids, of which {v4_dups} records repeat an earlier record with identical content except the timestamp (re-runs of the same calibration a minute or so later), i.e. {len(v4_cfg) - v4_dups} distinct records. "
  f"Frozen config `{frozen.get('config_id', 'n/a')}`. "
  "Records cover the headline grid plus ablation variants (topology, prefilter, drift, robust FCI, abstain mode, weights, C, k); drift correction is off in the frozen config.")
w(f"* **Baseline configurations** (`artifacts/v4/baseline_config_log.jsonl`, `report/ablation_baselines_dev.csv`): {len(cfg_bl) + 0} lines = {len(bl_cfg)} config rows + {bl_notes} note; "
  f"{sum(bl_distinct.values())} distinct baseline configs: " + ", ".join(f"{m} {bl_distinct[m]} ({bl_rows[m]} rows)" for m in sorted(bl_rows)) +
  f"; {bl_dups} rows repeat an earlier row except the timestamp (duplicate `--finalize` jobs; see deviations).")
w(f"* **Live-dev configurations** (`artifacts/v4/live/config_log.jsonl`, `report/ablation_live_dev.csv`): {len(cfg_live)} config records, {live_distinct} distinct ids, on {live_dev['arms']['A_OBS']['n_treated'] + live_dev['arms']['A_OBS']['n_null']} live-dev runs; in-sample abstainer fit.")
w("")
w("Search-effort asymmetry: v4 has %d logged config records (%d distinct config ids) versus at most %d distinct configs for any single baseline; best-of-grid on dev is optimistic for v4 and the baselines are if anything under-tuned." % (len(v4_cfg), len({r["config_id"] for r in v4_cfg}), max(bl_distinct.values())))
w("")
w("Dev-split main numbers (255 dev cases, RCAEval RE1; spent data used for design, `analysis/dev/main_table.csv`):")
w("")
o += table(["method", "n", "coverage", "precision", "AC@1", "U (lambda=2)"],
           [[m, r["n"], f(r["coverage"]), f(r["precision"]), f(r["ac1"]), f(r["U"])] for m, r in dev_main.items() if m in ("v4", "V3-OBS", "baro", "B0-EARLIEST-TOPO", "ALWAYS-ABSTAIN")])
w("")
w("Live-dev abstainer / override variants (`report/ablation_live_dev.csv`, in-sample):")
w("")
o += table(["config", "abstainer", "B_INT accuracy", "B_INT coverage", "B_INT n_do", "B_only_correct", "A_only_correct"],
           [[r["config_id"], r["abstainer"], f(r["in_sample.B_INT.accuracy"]), f(r["in_sample.B_INT.coverage"]), f(r["in_sample.B_INT.n_do"], 2), r["in_sample.B_only_correct"], r["in_sample.A_only_correct"]] for r in abl_live])
w("")

# ================================================================== (h)
w("## 8. (h) Claim -> script -> artifact map")
w("")
claims = [
    ("H-A (i) coverage v4 > V3-OBS: FAILED", f"diff {f(HA['coverage_diff']['diff'])}", "`scripts/v4_analyze.py --split test`", "`analysis/test/confirmatory.json`, `paired.csv`"),
    ("H-A (ii) AC@1 v4 > V3-OBS: FAILED", f"diff {f(HA['ac1_diff']['diff'])}", "same", "same"),
    ("H-A (iii) zero SubgraphTooLargeError", f"v4 {conf['subgraph_too_large']['counts']['v4']}, V3-OBS {conf['subgraph_too_large']['counts']['V3-OBS']}; v4 abstains {fail['n_abstain']}/{fail['n_v4_cases']}", "`scripts/v4_report.py`", "`report/failure_summary.json`"),
    ("H-B U > 0 at lambda=2 vs ALWAYS-ABSTAIN: HOLDS (abstention-driven)", f"U diff {f(HB['U_diff']['diff'])}, Holm p {f(HB['p_holm_one_sided'], 4)}", "`scripts/v4_analyze.py --split test`", "`analysis/test/confirmatory.json`, `main_table.csv`"),
    ("H-C: INCONCLUSIVE", f"{runs_done}/{runs_planned} runs, b={hc['b_obs_only_correct']}, c={hc['c_int_only_correct']}, p={f(hc['p_one_sided_int_gt_obs'])}", "`scripts/v4_live_analyze.py`, `v4_hc_mcnemar.py`, `v4_live_arm_breakdown.py`", "`live/analysis/confirmatory/summary.json`, `hc_mcnemar.json`, `live/arm_breakdown.csv`"),
    ("v4 vs V3-OBS utility (secondary)", f"U diff {f(paired['V3-OBS']['U_diff'])} CI {paired['V3-OBS']['U_ci']}", "`scripts/v4_analyze.py --split test`", "`analysis/test/paired.csv`"),
    ("v4 vs BARO utility at lambda=2 (secondary, not significant)", f"U diff {f(paired['baro']['U_diff'])} CI {paired['baro']['U_ci']}", "same", "`analysis/test/paired.csv`"),
    ("v4 vs BARO break-even lambda (EXPLORATORY)", f"{f(be['baro']['break_even_lambda'], 2)} [{f(be['baro']['ci_lo'], 2)}, {f(be['baro']['ci_hi'], 2)}]", "`scripts/v4_extra_analysis.py`", "`analysis/test_extra/paired_vs_baro_*.csv`"),
    ("Common-222 comparison incl. CIRCA (EXPLORATORY)", f"v4 U {f(common['v4']['U'])} vs CIRCA {f(common['circa']['U'])}", "`scripts/v4_extra_analysis.py`", "`analysis/test_extra/common_circa_table.csv`, `common_circa_paired_U.csv`"),
    ("Abstention gates (descriptive)", f"{tot['abstained'] if tot else 'n/a'} abstained; {tot['gate:score below threshold'] if tot else 'n/a'} score below threshold", "`scripts/v4_abstention_breakdown.py`", "`analysis/test_extra/abstention_breakdown.csv`"),
    ("Method inventory (descriptive)", f"{len(inv)} rows", "`scripts/v4_extra_analysis.py`", "`analysis/test_extra/method_inventory.csv`"),
    ("Per-system / per-fault tables (secondary)", f"v4 TT answered {fail['train_ticket_answered']}/{fail['train_ticket_n']}", "`scripts/v4_analyze.py --split test`", "`analysis/test/per_system.csv`, `per_fault.csv`"),
    ("Config counts (transparency)", f"v4 {len(v4_cfg)}, baselines {sum(bl_distinct.values())} distinct, live {len(cfg_live)}", "`scripts/v4_report.py`", "`config_log.jsonl`, `baseline_config_log.jsonl`, `live/config_log.jsonl`, `report/ablation_*.csv`"),
    ("Runtime / cost", f"v4 {f(runtime['v4']['runtime_mean_s'], 2)} s per case", "`scripts/v4_report.py`", "`report/runtime_cost.csv`"),
]
o += table(["claim", "value", "script", "artifact (under artifacts/v4/)"], [list(c) for c in claims])
w("")
w("Regenerate everything from the per-case artifacts: `make reproduce-v4` (or `bash scripts/reproduce_v4.sh [OUT]`).")
w("")

# ================================================================== (i)
w("## 9. (i) Deviations from the preregistration")
w("")
w("PREREG_V4 (`docs/PREREG_V4.md`, tag `prereg-v4`) and the frozen files in `artifacts/v4/freeze_hashes.json` were not modified. The following deviations happened and are reported in full:")
w("")
w(f"1. **Live matrix stopped early: {runs_done} of {runs_planned} planned runs** ({n_tr} treated, {n_nl} null; {runs_excl} `pending`). Stopped by user decision under time pressure, between runs (no run cut mid-way). "
  f"The preregistered power analysis no longer applies. H-C is inconclusive under the preregistered rule (not supported; not a demonstrated failure and not a positive result), is judged independently of H-A and H-B (PREREG section 6, item 4), and enters the Holm family with the scripted p = {f(hc['p_one_sided_int_gt_obs'])} (`--hc-p`).")
w(f"2. **CIRCA scored on {n_circa} of {n_all} cases** ({int(v4['n']) - n_circa} missing; job killed for time, so the cases reached follow the run order, not outcomes). CIRCA rows use the {n_circa}-case subset; the common-case table is exploratory.")
w("3. **The live matrix overlapped the CIRCA test tail.** Both ran on the same 16-CPU host at the same time; recorded host load stayed low (`artifacts/v4/live/matrix/manifest.json`, `load_high` false). Impact on timing-sensitive live measurements is assumed small, not shown.")
w("4. **Premature podman cleanup.** The podman/testbed cleanup ran before the item-2 analysis had finished. The analyses use per-case artifacts only and need no testbed, so no result is affected; no new method run was done on RE2 or live afterwards.")
w(f"5. **Config-log duplicate rows.** `baseline_config_log.jsonl` contains {bl_dups} rows that repeat an earlier row except for the timestamp (E-Diagnosis rows written 3x by duplicate watcher `--finalize` jobs); distinct baseline configs are {sum(bl_distinct.values())}. `config_log.jsonl` (v4) has {v4_dups} of its {len(v4_cfg)} records repeating an earlier record except for the timestamp (re-runs), which corrects the earlier statement in OPEN_FLAWS item 36 that it had no duplicate rows (that check compared timestamps too). Distinct v4 records: {len(v4_cfg) - v4_dups}; distinct config ids: {len({r['config_id'] for r in v4_cfg})}.")
w("6. **No crash/retry ledger** exists under `artifacts/v4/test` (v4 had %d FCI ValueError cases, recorded as method errors = abstention, n_error 0)." % fail["fci_status"].get("ERR:ValueError", 0))
w("7. **Post hoc analyses** (common-222, v4-vs-BARO sweep and break-even, abstention-gate breakdown, method inventory, arm breakdown, scripted McNemar) were written after the test and live results were seen; all are labelled exploratory/descriptive and none enters a confirmatory family. "
  "`scripts/v4_report.py`, the extra scripts and the docs are not in `freeze_hashes.json`; they only read artifacts.")
w(f"8. **Sieve** was not obtainable (`docs/V4_SIEVE.md`); excluded from all tables. RCD and CIRCA ran a single default config (compute limit).")
w("9. **Credential exposure** (VM password in an agent transcript) is a process issue recorded in `docs/OPEN_FLAWS.md` items 29 and 38; it does not touch results.")
w("")

# ================================================================== provenance
# ================================================================== (j) selective prediction (EXPLORATORY)
SEL = GEN / "analysis" / "test_selective"
sel_tab = OrderedDict((r["method"], r) for r in rcsv(SEL / "selective_table.csv"))
sel_pair = OrderedDict((r["baseline"], r) for r in rcsv(SEL / "paired_v4_minus.csv"))
sel_sing = OrderedDict((r["labels"], r) for r in rcsv(SEL / "single_operating_points.csv"))
cbaro = rj(SEL / "calibrated_baro_construction.json")
cfgc = rcsv(X / "config_counts.csv")


def ci3(r, k):
    return fci(r[k], r[k + "_lo"], r[k + "_hi"])


def pci(r, k):
    return f"{f(r[k + '_diff'])} [{f(r[k + '_lo'])}, {f(r[k + '_hi'])}]"


def excl0(r, k):          # CI excludes 0 (diff sign agnostic)
    return (float(r[k + "_lo"]) > 0) or (float(r[k + "_hi"]) < 0)


CONS = "BEST-OF-OTHERS per resample (conservative)"
BAROC = "BARO (cal. score)"
acc_best = max((m for m in sel_pair if m != CONS), key=lambda m: float(sel_pair[m]["sel_acc_matched_diff"]) * -1)   # baseline with the highest matched accuracy = smallest v4 diff
aurc_best = max((m for m in sel_pair if m != CONS), key=lambda m: float(sel_pair[m]["AURC_diff"]))                  # lowest baseline AURC = largest (least negative) v4 diff
# claim 5 survives only if v4 beats every individual baseline AND the conservative best-of-others on matched accuracy, and AURC (full range) is better with CI excluding 0 vs the best baseline
c5_ok = (all(float(r["sel_acc_matched_lo"]) > 0 for r in sel_pair.values())
         and float(sel_pair[aurc_best]["AURC_hi"]) < 0 and float(sel_pair[CONS]["AURC_hi"]) < 0)
sc_v4 = sel_tab["v4"]
curves = rcsv(SEL / "risk_coverage_curves.csv")


def curve_at(m, cv):
    return next(float(r["sel_acc"]) for r in curves if r["method"] == m and abs(float(r["coverage"]) - cv) < 1e-9)


_cgrid = sorted({float(r["coverage"]) for r in curves})
cross_cov = next((cv for cv in _cgrid if cv > 72 / 270 + 1e-9 and curve_at(BAROC, cv) >= curve_at("v4", cv)), None)
w("## 10. (j) EXPLORATORY: selective-prediction quality at matched coverage (existing per-case results; no method run, no retuning)")
w("")
w("**Label: EXPLORATORY, post hoc** (`scripts/v4_selective_prediction.py`, not in `freeze_hashes.json`, written after the RE2 results were seen). Not in the preregistration; no multiplicity adjustment. "
  "Methods with complete 270/270 per-case results and a usable confidence score are ordered by that score; error = the method's top-1 is not the true root. "
  "Matched coverage = v4's coverage, 72/270 = 0.267 (the k = round(0.267 n) most confident cases in every bootstrap resample). AURC = mean over k = 1..n of the error rate among the k most confident cases (lower is better); "
  "AURC up to 0.267 averages k only up to the matched coverage. 95% percentile CIs, cluster bootstrap (system x fault_type, 18 clusters), B = 10000, seed 7, same resamples for paired differences. Ties in scores are broken by a fixed seeded per-case key.")
w("")
w("Scores used: v4 = its own calibrated abstain score; BARO, RCD, MicroRCA = `abstain_score` of the `_cal` arm applied to the raw method's ranking (rankings identical, checked); B0-EARLIEST = score of B0-EARLIEST-ABSTAIN on its ranking; "
  "BARO raw = BARO's own uncalibrated top-1 service score. RCD has no ranking for 9 cases (placed last). "
  f"**Single operating point only** (no usable score): V3-OBS (score is the constant 1.0 whenever it answers), B0-EARLIEST-TOPO (5-level heuristic, no abstainer), E-Diagnosis (calibrated score constant, never answers), ALWAYS-ABSTAIN. "
  f"CIRCA is excluded (222 of 270 cases; `_cal` always abstains). ORACLE-ROOT is an upper bound, not a comparator.")
w("")
w("Selective accuracy (precision of the top-1 answer) at matched coverage 0.267, and AURC, per method:")
w("")
o += table(["method", "n scored", "selective accuracy at coverage 0.267", "AURC (lower better)", "AURC up to coverage 0.267"],
           [[m, r["n_scored"], ci3(r, "sel_acc_matched"), ci3(r, "AURC"), ci3(r, "AURC_cov_le_matched")] for m, r in sel_tab.items()])
w("")
w("Paired difference v4 minus method (same resamples). For selective accuracy positive favours v4; for AURC negative favours v4. CI excluding 0 is marked in the last column.")
w("")
o += table(["v4 minus", "sel. acc. at 0.267", "AURC", "AURC up to 0.267", "CI excludes 0 (acc / AURC / AURC<=0.267)"],
           [[m, pci(r, "sel_acc_matched"), pci(r, "AURC"), pci(r, "AURC_cov_le_matched"),
             " / ".join("yes" if excl0(r, k) else "NO" for k in ("sel_acc_matched", "AURC", "AURC_cov_le_matched"))] for m, r in sel_pair.items()])
w("")
w(f"The last row compares v4 with the best of the other scored methods taken inside each resample (max accuracy / min AURC); it is conservative (the max of noisy estimates is biased upward for the baselines) but it is the comparison that does not pick the best baseline after seeing the data. "
  f"The baseline with the highest matched-coverage accuracy by point estimate is {acc_best} (accuracy {f(sel_tab[acc_best]['sel_acc_matched'])}, CI [{f(sel_tab[acc_best]['sel_acc_matched_lo'])}, {f(sel_tab[acc_best]['sel_acc_matched_hi'])}], a noisy estimate); the lowest AURC is {aurc_best} ({f(sel_tab[aurc_best]['AURC'])}).")
w("")
v4s, bs = sel_sing["v4"], sel_sing["baro_cal"]
w(f"Own operating points (single points, `single_operating_points.csv`): v4 answers {v4s['n_answered']} cases with precision {fci(v4s['precision'], v4s['precision_lo'], v4s['precision_hi'])}; "
  f"BARO_cal answers {bs['n_answered']} with precision {fci(bs['precision'], bs['precision_lo'], bs['precision_hi'])}; "
  f"V3-OBS answers {sel_sing['V3-OBS']['n_answered']} (coverage {f(sel_sing['V3-OBS']['coverage'])}) with precision {fci(sel_sing['V3-OBS']['precision'], sel_sing['V3-OBS']['precision_lo'], sel_sing['V3-OBS']['precision_hi'])}; "
  f"B0-EARLIEST-ABSTAIN {sel_sing['B0-EARLIEST-ABSTAIN']['n_answered']} cases, precision {f(sel_sing['B0-EARLIEST-ABSTAIN']['precision'])}. "
  f"A score-less method cannot be thinned to a lower coverage except at random, which leaves its precision unchanged in expectation (V3-OBS {f(sel_sing['V3-OBS']['precision'])}), so v4 at 0.267 is above V3-OBS's single point by construction of the comparison, not because V3-OBS was matched.")
w("")
w("Figures (PNG+SVG, from `scripts/v4_make_figs.py`, EXPLORATORY): `artifacts/v4/report/figs/risk_coverage.{png,svg}` (risk-coverage curves, bands for v4 and BARO_cal), `artifacts/v4/report/figs/utility_vs_lambda.{png,svg}` (U(lambda): v4, BARO raw, BARO_cal, V3-OBS, ALWAYS-ABSTAIN; `analysis/test_selective/util_vs_lambda.csv`).")
w("")
w("### 10.1 Verdict on claim (5), 'selective-prediction quality'")
w("")
if c5_ok:
    w("**Claim (5) holds in the exploratory sense:** v4 beats every individual baseline and the per-resample best-of-others at matched coverage, and over the full risk-coverage curve, with CIs excluding 0.")
else:
    w(f"**v4 does NOT hold up under the conservative comparison; claim (5) 'selective-prediction quality' is REMOVED from the allowed claims.** "
      f"v4 is ahead by point estimate of every baseline on all three measures, and at matched coverage 0.267 its selective accuracy exceeds that of each single baseline with a CI that excludes 0 "
      f"(vs {BAROC}: {pci(sel_pair[BAROC], 'sel_acc_matched')}; vs {acc_best}: {pci(sel_pair[acc_best], 'sel_acc_matched')}). But: "
      f"(i) against the best of the other methods inside each resample the matched-coverage difference is {pci(sel_pair[CONS], 'sel_acc_matched')}, which {'excludes' if excl0(sel_pair[CONS], 'sel_acc_matched') else 'includes'} 0; "
      f"(ii) over the whole risk-coverage curve, AURC v4 minus {BAROC} is {pci(sel_pair[BAROC], 'AURC')} ({'excludes' if excl0(sel_pair[BAROC], 'AURC') else 'includes'} 0) and vs the per-resample best {pci(sel_pair[CONS], 'AURC')} ({'excludes' if excl0(sel_pair[CONS], 'AURC') else 'includes'} 0); "
      f"(iii) the risk-coverage curve (`risk_coverage_curves.csv`) shows the v4 advantage is confined to lower coverage: at coverage 1.0 v4's top-1 accuracy is {f(curve_at('v4', 1.0))} against {f(curve_at('BARO (raw top-1 score)', 1.0))} for BARO, "
      f"and BARO's calibrated-score curve is at or above v4's from coverage {cross_cov if cross_cov is not None else 'n/a'} on; the matched point 0.267 is v4's own operating point; "
      f"(iv) 18 clusters make every CI wide, tuning budgets were unequal and favour v4 (section 11), and the analysis is post hoc. "
      f"What remains is descriptive (claim 1): when v4 answers it is almost always right ({fci(v4s['precision'], v4s['precision_lo'], v4s['precision_hi'])} at coverage {f(v4s['coverage'])}).")
w("")
w("### 10.2 How the 'calibrated BARO' arm (`baro_cal`) was built")
w("")
w(f"`baro_cal` is BARO's unchanged ranking (RCAEval implementation, config `{cbaro['config_id']}`: {cbaro['params']}) plus an abstainer, built by the same procedure as v4's abstainer "
  f"({cbaro['calibrator']}). Features (label-free, from BARO's own output): {', '.join(cbaro['features'])}. An L2 logistic regression (C = {f(cbaro['abstainer_C'], 1)}) predicts 'top-1 correct'; the answer threshold {f(cbaro['abstainer_threshold'], 6)} maximises mean utility "
  f"(lambda = 2, kappa = 0.05) on the calibration split (calib utility {f(cbaro['calib_utility'])}).")
w("")
w(f"* **Data that fitted the calibration:** the calibration split only, {cbaro['n_calib']} cases of suite {'/'.join(cbaro['split_suites']['calib'])} (labelled, group-level seeded subset of RE1, disjoint from dev). The abstainer's coefficients and threshold were fitted there.")
w(f"* **Config selection:** among {cbaro['n_configs_tried']} BARO configs, the one with maximum calibrated-abstention utility on the dev split ({cbaro['n_dev']} labelled {'/'.join(cbaro['split_suites']['dev'])} cases; dev utility {f(cbaro['dev_cal']['mean_U'])}, coverage {f(cbaro['dev_cal']['coverage'])}, precision {f(cbaro['dev_cal']['precision_on_answered'])}) was chosen (`{cbaro['selection_rule']}`).")
w(f"* **Test labels used: {'yes' if cbaro['test_labels_used'] else 'no'}.** On RE2 the frozen abstainer is applied unchanged ({cbaro['test_application']}; chosen-config sha256 `{cbaro['frozen_config_sha256']}`, listed in `artifacts/v4/baselines_frozen_config.json`). The RE2 test labels enter only the scoring.")
w("* **Caveats:** calibration and dev are RE1, applied to RE2 (distribution shift, same for v4); BARO's raw scores are very heavy-tailed, the standardised features carry that into the logistic score; the abstainer's objective is utility at lambda = 2, so it abstains on most cases (RE2 coverage "
  f"{f(sel_sing['baro_cal']['coverage'])}). `baro_cal` is therefore a fair 'same abstention machinery' comparator, not a tuned-for-precision one. Its tuning budget was {cbaro['n_configs_tried']} configs (section 11).")
w("")
# ================================================================== (k) config counts
w("## 11. Tuning-budget asymmetry (distinct configurations tried per method)")
w("")
w("Counted from the append-only logs by `scripts/v4_config_counts.py` (rows identical after dropping timestamp and commit are one record; a distinct config is a distinct `config_id`), no run repeated. "
  "**The tuning budgets were unequal and favour v4**: v4 had many dev/calibration configurations and ablation variants, the baselines few or only the default, and v4 additionally tuned its abstention (C, weights, topology, prefilter). Comparisons against baselines therefore overstate v4's advantage to an unknown extent.")
w("")
o += table(["method", "log rows", "distinct records", "distinct configs", "source", "note"], [[r["method"], r["log_rows"], r["distinct_records"], r["distinct_configs"], r["source"], r["note"]] for r in cfgc])
w("")
bl_sum = sum(int(r["distinct_configs"]) for r in cfgc if r["source"] == "baseline_config_log.jsonl")
w(f"v4: {cfgc[0]['distinct_configs']} distinct config ids ({cfgc[0]['distinct_records']} distinct records after dedupe of {cfgc[0]['log_rows']} rows); logged baseline configs (BARO, MicroRCA, E-Diagnosis, RCD, CIRCA): {bl_sum} in total, at most {max(int(r['distinct_configs']) for r in cfgc if r['source'] == 'baseline_config_log.jsonl')} for any one baseline.")
w("")

w("### 11.1 Claim map additions (sections 10 and 11)")
w("")
o += table(["claim", "value", "script", "artifact (under artifacts/v4/)"], [
    ["Selective accuracy at matched coverage, v4 minus BARO_cal (EXPLORATORY)", pci(sel_pair[BAROC], "sel_acc_matched"), "`scripts/v4_selective_prediction.py`", "`analysis/test_selective/paired_v4_minus.csv`"],
    ["AURC v4 minus BARO_cal (EXPLORATORY)", pci(sel_pair[BAROC], "AURC"), "same", "same"],
    ["Selective-prediction quality (claim 5)", "holds" if c5_ok else "REMOVED (CI includes 0 vs best-of-others / over full curve)", "same", "same"],
    ["Calibrated-BARO construction", f"calib n={cbaro['n_calib']} RE1, test labels used: {'yes' if cbaro['test_labels_used'] else 'no'}", "`scripts/v4_selective_prediction.py`", "`analysis/test_selective/calibrated_baro_construction.json`"],
    ["Distinct configs per method", f"v4 {cfgc[0]['distinct_configs']}; BARO {cfgc[1]['distinct_configs']}, MicroRCA {cfgc[2]['distinct_configs']}, E-Diagnosis {cfgc[3]['distinct_configs']}, RCD {cfgc[4]['distinct_configs']}, CIRCA {cfgc[5]['distinct_configs']}", "`scripts/v4_config_counts.py`", "`analysis/test_extra/config_counts.csv`"],
    ["Figures", "risk-coverage; utility vs lambda", "`scripts/v4_make_figs.py`", "`report/figs/*.png`, `*.svg`"]])
w("")

# ================================================================== CLAIMS.md (generated)
sw = [r for r in sweep if r["baseline"] == "baro"]
first_sig = next((r for r in sw if float(r["ci_lo"]) > 0), None)
cu_baro = next(r for r in common_u if r["baseline"] == "baro")
v4p = v4
C = []
cw = C.append
cw("# RIFT v4: claims register (generated; do not hand-edit)")
cw("")
cw("Generated by `scripts/v4_make_results_md.py` from the artifacts (`make reproduce-v4` regenerates and checks it). Scope labels: **preregistered** (confirmatory family in `docs/PREREG_V4.md`), **exploratory** (post hoc, no multiplicity control), **descriptive** (counts/rates, no hypothesis test). "
   "All CIs are 95% cluster-bootstrap (system x fault_type, 18 clusters, B = 10000, seed 7). Full numbers and caveats: `docs/RESULTS_FOR_PAPER.md`.")
cw("")
cw("## Allowed claims")
cw("")
cw("| # | claim | scope | numbers | script | artifact (under `artifacts/v4/`) |")
cw("|---|---|---|---|---|---|")
cw(f"| 1 | When v4 answers it is almost always right (few wrong answers); it answers only a minority of cases | descriptive | precision {fci(v4p['precision'], v4p['precision_ci_lo'], v4p['precision_ci_hi'])} at coverage {fci(v4p['coverage'], v4p['coverage_ci_lo'], v4p['coverage_ci_hi'])}; wrong-answer rate {f(v4p['wrong_rate'])} of all cases | `scripts/v4_analyze.py` | `analysis/test/main_table.csv` |")
cw(f"| 2 | v4 has higher utility than always-abstaining at lambda = 2, kappa = 0.05 (H-B). The benefit comes from abstention (answering rarely and correctly), not from better ranking | preregistered (H-B) | U diff {f(HB['U_diff']['diff'])}, Holm one-sided p {f(HB['p_holm_one_sided'], 4)} (v4 U {f(v4p['U'])} vs 0) | `scripts/v4_analyze.py --split test` | `analysis/test/confirmatory.json`, `main_table.csv` |")
cw(f"| 3 | v4 never abstains because of SubgraphTooLargeError (V3-OBS does on 90 cases) | descriptive | v4 {conf['subgraph_too_large']['counts']['v4']} vs V3-OBS {conf['subgraph_too_large']['counts']['V3-OBS']}; v4 still abstains on {fail['n_abstain']} of {fail['n_v4_cases']} cases | `scripts/v4_report.py` | `report/failure_summary.json`, `analysis/test/confirmatory.json` |")
sig_txt = (f"the paired utility difference's CI first excludes 0 at lambda = {f(first_sig['lambda'], 2)}" if first_sig else "the paired utility difference's CI includes 0 at every lambda on the grid 0..5")
cw(f"| 4 | v4 has higher mean utility than (raw) BARO at lambda above the paired break-even lambda, and on the common-222 case set. **Point estimates; not significant at lambda = 2 on all 270 cases** | EXPLORATORY | break-even lambda {f(be['baro']['break_even_lambda'], 2)} [{f(be['baro']['ci_lo'], 2)}, {f(be['baro']['ci_hi'], 2)}]; at lambda = 2 on 270: dU {f(paired['baro']['U_diff'])} [{paired['baro']['U_ci'].replace('..', ', ')}] (includes 0); {sig_txt}; common-222 (CIRCA-completed cases), lambda = 2: dU {f(cu_baro['dU_lam2'])} [{f(cu_baro['ci_lo'])}, {f(cu_baro['ci_hi'])}] | `scripts/v4_extra_analysis.py` | `analysis/test_extra/paired_vs_baro_breakeven.csv`, `paired_vs_baro_sweep.csv`, `common_circa_paired_U.csv` |")
if c5_ok:
    cw(f"| 5 | v4 has better selective-prediction quality (risk-coverage) than the baselines | EXPLORATORY | selective accuracy at coverage 0.267, v4 minus BARO_cal {pci(sel_pair[BAROC], 'sel_acc_matched')}; AURC {pci(sel_pair[BAROC], 'AURC')} | `scripts/v4_selective_prediction.py` | `analysis/test_selective/paired_v4_minus.csv` |")
else:
    cw(f"| 5 | ~~v4 has better selective-prediction quality than the baselines~~ **REMOVED**: B did not confirm it (EXPLORATORY analysis). v4 minus per-resample best-of-others at matched coverage 0.267: {pci(sel_pair[CONS], 'sel_acc_matched')}; AURC v4 minus BARO_cal {pci(sel_pair[BAROC], 'AURC')}, vs best-of-others {pci(sel_pair[CONS], 'AURC')}; CIs include 0 | withdrawn | see `docs/RESULTS_FOR_PAPER.md` section 10.1 | `scripts/v4_selective_prediction.py` | `analysis/test_selective/paired_v4_minus.csv`, `selective_table.csv`, `report/figs/risk_coverage.png` |")
cw("")
cw("## NOT claimed")
cw("")
cw(f"* **Better accuracy or coverage than BARO or V3-OBS.** v4 AC@1 {f(v4p['ac1'])} vs BARO {f(baro['ac1'])} and V3-OBS {f(v3['ac1'])}; coverage {f(v4p['coverage'])} vs BARO {f(baro['coverage'])} and V3-OBS {f(v3['coverage'])} (H-A coverage diff {f(HA['coverage_diff']['diff'])}, AC@1 diff {f(HA['ac1_diff']['diff'])} vs V3-OBS).")
cw("* **An unqualified 'better method'.** v4's utility advantage over always-abstain is abstention-driven, its advantage over BARO is exploratory, lambda-dependent and not significant at lambda = 2 on all 270 cases, and its tuning budget was larger than any baseline's (`docs/RESULTS_FOR_PAPER.md` section 11).")
cw(f"* **H-A.** FAILED (coverage and AC@1 both lower than V3-OBS; zero SubgraphTooLargeError holds but is the only part).")
cw(f"* **H-C (interventions help).** INCONCLUSIVE: {runs_done} of {runs_planned} live runs, {hc['n_discordant']} discordant pairs, p = {f(hc['p_one_sided_int_gt_obs'])}; neither supported nor refuted.")
cw("* **Selective-prediction quality (claim 5)**: " + ("not applicable (holds)." if c5_ok else "withdrawn, see row 5."))
cw("* **Anything about RE3 or other datasets, or live-testbed superiority.**")
cw("")
Path(a.claims_out).parent.mkdir(parents=True, exist_ok=True)
Path(a.claims_out).write_text("\n".join(C) + "\n")

w("## 12. Provenance and reproducibility")
w("")
w(f"* Dataset hashes: {data_sums_info}.")
w(f"* Per-case artifact tree hash, `artifacts/v4/test/` ({n_test_files} files): `{tests_hash}` (sha256 over sorted `relpath<TAB>sha256` lines).")
w(f"* Per-case artifact tree hash, `artifacts/v4/live/matrix/` ({n_matrix_files} files): `{matrix_hash}`.")
w(f"* `artifacts/v4/freeze_hashes.json` sha256 `{freeze_sha}` ({n_frozen} frozen files); `artifacts/v4/splits/split_manifest.json` sha256 `{split_sha}`.")
w(f"* `artifacts/v4/environment.json` (sha256 `{sha(ART / 'environment.json')}`): Python {env['python'].split()[0]}, causal-learn {env['causal_learn']}, platform {env['platform']}, {len(env['pip_freeze'])} pinned packages (see the file for the full list).")
w("* Analysis settings: B = 10000, seed 7, lambda = 2, kappa = 0.05; Python 3.11 venv for the analysis scripts, Python 3.9 venv for method runs (not re-run here).")
w("* Reproduce: `make reproduce-v4 OUT=artifacts/v4/reproduced` (reads per-case artifacts only; no method is re-run; diffs the key outputs against the committed ones).")
w("")
Path(a.out).parent.mkdir(parents=True, exist_ok=True)
Path(a.out).write_text("\n".join(o) + "\n")
print(f"wrote {a.out} ({len(o)} lines)")
