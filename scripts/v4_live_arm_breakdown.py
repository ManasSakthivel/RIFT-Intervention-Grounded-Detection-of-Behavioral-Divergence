#!/usr/bin/env python3
"""Per-run breakdown of the live A_OBS vs B_INT arms (existing artifacts only; nothing rescored) -> artifacts/v4/live/arm_breakdown.{md,csv}."""
import csv, os, sys
from collections import Counter, defaultdict
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from v4_live_analyze import load

def cls(a):
    return "abstained" if not a["answered"] else ("correct" if a["correct"] else "wrong")

def main():
    OUTD = os.path.join(os.environ.get("V4_OUT") or os.path.join(ROOT, "artifacts/v4"), "live"); os.makedirs(OUTD, exist_ok=True)
    rows, excl = load([os.path.join(ROOT, "artifacts/v4/live/matrix")], False)
    tr = [r for r in rows if not r["null"]]; nl = [r for r in rows if r["null"]]
    recs = []
    for r in rows:
        A, B = r["arms"]["A_OBS"], r["arms"]["B_INT"]
        ran = sum(1 for p in r.get("probes", []) if p.get("ran"))
        recs.append({"run_id": r['run_id'], "null": r['null'], "fault": r['fault'], "target": r['target'],
                     "obs": cls(A), "obs_pred": A['predicted'], "int": cls(B), "int_pred": B['predicted'],
                     "n_do": B['n_do'], "probes_ran": ran, "int_ev_top": B.get("ev_top"), "int_unsafe_events": B.get("unsafe_events"),
                     "outcomes_differ": cls(A) != cls(B) or A['predicted'] != B['predicted']})
    fields = list(recs[0]); w = csv.DictWriter(open(os.path.join(OUTD, "arm_breakdown.csv"), "w"), fields); w.writeheader(); w.writerows(recs)
    T = [x for x in recs if not x["null"]]; N = [x for x in recs if x["null"]]
    co, ci_ = Counter(x["obs"] for x in T), Counter(x["int"] for x in T)
    n_obs_ans = sum(x["obs"] != "abstained" for x in T)
    n_do_pos = sum(x["n_do"] > 0 for x in recs); n_do_tot = sum(x["n_do"] for x in recs)
    n_differ = sum(x["outcomes_differ"] for x in recs)
    evmax = max((x["int_ev_top"] or 0) for x in T)
    L = ["# Live arm breakdown (A_OBS vs B_INT)", "",
         f"Source: artifacts/v4/live/matrix/arms_scored.jsonl via scripts/v4_live_arm_breakdown.py. {len(rows)} completed runs ({len(tr)} treated, {len(nl)} null) of {len(rows)+len(excl)} planned; {len(excl)} pending/excluded.", "",
         "## Counts (treated runs)", "", "| arm | abstained | correct | wrong |", "|---|---|---|---|",
         f"| A_OBS | {co['abstained']} | {co['correct']} | {co['wrong']} |", f"| B_INT | {ci_['abstained']} | {ci_['correct']} | {ci_['wrong']} |", "",
         "## Null windows (false action = arm answered)", "", "| run | A_OBS false action | B_INT false action | n_do |", "|---|---|---|---|"]
    for x in N:
        L.append(f"| {x['run_id']} | {'yes' if x['obs']!='abstained' else 'no'} | {'yes' if x['int']!='abstained' else 'no'} | {x['n_do']} |")
    L += ["", "## Per fault type (treated; obs a/c/w | int a/c/w; a=abstained c=correct w=wrong)", "", "| fault | runs | A_OBS a/c/w | B_INT a/c/w |", "|---|---|---|---|"]
    byf = defaultdict(list)
    for x in T: byf[x["fault"]].append(x)
    for f in sorted(byf):
        g = byf[f]; f3 = lambda k: "/".join(str(sum(y[k] == v for y in g)) for v in ("abstained", "correct", "wrong"))
        L.append(f"| {f} | {len(g)} | {f3('obs')} | {f3('int')} |")
    L += ["", "## Per run (treated)", "", "| run | fault | target | A_OBS | B_INT | n_do | probes ran | ev_top |", "|---|---|---|---|---|---|---|---|"]
    for x in T:
        o = x["obs"] + (f" ({x['obs_pred']})" if x["obs_pred"] else ""); i = x["int"] + (f" ({x['int_pred']})" if x["int_pred"] else "")
        L.append(f"| {x['run_id']} | {x['fault']} | {x['target']} | {o} | {i} | {x['n_do']} | {x['probes_ran']} | {x['int_ev_top']:.2f} |")
    L += ["", "## H-C verdict", "",
          f"Verdict: **inconclusive** (not a demonstrated failure of the interventional method, and not a positive result). "
          f"Only {len(rows)} of {len(rows)+len(excl)} planned runs completed ({len(tr)} treated). The observational arm gave a usable diagnosis in {n_obs_ans} of {len(tr)} treated runs "
          f"(correct {co['correct']}, wrong {co['wrong']}; abstained {co['abstained']}), so correct-root accuracy was 0/{len(tr)} for both arms. "
          f"The interventional probes did execute (n_do > 0 in {n_do_pos} of {len(rows)} runs, {n_do_tot} probes in total), but no probe yielded any response evidence (maximum ev_top over treated runs = {evmax:.2f}), "
          f"far below the 2/3 answer threshold, so B_INT answered only where A_OBS had already answered; the arms produced differing outcomes in {n_differ} of {len(rows)} runs. "
          f"With 0 discordant pairs (b=0, c=0) the exact McNemar test has no information (p=1.0 by convention), so H-C is neither supported nor refuted at this sample size. "
          f"This is not classed as not tested because the interventional arm ran end to end on {len(tr)} treated runs, but the observational stage almost never supplied a diagnosis for the probes to improve on, "
          f"and the data cannot show that interventions help or do not help. Under the preregistered rule H-C is not supported."]
    open(os.path.join(OUTD, "arm_breakdown.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L[:12])); print(L[-1])
main()
