#!/usr/bin/env python3
"""Descriptive abstention-gate breakdown for v4 on RE2 test, from RECORDED per-case fields only (no recomputation).

v4 abstains iff Abstainer.decide is False: conf is None (no EBD-R1 candidate with a service owner -> empty ranking) or
score < frozen threshold. The pipeline has no identifiability or corroboration gate; EBD/prefilter only acts through
candidate availability (empty ranking). FCI failure does not abort: candidates are ranked without PAG evidence, then scored.
Gate assignment (mutually exclusive, in order): ranking empty -> EBD/prefilter (no candidate); score missing -> not recorded;
score >= thr (should not abstain) -> other; fci != OK -> FCI error (case then also had score < thr); else score < thr.
Correctness of a would-be top-1 answer = ranking[0] == true_root (recorded).
"""
import csv, glob, json, collections, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAL = os.path.join(ROOT, "artifacts/v4/calibration", json.load(open(os.path.join(ROOT, "artifacts/v4/frozen_config.json")))["config_id"]
                   if "config_id" in json.load(open(os.path.join(ROOT, "artifacts/v4/frozen_config.json"))) else "k10_topo1_wt1_wa0.3_wd0_C0.1", "calibration.json")
THR = json.load(open(CAL))["abstainer"]["threshold"]
GATES = ["EBD/prefilter (no candidate)", "identifiability", "corroboration", "FCI error", "score below threshold", "other", "not recorded"]
out = os.path.join(os.environ.get("V4_OUT") or os.path.join(ROOT, "artifacts/v4"), "analysis/test_extra"); os.makedirs(out, exist_ok=True)
recs = [json.load(open(f)) for f in sorted(glob.glob(os.path.join(ROOT, "artifacts/v4/test/v4/*.json")))]


def gate(d):
    if d["answered"]: return None
    if not d.get("ranking"): return GATES[0]
    if d.get("score") is None: return GATES[6]
    if d["score"] >= THR: return GATES[5]
    if d.get("fci") != "OK": return GATES[3]
    return GATES[4]


def top1(d): return bool(d.get("ranking")) and d["ranking"][0] == d["true_root"]


rows = []
def agg(label, key):
    groups = collections.defaultdict(list)
    for d in recs: groups[key(d)].append(d)
    for k in sorted(groups) + [None]:
        g = recs if k is None else groups[k]
        ab = [d for d in g if not d["answered"]]; an = [d for d in g if d["answered"]]
        c = collections.Counter(gate(d) for d in ab)
        r = dict(by=label, group="ALL" if k is None else k, n=len(g), answered=len(an), abstained=len(ab))
        for gname in GATES: r["gate:" + gname] = c.get(gname, 0)
        r["answered_top1_correct"] = sum(top1(d) for d in an)
        r["abstained_top1_correct_if_answered"] = sum(top1(d) for d in ab)
        r["abstained_with_ranking"] = sum(bool(d.get("ranking")) for d in ab)
        rows.append(r)

agg("system", lambda d: d["system"]); agg("fault_type", lambda d: d["fault_type"])
agg("system x fault", lambda d: d["system"] + "/" + d["fault_type"])
keys = list(rows[0].keys())
with open(os.path.join(out, "abstention_breakdown.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, keys); w.writeheader(); w.writerows(rows)


def pct(a, b): return "n/a" if b == 0 else f"{a/b:.2f}"
md = [f"# v4 abstention breakdown on RE2 test (descriptive; recorded fields only)", "",
      f"Frozen config `k10_topo1_wt1_wa0.3_wd0_C0.1`, calibrated abstention threshold {THR:.4f}. n={len(recs)}. No pipeline recomputation; labels from the per-case records.",
      "", "Gate definitions: v4 has exactly two abstention paths in code (empty candidate set; score < threshold). Identifiability and corroboration are not gates in v4 (count 0 by construction). FCI failure does not itself abstain: candidates are ranked without PAG evidence and then scored, so FCI-error cases are labelled as such but their abstention is still a score < threshold event. Whether the EBD prefilter lowered a score is not recoverable from the records.", ""]
for lab in ("system", "fault_type", "system x fault"):
    md += [f"## By {lab}", "", "| group | n | answered | abstained | " + " | ".join(GATES) + " |", "|" + "---|" * (4 + len(GATES))]
    for r in rows:
        if r["by"] == lab:
            md.append(f"| {r['group']} | {r['n']} | {r['answered']} | {r['abstained']} | " + " | ".join(str(r["gate:" + g]) for g in GATES) + " |")
    md.append("")
md += ["## Answered vs abstained: top-1 correctness (descriptive)", "",
       "Abstained cases scored as if the recorded top-1 had been answered. Not a claim that a different threshold would help; the threshold was calibrated on the calibration split.", "",
       "| group | answered | answered top-1 correct (rate) | abstained | abstained would-be top-1 correct (rate) |", "|---|---|---|---|---|"]
for r in rows:
    if r["by"] in ("system", "fault_type"):
        md.append(f"| {r['by']}: {r['group']} | {r['answered']} | {r['answered_top1_correct']} ({pct(r['answered_top1_correct'], r['answered'])}) | {r['abstained']} | {r['abstained_top1_correct_if_answered']} ({pct(r['abstained_top1_correct_if_answered'], r['abstained'])}) |")
open(os.path.join(out, "abstention_breakdown.md"), "w").write("\n".join(md) + "\n")
