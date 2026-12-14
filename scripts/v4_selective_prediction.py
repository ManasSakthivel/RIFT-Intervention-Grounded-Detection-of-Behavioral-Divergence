#!/usr/bin/env python3
"""EXPLORATORY (post hoc) selective-prediction analysis of the EXISTING RE2 per-case results (no method is run, no retuning).

For every method with complete 270/270 per-case results and a usable confidence score: risk-coverage curve, selective accuracy (precision of the
top-1 answer) at coverage matched to v4 (72/270 = 0.267), area under the risk-coverage curve (AURC), each with 95% cluster-bootstrap CIs
(clusters = system x fault_type, B = 10000, seed 7, same Boot class as scripts/v4_analyze.py), and paired v4-minus-X differences on the same
resamples.  Methods without a usable score get a single operating point.  Also U(lambda) per method (v4 / BARO / always-abstain ...) and the
construction record of the "calibrated BARO" arm (read from the frozen config artifacts).

Definitions.  Error of a case = NOT (top-1 of the method's ranking == true root); an abstention is ignored here (the score orders cases by
confidence; the method's own answer is its top-1).  Ordering: descending score, ties broken by a fixed seeded per-case random key, cases with no
candidate (no score) last.  k(b) = round(0.26667 * n_b) cases are 'answered' at matched coverage in resample b.  risk(k) = error rate among the
k most confident cases; selective accuracy = 1 - risk.  AURC = mean_{k=1..n} risk(k) (lower is better); AURC_cov<=0.267 = mean_{k=1..k*} risk(k).
Scores: v4 = its own calibrated abstain score (field `score`); BARO / E-Diagnosis / RCD / MicroRCA = `abstain_score` of the *_cal arm applied to the
raw method's ranking (same rankings; verified); B0-EARLIEST = score of B0-EARLIEST-ABSTAIN (same ranking; verified); BARO-rawS1 = BARO's raw top-1
service score (no calibration).  No usable score (single operating point): V3-OBS (score constant 1.0 when answering), B0-EARLIEST-TOPO (5-level
heuristic, no abstainer), E-Diagnosis (calibrated score constant), ALWAYS-ABSTAIN; CIRCA (222/270) is excluded from this analysis; ORACLE-ROOT is an upper bound.

Writes artifacts/v4/analysis/test_selective/  (or $V4_OUT/analysis/test_selective/).     python scripts/v4_selective_prediction.py
"""
import csv, json, os, sys
from pathlib import Path
import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import v4_analyze as A
from v4_common import ART

B, SEED, KAP = 10000, 7, 0.05
COV_V4 = 72 / 270
OUT = (Path(os.environ["V4_OUT"]) if os.environ.get("V4_OUT") else ART) / "analysis" / "test_selective"
OUT.mkdir(parents=True, exist_ok=True)
RAW = {}   # raw per-case json by label


def load_raw(lab):
    d = ART / "test" / lab
    return {json.load(open(f))["case_id"]: json.load(open(f)) for f in sorted(d.glob("*.json")) if f.name != "summary.json"}


LABS = ["v4", "baro", "baro_cal", "rcd", "rcd_cal", "microrca", "microrca_cal", "e_diagnosis", "e_diagnosis_cal", "B0-EARLIEST", "B0-EARLIEST-ABSTAIN",
        "B0-EARLIEST-TOPO", "V3-OBS", "ALWAYS-ABSTAIN"]
for l in LABS:
    RAW[l] = load_raw(l)
ids = sorted(RAW["v4"])
assert len(ids) == 270 and all(set(RAW[l]) == set(ids) for l in LABS), "need 270/270 per-case results for every method used"
clusters = [f"{RAW['v4'][c]['system']}|{RAW['v4'][c]['fault_type']}" for c in ids]
boot = A.Boot(clusters, B, SEED)
n = len(ids)


def top1(r):
    rk = r.get("ranking") if r.get("ranking") is not None else r.get("ranked", [])
    return bool(rk) and rk[0] == r["true_root"]


def rk_of(r):
    return r.get("ranking") if r.get("ranking") is not None else r.get("ranked", [])


