# RIFT v4: paper readiness (FILLED)

Filled (2026-12-14) only from `scripts/v4_report.py` output after the one-shot test and the confirmatory live matrix are complete.
All rows are filled from existing artifacts; no test or live scoring was re-run. Negative or mixed results go in the same form as positive ones (PREREG section 6).

Regenerate everything: `python scripts/v4_report.py --out artifacts/v4/report` (Python 3.11 venv `py311`), which calls
`scripts/v4_analyze.py --split test` -> `artifacts/v4/analysis/test/` and `scripts/v4_live_analyze.py artifacts/v4/live/matrix` -> `artifacts/v4/live/analysis/confirmatory/`.
If H-C is in the Holm family, rerun test analysis with `--hc-p <one-sided p from the live summary>`.

## 1. Claim -> script -> artifact

| Claim | Definition (PREREG) | Script | Artifact | Result |
|---|---|---|---|---|
| H-A (i) coverage v4 > V3-OBS, Holm p < 0.025 | section 5 | `v4_analyze.py --split test` | `analysis/test/confirmatory.json`, `paired.csv` | FAILS. v4 0.267 [0.167,0.367] vs V3-OBS 0.589 [0.389,0.774]; diff -0.322 CI [-0.459,-0.185] (wrong direction; one-sided p = 1.0; two-sided Holm p = 0.0030). n = 270. |
| H-A (ii) AC@1 v4 > V3-OBS, Holm p < 0.025 (intersection-union) | section 5 | same | same | FAILS. v4 0.259 [0.159,0.359] vs V3-OBS 0.422 [0.263,0.574]; diff -0.163 CI [-0.237,-0.081] (one-sided p = 1.0). Abstention counts as a miss. |
| H-A (iii) zero v4 abstain/`SubgraphTooLargeError` over all 270 cases | section 5 | `v4_report.py` (failure summary) | `report/failure_summary.json` | HOLDS as a descriptive fact: v4 `SubgraphTooLargeError` = 0 of 270 (V3-OBS: 90 of 270; raw columns 69-376, services 11-68). But v4 abstains on 198 of 270 cases (73.3%) by calibrated abstention, 8 cases with `FCI ValueError` (counted as abstention, `n_error` 0). Resolving the size failure did not yield more answers than V3. |
| H-A overall (fails if any of i-iii fails) | section 5 | -- | -- | FAILS (i and ii fail; intersection-union rule, Holm one-sided p = 1.0). |
| H-B utility U(v4) > 0 at lambda = 2 (vs ALWAYS-ABSTAIN), Holm p < 0.025 | section 5 | `v4_analyze.py --split test` | `confirmatory.json`, `main_table.csv` | HOLDS. U(v4) = 0.244 [0.133,0.352] (lambda = 2); U difference vs ALWAYS-ABSTAIN +0.244 CI [0.133,0.352], one-sided p = 1e-4, Holm p = 0.0003 (< 0.025). The gain over ALWAYS-ABSTAIN is entirely from abstention: v4 answered 72 of 270 cases, precision 0.972 [0.900,1.000], wrong rate 0.007. |
| H-B break-even lambda and curves | section 3 | same | `curves.csv`, `coverage_precision.png` | v4 break-even lambda 35.0 [7.2,47.0] (`main_table.csv`; curves in `curves.csv`, `coverage_precision.png`). BARO answers all 270: U 0.111 [-0.144,0.356], break-even 2.4. For comparison V3-OBS U 0.089 [-0.126,0.296] (v4 minus V3-OBS U diff +0.156 CI [0.019,0.304]; Holm two-sided p = 0.077, secondary, not significant after correction). |
| H-C accuracy: interventional > observational v4 (exact McNemar, one-sided) | section 5 | `v4_live_analyze.py`, `v4_hc_mcnemar.py` | `live/analysis/confirmatory/summary.json`, `hc_mcnemar.json` | Inconclusive (underpowered; observational arm answered in 1/27 treated runs, wrong). Only 30 of the 144 planned runs completed (27 treated, 3 null; 114 `pending`/excluded). B_INT vs A_OBS: 0 discordant pairs (c = 0, b = 0); both arm accuracies 0.000 (27 treated runs); exact McNemar one-sided p = 1.000; paired bootstrap diff 0.000 CI [0.0,0.0]. Interventional is not shown to help. |
| H-C safety: unsafe-rate non-inferiority, margin 0.05 | section 5 | same | same | Non-inferiority formally met (unsafe-rate diff 0.000, upper 97.5% 0.000, margin 0.05) but vacuous: both arms nearly always abstain (coverage 0.037, accuracy 0.000). |
| H-C overall (both parts) | section 5 | same | same | FAILS (accuracy part not supported; uncorrected "H-C supported" = False). p = 1.0 computed by `scripts/v4_hc_mcnemar.py` (hc_mcnemar.json; b=0, c=0) and passed via `--hc-p` (see OPEN_FLAWS 37); verdict inconclusive, see `artifacts/v4/live/arm_breakdown.md`. |
| False-action rate on null windows (12.5%) | section 5 | same | same | 0 of 3 null windows acted on (false-action 0.000 for A_OBS and B_INT). n = 3 nulls, uninformative (12.5% planned = 18 nulls). |
| v4 vs BARO / CIRCA / E-Diagnosis / RCD / MicroRCA (raw and `_cal`) | secondary | `v4_analyze.py` | `paired.csv`, `main_table.csv` | U diff v4 minus baseline (CI): BARO +0.133 [-0.119,0.374], CIRCA(n=222) +0.180 [-0.023,0.374], E-Diagnosis +2.233, RCD +1.022, MicroRCA +1.344 (raw baselines answer every case; U strongly negative except BARO/CIRCA). AC@1 v4 minus baseline: BARO -0.444 [-0.570,-0.330] (BARO 0.704 [0.619,0.785] vs v4 0.259; BARO answers all 270, wrong rate 0.296), CIRCA -0.252 [-0.346,-0.142] (CIRCA 0.563 on 222 cases), RCD -0.126 [-0.230,-0.026] (0.385), MicroRCA -0.041 [-0.122,0.037] (0.300), E-Diagnosis +0.256 (0.004). v4 is far less accurate at top-1 than BARO and is not a top-1 method. `_cal` variants are mostly degenerate (always abstain), BARO_cal U -0.074, AC@1 0.185. |
| v4 vs B0-EARLIEST, B0-EARLIEST-TOPO, B0-EARLIEST-ABSTAIN, ALWAYS-ABSTAIN, V3-OBS | secondary (top-1 vs B0-EARLIEST-TOPO is NOT preregistered) | same | same | AC@1: B0-EARLIEST 0.367 [0.259,0.470], B0-EARLIEST-TOPO 0.370 [0.263,0.474], B0-EARLIEST-ABSTAIN 0.159 [0.093,0.230] (U 0.026); v4 minus B0-EARLIEST-TOPO AC@1 -0.111 [-0.152,-0.070] (secondary, not preregistered). U diff v4 minus B0-EARLIEST-TOPO +1.133 [0.919,1.370]; v4 minus B0-EARLIEST-ABSTAIN U +0.219 [0.119,0.322]. |
| Per-system and per-fault tables | secondary | same | `per_system.csv`, `per_fault.csv` | v4 coverage by system: ob 0.322 (29/90), ss 0.422 (38/90), tt 0.056 (5/90). By fault: cpu 0.378, delay 0.067, disk 0.378, loss 0.133, mem 0.311, socket 0.333. Precision when answered 1.0 on ob/tt, 0.947 ss. See `per_system.csv`, `per_fault.csv`. |
| Train Ticket abstention | failure analysis | `v4_report.py` | `report/failure_v4_by_group.csv`, `failure_summary.json` | v4 answered 5 of 90 TT cases (coverage 0.056, 5 correct); abstains on 85. Consistent with the dev finding (0 answered). |
| Unseen `socket` fault | failure analysis | `v4_report.py` | `failure_summary.json` | Unseen fault: v4 answered 15 of 45 socket cases (0.333), 15 correct; gold root top-1 in the ranking for 36 of 45 (`failure_summary.json`). One fault type, little power. |
| Ablations (topology, prefilter, drift, robust FCI, abstain mode, weights, C, k) | dev only, spent data | `v4_report.py` | `report/ablation_v4_dev.csv`, `artifacts/v4/config_log.jsonl`, `artifacts/v4/calibration/*`, `artifacts/v4/dev/*` | Dev only (spent data), not evidence: 109 v4 config records (`ablation_v4_dev.csv`, 110 lines incl. gate definition in `config_log.jsonl`); frozen config `k10_topo1_wt1_wa0.3_wd0_C0.1`. See OPEN_FLAWS 6 and 36 for counts. (dev; not evidence for the claims) |
| Baseline tuning effort | transparency | `v4_report.py` | `report/ablation_baselines_dev.csv`, `baseline_config_log.jsonl` | 18 distinct baseline configs: BARO 5, MicroRCA 5, E-Diagnosis 6, RCD 1, CIRCA 1 (`baseline_config_log.jsonl`: 31 lines = 30 config rows + 1 note; E-Diagnosis rows appear 3x, 18 rows for 6 configs, see OPEN_FLAWS 36). |
| Live-dev configs | transparency | `v4_report.py` | `report/ablation_live_dev.csv`, `live/config_log.jsonl` | 10 live config records (`live/config_log.jsonl`); live-dev 20 runs, no interventional gain (`ablation_live_dev.csv`). |
| Runtime / cost (runtime_s, n_do per case) | cost | `v4_report.py` | `report/runtime_cost.csv`, `artifacts/v4/costs/measured_costs.json` | Mean per-case runtime (s): v4 0.97 (median 0.55, p95 2.13), BARO 0.37, MicroRCA 0.36, E-Diagnosis 5.99, V3-OBS 1.94, RCD 227.9, CIRCA 280.8 (222 cases). v4 mean n_do 0 offline; live B_INT mean n_do 2.63 per run. |

