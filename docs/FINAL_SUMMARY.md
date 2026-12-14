# RIFT v4: final summary

Outcome (PREREG_V4 section 6, decision-tree branch 3): **H-A fails, H-B holds, H-C fails/inconclusive.** This is a negative-results / evaluation-methodology study. Details and caveats: `docs/PAPER_READINESS.md`, `docs/OPEN_FLAWS.md` (items 32-39).

## Hypotheses (RE2 test, n = 270; 18 clusters; cluster bootstrap 95% CI; Holm over H-A, H-B, H-C)

| Hyp | Claim | Result |
|---|---|---|
| H-A (i) | coverage v4 > V3-OBS | FAILS: 0.267 vs 0.589, diff -0.322 CI [-0.459,-0.185] |
| H-A (ii) | AC@1 v4 > V3-OBS | FAILS: 0.259 vs 0.422, diff -0.163 CI [-0.237,-0.081] |
| H-A (iii) | zero `SubgraphTooLargeError` | holds: v4 0, V3-OBS 90 (columns 69-376), but v4 abstains on 198/270 |
| H-B | U(v4) > 0 at lambda = 2 | HOLDS: U 0.244 CI [0.133,0.352] vs ALWAYS-ABSTAIN; Holm p 0.0003; break-even lambda 35 [7.2,47] |
| H-C | interventional > observational (live) | inconclusive (not tested to power; breakdown in live/arm_breakdown.md): 30 of 144 runs (27 treated, 3 null); 0 discordant pairs; both accuracy 0.000; McNemar one-sided p 1.0; underpowered |

## Key facts
* H-B's benefit comes from abstention (72 of 270 answered, precision 0.972, wrong rate 0.007); not from better ranking.
* BARO answers all 270 with AC@1 0.704 [0.619,0.785] vs v4 0.259 [0.159,0.359]; U 0.111 vs 0.244 (diff +0.133, CI [-0.119,0.374]). v4 is not a top-1 method.
* V3-OBS: AC@1 0.422, coverage 0.589, U 0.089; v4 minus V3-OBS U +0.156 CI [0.019,0.304], Holm two-sided p 0.077 (secondary).
* Train Ticket: v4 answered 5 of 90. Unseen `socket` fault: 15 of 45 answered, 15 correct.
* CIRCA scored on 222 of 270 (killed for time); live matrix stopped at 30 of 144 by user decision; the matrix overlapped the CIRCA tail.
* H-C p (1.0) now computed by `scripts/v4_hc_mcnemar.py` (hc_mcnemar.json), passed via `--hc-p`; VM password was exposed in a transcript (rotate).

## Freeze and provenance
* Tag `prereg-v4` -> commit a575ab932554b0cd067e13321394235de50483be
* `artifacts/v4/freeze_hashes.json` SHA-256 e231b274ed680335c02aa48a69c53ba8518c92e42f714ed97a8904440d2b1521 (48 files); verify: no mismatches
* Split manifest SHA-256 2921efe8b43710e84d3b0924a378aa83b365a81955ac8a715208226bdb18cbd8 (matches)
* Frozen config `k10_topo1_wt1_wa0.3_wd0_C0.1`; causal-learn 0.1.4.8

## Artifacts
* Test analysis: `artifacts/v4/analysis/test/{main_table,paired,per_system,per_fault}.csv`, `confirmatory.json`, `report.md`
* Dev analysis: `artifacts/v4/analysis/dev/`
* Report: `artifacts/v4/report/` (`report.md`, `failure_summary.json`, `failure_v4_by_group.csv`, `ablation_*_dev.csv`, `runtime_cost.csv`)
* Live (confirmatory): `artifacts/v4/live/analysis/confirmatory/{summary.json,summary.md}`, raw `artifacts/v4/live/matrix/`
* Config logs: `artifacts/v4/{config_log,baseline_config_log}.jsonl`, `artifacts/v4/live/config_log.jsonl`
* Prereg: `docs/PREREG_V4.md`; regenerate with `python scripts/v4_report.py --out artifacts/v4/report`