# --- score vectors: (error vector, score vector) ----------------------------------------------------------------------------------------------
def vec(rankings_lab, score_fn):
    err = np.array([0.0 if top1(RAW[rankings_lab][c]) else 1.0 for c in ids])
    sc = []
    for c in ids:
        s = score_fn(c)
        sc.append(-np.inf if s is None else float(s))
    return err, np.array(sc)


# rankings of the _cal arm equal the raw arm (checked)
for raw, cal in (("baro", "baro_cal"), ("rcd", "rcd_cal"), ("microrca", "microrca_cal"), ("e_diagnosis", "e_diagnosis_cal"), ("B0-EARLIEST", "B0-EARLIEST-ABSTAIN")):
    assert all(rk_of(RAW[raw][c]) == rk_of(RAW[cal][c]) for c in ids), f"{raw} vs {cal} rankings differ"
v4a = [c for c in ids if RAW["v4"][c]["answered"]]
assert all(RAW["v4"][c]["predicted_root"] == rk_of(RAW["v4"][c])[0] for c in v4a)

SCORED = {   # name -> (err, score, note)
    "v4": vec("v4", lambda c: RAW["v4"][c]["score"]) + ("v4 calibrated abstain score",),
    "BARO (cal. score)": vec("baro", lambda c: RAW["baro_cal"][c]["abstain_score"]) + ("abstain_score of baro_cal (logistic on calib RE1)",),
    "BARO (raw top-1 score)": vec("baro", lambda c: RAW["baro"][c]["scores"][0] if RAW["baro"][c]["scores"] else None) + ("BARO's own top-1 service score, uncalibrated",),
    "RCD (cal. score)": vec("rcd", lambda c: RAW["rcd_cal"][c]["abstain_score"]) + ("abstain_score of rcd_cal",),
    "MicroRCA (cal. score)": vec("microrca", lambda c: RAW["microrca_cal"][c]["abstain_score"]) + ("abstain_score of microrca_cal",),
    "B0-EARLIEST (cal. score)": vec("B0-EARLIEST", lambda c: RAW["B0-EARLIEST-ABSTAIN"][c]["score"]) + ("score of B0-EARLIEST-ABSTAIN on the B0-EARLIEST ranking",),
}
tie = np.random.default_rng(SEED + 1).random(n)           # fixed per-case tiebreak key
names = list(SCORED)
ERR = np.array([SCORED[m][0] for m in names])             # M x n
SC = np.array([SCORED[m][1] for m in names])
cl_idx = [np.where(boot.ix == k)[0] for k in range(boot.K)]
ks = np.arange(1, n + 1)
cov_grid = np.round(np.arange(0.05, 1.0001, 0.05), 2)
cov_grid = np.unique(np.concatenate([cov_grid, [COV_V4]]))


def stats(idx):
    """per method: (prec@matched, AURC, AURC_cov<=matched, risk at grid) for the case multiset idx."""
    nb = len(idx)
    kstar = int(round(COV_V4 * nb))
    kg = [max(1, int(round(g * nb))) for g in cov_grid]
    out = np.empty((len(names), 3 + len(cov_grid)))
    for i in range(len(names)):
        o = np.lexsort((tie[idx], -SC[i][idx]))
        e = ERR[i][idx][o]
        risk = np.cumsum(e) / np.arange(1, nb + 1)
        out[i, 0] = 1.0 - risk[kstar - 1]
        out[i, 1] = risk.mean()
        out[i, 2] = risk[:kstar].mean()
        out[i, 3:] = 1.0 - risk[np.array(kg) - 1]
    return out


pt = stats(np.arange(n))
dist = np.empty((B, len(names), pt.shape[1]))
for b in range(B):
    idx = np.concatenate([cl_idx[k] for k in boot.draw[b]])
    dist[b] = stats(idx)


def ci(x):
    return float(np.percentile(x, 2.5)), float(np.percentile(x, 97.5))


def p2(x):
    pg, p = A.p_values(x)
    return p