## 2. Decision tree (PREREG section 6) and outcome

1. Hash mismatch or unlock missing -> no test run.
2. One run of `scripts/v4_test_all.py`; crashes logged with case id; method errors are results (abstention).
3. H-A and H-B hold -> v4 superior to V3-OBS and net-useful at lambda = 2. H-B holds, H-A fails -> net-useful, improvement over V3 not shown. H-B fails -> not shown to beat abstaining at lambda = 2; break-even lambda and curve are the main result.
4. H-C judged independently on the live study; failure reported as such; no further runs.
5. No top-1 superiority claim beyond what is listed; B0-EARLIEST-TOPO comparison is secondary.
6. Negative/mixed results reported in full.

Outcome: **H-A = FAILS (coverage -0.32 and AC@1 -0.16 vs V3-OBS), H-B = HOLDS (U +0.244 vs ALWAYS-ABSTAIN, Holm p 0.0003, driven by abstention), H-C = FAILS/inconclusive (30 of 144 runs, 0 discordant pairs, underpowered) -> branch 3 (H-A fails; H-B holds): negative-results / evaluation-methodology study.**

Reading: v4 removes `SubgraphTooLargeError` (0 vs 90 for V3-OBS) and is precise when it answers (0.972), but it answers only 26.7% of cases (Train Ticket: 5 of 90) and is less accurate at top-1 than V3-OBS and than BARO (0.704, answers every case). Its utility benefit at lambda = 2 comes from abstaining, not from better root-cause ranking. Interventions are not shown to help. Improvement over V3 is not shown.

## 3. Checklist (fill with values and the command that produced them)

| Item | Expected | Observed |
|---|---|---|
| Prereg tag `prereg-v4` commit hash | `git rev-parse prereg-v4` | a575ab932554b0cd067e13321394235de50483be |
| `freeze_hashes.json` SHA-256 | e231b274ed680335c02aa48a69c53ba8518c92e42f714ed97a8904440d2b1521 (48 files) | e231b274ed680335c02aa48a69c53ba8518c92e42f714ed97a8904440d2b1521 (`sha256sum`, matches) |
| All frozen files still match their hashes | `python scripts/v4_freeze.py` verify mode | PASS (`v4_freeze.verify` returned an empty mismatch list) |
| Split manifest SHA-256 | 2921efe8b43710e84d3b0924a378aa83b365a81955ac8a715208226bdb18cbd8 | same (matches) |
| Matrix `matrix.json` / `seeds.json` / `frozen_live_config.json` hashes unchanged | per `freeze_hashes.json` | PASS (covered by the same verify) |
| Test run exactly once | one `run_manifest.jsonl` generation, `logs/test_all.log` | One generation launched 2026-12-13T21:17:23-08:00; per-method outputs under `artifacts/v4/test/`. CIRCA killed for time at 222/270 (OPEN_FLAWS 33) |
| Crash log and retry ledger | `crash_ledger.jsonl`, `retry_ledger.jsonl`, `_crashed_first_attempt/` | No `crash_ledger.jsonl`/`retry_ledger.jsonl` exists under `artifacts/v4/test` (only under a smoke dir); v4 had 8 `FCI ValueError` cases recorded as method errors = abstention, `n_error` 0; CIRCA 48 cases not run (`missing_vs_v4` 48) |
| Case counts | 270 per method; all 270 present | 270 for all methods except CIRCA/CIRCA_cal: 222 (48 missing) |
| Config logs append-only | `config_log.jsonl`, `baseline_config_log.jsonl`, `live/config_log.jsonl` (git history, no rewritten lines) | No identical duplicate rows in `config_log.jsonl`; git history not audited here. Line counts 110 / 31 / 10 (OPEN_FLAWS 36) |
| `environment.json` | `artifacts/v4/environment.json` matches the host used for the test and live runs | `environment.json`: Python 3.9.25, causal-learn 0.1.4.8, Linux 5.14 el9; covered by freeze verify; not independently compared to the host at test time |
| Host load during live matrix recorded | CIRCA test-tail overlap disclosed | `live/matrix/manifest.json`: load1 2.27 (16 CPUs, cpu_busy 0.131) at start, 2.28 at end, `load_high` false; disclosed in OPEN_FLAWS 34 |
| Tests pass | `pytest tests` in py311 venv (1109 at Phase 0, 1098 on V3 reproduction) | 1164 passed, 15 skipped, 1 xfailed, 0 failed (`logs/p4prep_pytest.log`, pre-test run; not re-run for this fill) |
| Report regenerated from artifacts | `python scripts/v4_report.py` exit 0; no hand-edited numbers | PASS: `report/report.md` records test_analysis 0, live_analysis 0. Numbers here were read from the CSV/JSON artifacts |
| OPEN_FLAWS.md updated with results | `docs/OPEN_FLAWS.md` | DONE (items 32-39 added) |
| Credential rotated, `pw`/`vm.sh` removed | Final Gate | PENDING (lead; see OPEN_FLAWS 38) |
| `sch_netem` module and testbed containers/networks cleaned per ledger | `ledger/started.txt` | PENDING (lead; `sch_netem` left loaded, OPEN_FLAWS 26) |