def wcsv(name, rows):
    with open(OUT / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


# --- table ------------------------------------------------------------------------------------------------------------------------------------
tab = []
for i, m in enumerate(names):
    r = {"method": m, "n": n, "n_scored": int(np.isfinite(SC[i]).sum()), "distinct_scores": len(set(SC[i][np.isfinite(SC[i])].tolist())), "score_note": SCORED[m][2]}
    for j, key in enumerate(("sel_acc_matched", "AURC", "AURC_cov_le_matched")):
        lo, hi = ci(dist[:, i, j])
        r[key], r[key + "_lo"], r[key + "_hi"] = pt[i, j], lo, hi
    tab.append(r)
wcsv("selective_table.csv", tab)

# --- curves -------------------------------------------------------------------------------------------------------------------------------------
cur = []
for i, m in enumerate(names):
    for g, cv in enumerate(cov_grid):
        lo, hi = ci(dist[:, i, 3 + g])
        cur.append({"method": m, "coverage": float(cv), "sel_acc": pt[i, 3 + g], "ci_lo": lo, "ci_hi": hi})
wcsv("risk_coverage_curves.csv", cur)

# --- paired v4 minus X ----------------------------------------------------------------------------------------------------------------------------
i4 = names.index("v4")
prs = []
others = [m for m in names if m != "v4"]
best_prec = max(others, key=lambda m: pt[names.index(m), 0])
best_aurc = min(others, key=lambda m: pt[names.index(m), 1])
for m in others:
    j = names.index(m)
    r = {"baseline": m}
    for key, c, sign in (("sel_acc_matched", 0, 1), ("AURC", 1, 1), ("AURC_cov_le_matched", 2, 1)):
        d = dist[:, i4, c] - dist[:, j, c]
        lo, hi = ci(d)
        r[key + "_diff"], r[key + "_lo"], r[key + "_hi"], r[key + "_p2"] = pt[i4, c] - pt[j, c], lo, hi, p2(d)
    prs.append(r)
# conservative: v4 minus the per-resample best baseline (max accuracy / min AURC over the other scored methods)
oj = [names.index(m) for m in others]
for lab, c, fn in (("BEST-OF-OTHERS per resample (conservative)", None, None),):
    r = {"baseline": lab}
    for key, c in (("sel_acc_matched", 0), ("AURC", 1), ("AURC_cov_le_matched", 2)):
        if c == 0:
            ref, refpt = dist[:, oj, c].max(1), pt[oj, c].max()
        else:
            ref, refpt = dist[:, oj, c].min(1), pt[oj, c].min()
        d = dist[:, i4, c] - ref
        lo, hi = ci(d)
        r[key + "_diff"], r[key + "_lo"], r[key + "_hi"], r[key + "_p2"] = pt[i4, c] - refpt, lo, hi, p2(d)
    prs.append(r)
wcsv("paired_v4_minus.csv", prs)

# --- single operating points --------------------------------------------------------------------------------------------------------------------
sing = []
for m, lab in (("v4 (own operating point)", "v4"), ("V3-OBS", "V3-OBS"), ("B0-EARLIEST-TOPO", "B0-EARLIEST-TOPO"), ("E-Diagnosis (cal.)", "e_diagnosis_cal"),
               ("E-Diagnosis (raw, answers all)", "e_diagnosis"), ("BARO (cal.) own operating point", "baro_cal"), ("BARO (raw, answers all)", "baro"),
               ("RCD (cal.) own operating point", "rcd_cal"), ("RCD (raw)", "rcd"), ("MicroRCA (cal.) own operating point", "microrca_cal"), ("MicroRCA (raw)", "microrca"),
               ("B0-EARLIEST-ABSTAIN own operating point", "B0-EARLIEST-ABSTAIN"), ("B0-EARLIEST (raw)", "B0-EARLIEST"), ("ALWAYS-ABSTAIN", "ALWAYS-ABSTAIN")):
    ans = np.array([float(bool(RAW[lab][c]["answered"])) for c in ids])
    cor = np.array([float(bool(RAW[lab][c]["answered"]) and RAW[lab][c]["predicted_root"] == RAW[lab][c]["true_root"]) for c in ids])
    pc, dc = boot.ratio(cor, np.ones(n))
    pa, da = boot.ratio(ans, np.ones(n))
    pp, dp = boot.ratio(cor, ans)
    sing.append({"method": m, "labels": lab, "coverage": pa, "coverage_lo": ci(da)[0], "coverage_hi": ci(da)[1],
                 "precision": pp, "precision_lo": ci(dp[~np.isnan(dp)])[0] if ans.sum() else float("nan"),
                 "precision_hi": ci(dp[~np.isnan(dp)])[1] if ans.sum() else float("nan"), "n_answered": int(ans.sum()), "n_correct": int(cor.sum()),
                 "ac1": pc})
wcsv("single_operating_points.csv", sing)

# --- U(lambda) -----------------------------------------------------------------------------------------------------------------------------------
LAMS = np.round(np.arange(0, 5.0001, 0.25), 2)
ul = []
for m, lab in (("v4", "v4"), ("BARO (raw, answers all)", "baro"), ("BARO (cal.)", "baro_cal"), ("V3-OBS", "V3-OBS"), ("ALWAYS-ABSTAIN", "ALWAYS-ABSTAIN")):
    rows = [A.norm(RAW[lab][c]) for c in ids]
    for lam in LAMS:
        p, d = boot.mean(A.utility_vec(rows, lam, KAP))
        lo, hi = A.ci(d)
        ul.append({"method": m, "lambda": float(lam), "U": p, "ci_lo": lo, "ci_hi": hi})
wcsv("util_vs_lambda.csv", ul)

# --- calibrated-BARO construction (read from frozen artifacts) ---------------------------------------------------------------------------------------
ch = json.load(open(ART / "baselines" / "baro" / "chosen_config.json"))
fz = json.load(open(ART / "baselines_frozen_config.json"))["methods"]["baro"]
logs = [json.loads(x) for x in open(ART / "baseline_config_log.jsonl") if x.strip()]
chosen_row = [r for r in logs if r.get("method") == "baro" and r.get("config_id") == ch["config_id"]][0]
man = json.load(open(ART / "splits" / "split_manifest.json"))["roles"]
suites = {s: sorted({x.split("/")[0] if isinstance(x, str) else x[0] for x in man[s]}) for s in ("dev", "calib", "test")}
ab = ch["abstainer"]
cons = {"config_id": ch["config_id"], "params": ch["params"], "selection_rule": ch["rule"], "n_configs_tried": ch["n_configs_tried"],
        "abstainer_threshold": ab["threshold"], "abstainer_C": ab["C"], "abstainer_degenerate": ab.get("degenerate"),
        "n_calib": chosen_row["n_calib"], "n_dev": chosen_row["n_dev"], "calib_utility": chosen_row["calib_utility"], "dev_cal": chosen_row["dev_cal"],
        "features": ["s1 (top-1 BARO service score)", "margin s1-s2", "log1p(#services ranked)", "log1p(#indicators)", "is_online_boutique", "is_sock_shop"],
        "calibrator": "scripts/v4_baseline_run.py::fit_abstainer -> src/rift/attribution_v4/abstain.py::calibrate (same code as v4)",
        "split_suites": suites, "test_labels_used": False,
        "test_application": "scripts/v4_baseline_run.py --finalize in FLAT/test mode loads the frozen chosen_config.json abstainer (Abstainer.from_json) and never refits",
        "frozen_config_sha256": fz.get("chosen_config_sha256")}
(OUT / "calibrated_baro_construction.json").write_text(json.dumps(cons, indent=1, sort_keys=True))

# --- md summary --------------------------------------------------------------------------------------------------------------------------------
f = lambda x, d=3: ("%.*f" % (d, x))
L = ["# EXPLORATORY selective-prediction analysis (RE2 test, existing per-case results; no method run)", "",
     "B=%d cluster bootstrap (system x fault_type), seed %d; matched coverage = %.4f (72/270)." % (B, SEED, COV_V4), "",
     "| method | n scored | selective accuracy at matched coverage [95% CI] | AURC [CI] (lower better) | AURC up to matched coverage [CI] |", "|---|---|---|---|---|"]
for r in tab:
    L.append("| %s | %d | %s [%s, %s] | %s [%s, %s] | %s [%s, %s] |" % (r["method"], r["n_scored"], f(r["sel_acc_matched"]), f(r["sel_acc_matched_lo"]), f(r["sel_acc_matched_hi"]),
             f(r["AURC"]), f(r["AURC_lo"]), f(r["AURC_hi"]), f(r["AURC_cov_le_matched"]), f(r["AURC_cov_le_matched_lo"]), f(r["AURC_cov_le_matched_hi"])))
(OUT / "report.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
print("best baseline by matched accuracy (point):", best_prec, "; by AURC:", best_aurc)
