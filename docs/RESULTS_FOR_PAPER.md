# RIFT v4: results for the paper

GENERATED FILE. Produced by `scripts/v4_make_results_md.py` from the csv/json artifacts under `artifacts/v4/`; do not edit by hand (`make reproduce-v4` regenerates it and diffs it against the committed copy). Every number below is read from an artifact; the narrative text is static.

## 0. Summary and status of each result

Study type: negative-results / evaluation-methodology study (PREREG_V4 section 6, decision-tree branch 3: H-A fails, H-B holds).

Wording rule used throughout: v4 is **not** shown to be better than V3-OBS or BARO on accuracy or coverage. On RE2 it has lower AC@1 and lower coverage than both. Its only advantages are (i) precision when it answers and (ii) utility at lambda = 2 versus ALWAYS-ABSTAIN, which comes from abstaining. Interventions are not shown to help.

| Item | Status | Value |
|---|---|---|
| H-A (coverage and AC@1 over V3-OBS) | **FAILED** (preregistered, confirmatory) | coverage diff -0.322 [-0.459, -0.185]; AC@1 diff -0.163 [-0.237, -0.081]; Holm one-sided p = 1.000 |
| H-B (U > 0 at lambda = 2 vs ALWAYS-ABSTAIN) | **HOLDS** (preregistered, confirmatory); abstention-driven | U diff 0.244 [0.133, 0.352]; Holm one-sided p = 0.0003 |
| H-C (interventional > observational, live) | **INCONCLUSIVE** (not supported under the preregistered rule) | stopped at 30 of 144 runs; discordant pairs 0; exact McNemar one-sided p = 1.000 |
| v4 vs BARO / break-even lambda | **EXPLORATORY** (secondary in PREREG section 5; other lambda values are explicitly exploratory) | U diff at lambda = 2: 0.133 [-0.118, 0.374]; not significant |
| common-222 table, abstention-gate breakdown, method inventory | **EXPLORATORY / descriptive** (post hoc re-scoring of existing per-case artifacts; no method re-run) | see sections 2 and 5 |
| CIRCA | **PARTIAL**: 222 of 270 cases | see deviations |

## 1. (a) Main RE2 table (confirmatory scoring, n = 270 cases, 18 clusters)

Source: `artifacts/v4/analysis/test/main_table.csv` (`scripts/v4_analyze.py --split test`). Cluster bootstrap (system x fault type clusters), B = 10000, seed 7, 95% percentile CIs. Utility U = mean(correct - 2 * wrong_answered - 0.05 * n_do), lambda = 2, kappa = 0.05 (n_do = 0 offline). AC@1 and AC@3 count an abstention as a miss. Precision = correct among answered. Unsafe rate is n/a offline (measurable only live). CIRCA is **PARTIAL (n = 222 of 270)**; its row is not comparable to the n = 270 rows (see the common-case table in section 2). Sieve was not obtainable (docs/V4_SIEVE.md); it is excluded from every table and no method carries its name.

| method | n | coverage | precision when answered | AC@1 | AC@3 | wrong-answer rate | unsafe rate | U (lambda=2, kappa=0.05) |
|---|---|---|---|---|---|---|---|---|
| v4 | 270 | 0.267 [0.167, 0.367] | 0.972 [0.900, 1.000] | 0.259 [0.159, 0.359] | 0.881 [0.796, 0.952] | 0.007 | n/a (offline) | 0.244 [0.133, 0.352] |
| baro | 270 | 1.000 [1.000, 1.000] | 0.704 [0.619, 0.785] | 0.704 [0.619, 0.785] | 0.900 [0.841, 0.956] | 0.296 | n/a (offline) | 0.111 [-0.144, 0.356] |
| baro_cal | 270 | 0.315 [0.107, 0.530] | 0.588 [0.460, 0.700] | 0.185 [0.067, 0.315] | 0.900 [0.841, 0.956] | 0.130 | n/a (offline) | -0.074 [-0.204, 0.022] |
| circa (PARTIAL, n=222) | 222 | 0.788 [0.608, 0.914] | 0.714 [0.613, 0.821] | 0.563 [0.414, 0.687] | 0.734 [0.562, 0.856] | 0.225 | n/a (offline) | 0.113 [-0.122, 0.359] |
| circa_cal (PARTIAL, n=222) | 222 | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.734 [0.562, 0.856] | 0.000 | n/a (offline) | 0.000 [0.000, 0.000] |
| e_diagnosis | 270 | 1.000 [1.000, 1.000] | 0.004 [0.000, 0.011] | 0.004 [0.000, 0.011] | 0.052 [0.015, 0.096] | 0.996 | n/a (offline) | -1.989 [-2.000, -1.967] |
| e_diagnosis_cal | 270 | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.052 [0.015, 0.096] | 0.000 | n/a (offline) | 0.000 [0.000, 0.000] |
| rcd | 270 | 0.967 [0.941, 0.989] | 0.398 [0.256, 0.545] | 0.385 [0.244, 0.533] | 0.481 [0.348, 0.619] | 0.581 | n/a (offline) | -0.778 [-1.178, -0.359] |
| rcd_cal | 270 | 0.011 [0.000, 0.022] | 1.000 [1.000, 1.000] | 0.011 [0.000, 0.022] | 0.481 [0.348, 0.619] | 0.000 | n/a (offline) | 0.011 [0.000, 0.022] |
| microrca | 270 | 1.000 [1.000, 1.000] | 0.300 [0.219, 0.381] | 0.300 [0.219, 0.381] | 0.759 [0.681, 0.837] | 0.700 | n/a (offline) | -1.100 [-1.344, -0.856] |
| microrca_cal | 270 | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.759 [0.681, 0.837] | 0.000 | n/a (offline) | 0.000 [0.000, 0.000] |
| B0-EARLIEST | 270 | 1.000 [1.000, 1.000] | 0.367 [0.259, 0.470] | 0.367 [0.259, 0.470] | 0.733 [0.585, 0.859] | 0.633 | n/a (offline) | -0.900 [-1.222, -0.589] |
| B0-EARLIEST-TOPO | 270 | 1.000 [1.000, 1.000] | 0.370 [0.263, 0.474] | 0.370 [0.263, 0.474] | 0.756 [0.611, 0.878] | 0.630 | n/a (offline) | -0.889 [-1.211, -0.578] |
| B0-EARLIEST-ABSTAIN | 270 | 0.226 [0.133, 0.319] | 0.705 [0.576, 0.850] | 0.159 [0.093, 0.230] | 0.733 [0.585, 0.859] | 0.067 | n/a (offline) | 0.026 [-0.063, 0.119] |
| ALWAYS-ABSTAIN | 270 | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 | n/a (offline) | 0.000 [0.000, 0.000] |
| V3-OBS | 270 | 0.589 [0.389, 0.774] | 0.717 [0.591, 0.832] | 0.422 [0.263, 0.574] | 0.422 [0.263, 0.574] | 0.167 | n/a (offline) | 0.089 [-0.126, 0.296] |

Reference upper bound (never a comparator): ORACLE-ROOT AC@1 1.000, U 1.000.

Reading (descriptive):

* v4 answers 0.267 of cases with precision 0.972; V3-OBS answers 0.589 (precision 0.717); BARO answers 1.000 (precision 0.704).
* AC@1: v4 0.259 vs V3-OBS 0.422 vs BARO 0.704. v4 has lower AC@1 and lower coverage than both V3-OBS and BARO; accuracy and coverage are not v4 advantages.
* U at lambda = 2: v4 0.244, V3-OBS 0.089, BARO 0.111. Paired v4 minus V3-OBS U diff 0.156 (CI 0.0185..0.3037; Holm two-sided p 0.077, secondary) and v4 minus BARO 0.133 (CI -0.1185..0.3741; Holm two-sided p 0.306): no preregistered evidence that v4 beats either on utility.
* H-A (iii): `SubgraphTooLargeError` v4 = 0, V3-OBS = 90 of 270; but v4 abstains on 198 of 270 cases (8 FCI ValueError cases counted as abstention).

Runtime (mean s per case; `artifacts/v4/report/runtime_cost.csv`): v4 0.97, baro 0.37, microrca 0.36, e_diagnosis 5.99, V3-OBS 1.94, rcd 227.94, circa 280.83 (CIRCA over 222 cases).

## 2. (b) Common-222 table (cases CIRCA completed)

**EXPLORATORY / post hoc** (not preregistered; re-scoring of existing per-case artifacts, no new method runs). Source: `artifacts/v4/analysis/test_extra/common_circa_table.csv`, `common_circa_paired_U.csv` (`scripts/v4_extra_analysis.py`). All methods are scored on the same 222 cases, so CIRCA is comparable. Same bootstrap as section 1.

| method | n | coverage | precision when answered | AC@1 | AC@3 | unsafe rate | U (lambda=2) |
|---|---|---|---|---|---|---|---|
| v4 | 222 | 0.320 [0.218, 0.409] | 0.972 [0.900, 1.000] | 0.311 [0.206, 0.404] | 0.923 [0.859, 0.971] | n/a (offline) | 0.293 [0.171, 0.397] |
| baro | 222 | 1.000 [1.000, 1.000] | 0.671 [0.591, 0.748] | 0.671 [0.591, 0.748] | 0.905 [0.844, 0.955] | n/a (offline) | 0.014 [-0.227, 0.243] |
| baro_cal | 222 | 0.383 [0.144, 0.611] | 0.588 [0.460, 0.700] | 0.225 [0.086, 0.363] | 0.905 [0.844, 0.955] | n/a (offline) | -0.090 [-0.246, 0.030] |
| circa | 222 | 0.788 [0.608, 0.914] | 0.714 [0.613, 0.821] | 0.563 [0.414, 0.687] | 0.734 [0.562, 0.856] | n/a (offline) | 0.113 [-0.122, 0.359] |
| circa_cal | 222 | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.734 [0.562, 0.856] | n/a (offline) | 0.000 [0.000, 0.000] |
| e_diagnosis | 222 | 1.000 [1.000, 1.000] | 0.005 [0.000, 0.014] | 0.005 [0.000, 0.014] | 0.063 [0.020, 0.112] | n/a (offline) | -1.986 [-2.000, -1.958] |
| e_diagnosis_cal | 222 | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.063 [0.020, 0.112] | n/a (offline) | 0.000 [0.000, 0.000] |
| rcd | 222 | 0.968 [0.936, 0.992] | 0.470 [0.319, 0.607] | 0.455 [0.306, 0.593] | 0.559 [0.431, 0.671] | n/a (offline) | -0.572 [-1.000, -0.174] |
| rcd_cal | 222 | 0.014 [0.000, 0.027] | 1.000 [1.000, 1.000] | 0.014 [0.000, 0.027] | 0.559 [0.431, 0.671] | n/a (offline) | 0.014 [0.000, 0.027] |
| microrca | 222 | 1.000 [1.000, 1.000] | 0.324 [0.235, 0.403] | 0.324 [0.235, 0.403] | 0.770 [0.676, 0.850] | n/a (offline) | -1.027 [-1.294, -0.791] |
| microrca_cal | 222 | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.770 [0.676, 0.850] | n/a (offline) | 0.000 [0.000, 0.000] |
| B0-EARLIEST | 222 | 1.000 [1.000, 1.000] | 0.441 [0.344, 0.524] | 0.441 [0.344, 0.524] | 0.824 [0.707, 0.911] | n/a (offline) | -0.676 [-0.968, -0.429] |
| B0-EARLIEST-TOPO | 222 | 1.000 [1.000, 1.000] | 0.446 [0.349, 0.527] | 0.446 [0.349, 0.527] | 0.842 [0.734, 0.925] | n/a (offline) | -0.662 [-0.953, -0.418] |
| B0-EARLIEST-ABSTAIN | 222 | 0.275 [0.185, 0.357] | 0.705 [0.576, 0.850] | 0.194 [0.126, 0.259] | 0.824 [0.707, 0.911] | n/a (offline) | 0.032 [-0.078, 0.144] |
| ALWAYS-ABSTAIN | 222 | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | n/a (offline) | 0.000 [0.000, 0.000] |
| V3-OBS | 222 | 0.716 [0.548, 0.833] | 0.717 [0.591, 0.832] | 0.514 [0.365, 0.636] | 0.514 [0.365, 0.636] | n/a (offline) | 0.108 [-0.155, 0.351] |

Paired U difference at lambda = 2, v4 minus each method on these cases (no multiplicity adjustment):

| baseline | n | dU | 95% CI | p (two-sided) |
|---|---|---|---|---|
| baro | 222 | 0.279 | [0.081, 0.467] | 0.0072 |
| baro_cal | 222 | 0.383 | [0.215, 0.538] | 0.0004 |
| circa | 222 | 0.180 | [-0.023, 0.374] | 0.0860 |
| circa_cal | 222 | 0.293 | [0.171, 0.397] | 0.0002 |
| e_diagnosis | 222 | 2.279 | [2.143, 2.394] | 0.0002 |
| e_diagnosis_cal | 222 | 0.293 | [0.171, 0.397] | 0.0002 |
| rcd | 222 | 0.865 | [0.522, 1.225] | 0.0002 |
| rcd_cal | 222 | 0.279 | [0.159, 0.384] | 0.0002 |
| microrca | 222 | 1.320 | [1.103, 1.550] | 0.0002 |
| microrca_cal | 222 | 0.293 | [0.171, 0.397] | 0.0002 |
| B0-EARLIEST | 222 | 0.968 | [0.808, 1.162] | 0.0002 |
| B0-EARLIEST-TOPO | 222 | 0.955 | [0.793, 1.149] | 0.0002 |
| B0-EARLIEST-ABSTAIN | 222 | 0.261 | [0.148, 0.366] | 0.0004 |
| ALWAYS-ABSTAIN | 222 | 0.293 | [0.171, 0.397] | 0.0002 |
| V3-OBS | 222 | 0.185 | [0.018, 0.355] | 0.0308 |

On the common cases v4 coverage 0.320 and AC@1 0.311 are below BARO (1.000, 0.671) and CIRCA (0.788, 0.563); v4 precision when answered is 0.972. v4 minus CIRCA U diff is not significant (CI includes 0).

Method inventory (`method_inventory.csv`):

| method | labels | completed / 270 | among common | notes |
|---|---|---|---|---|
| v4 | v4 | 270 | 222 | frozen config k10_topo1_wt1_wa0.3_wd0_C0.1, observational on RE2 (no interventions) |
| V3-OBS | V3-OBS | 270 | 222 | frozen V3 (tag v3-frozen), observational, first target = single answer |
| V3 strict | - | 0 | 0 | ABSENT: no separate V3-strict arm exists in artifacts/v4/test or the prereg |
| BARO | baro+baro_cal | 270/270 | 222/222 | RCAEval implementation; raw (answers all) and _cal (abstains) |
| CIRCA | circa+circa_cal | 222/222 | 222/222 | RCAEval implementation; PARTIAL (compute limit, Fisher-z singular-matrix errors/timeouts), default config only; _cal degenerate (always abstains) |
| E-Diagnosis | e_diagnosis+e_diagnosis_cal | 270/270 | 222/222 | RCAEval implementation; _cal degenerate |
| B0-EARLIEST | B0-EARLIEST | 270 | 222 | earliest-onset heuristic |
| B0-EARLIEST-TOPO | B0-EARLIEST-TOPO | 270 | 222 | call-graph restricted variant (external knowledge) |
| B0-EARLIEST-ABSTAIN | B0-EARLIEST-ABSTAIN | 270 | 222 | calibrated-abstain variant |
| RCD | rcd+rcd_cal | 270/270 | 222/222 | RCAEval implementation, default config only (compute limit) |
| MicroRCA | microrca+microrca_cal | 270/270 | 222/222 | RE-IMPLEMENTATION (RCAEval ships none), scripts/v4_baseline_run.py |
| Sieve | - | 0 | 0 | NOT OBTAINABLE (no runnable public code); not run, no re-implementation |
| ORACLE-ROOT | ORACLE-ROOT | 270 | 222 | upper bound, never a comparator |
| ALWAYS-ABSTAIN | ALWAYS-ABSTAIN | 270 | 222 | trivial, U = 0 |

## 3. (c) Lambda sweep and break-even table: EXPLORATORY

**Preregistration status: EXPLORATORY.** PREREG_V4 section 5 lists paired comparisons of v4 against every baseline and utility sensitivity at other lambda values as secondary/exploratory; the paired break-even lambda of v4 versus BARO is a post hoc analysis (`scripts/v4_extra_analysis.py`, written after the test results were seen) and is not part of any confirmatory family. The only confirmatory utility claim is H-B at lambda = 2 versus ALWAYS-ABSTAIN. Source: `artifacts/v4/analysis/test_extra/paired_vs_baro_sweep.csv`, `paired_vs_baro_breakeven.csv`.

Paired difference D(lambda) = U_v4 - U_baseline (n = 270), 95% cluster-bootstrap CI:

| lambda | v4 - baro | v4 - baro_cal |
|---|---|---|
| 0.0 | -0.444 [-0.570, -0.330] | 0.074 [-0.063, 0.215] |
| 0.5 | -0.300 [-0.452, -0.163] | 0.135 [0.022, 0.250] |
| 1.0 | -0.156 [-0.341, 0.015] | 0.196 [0.085, 0.304] |
| 1.5 | -0.011 [-0.228, 0.193] | 0.257 [0.133, 0.380] |
| 2.0 | 0.133 [-0.119, 0.374] | 0.319 [0.170, 0.474] |
| 2.5 | 0.278 [-0.009, 0.556] | 0.380 [0.198, 0.578] |
| 3.0 | 0.422 [0.100, 0.737] | 0.441 [0.222, 0.685] |
| 4.0 | 0.711 [0.315, 1.104] | 0.563 [0.263, 0.904] |
| 5.0 | 1.000 [0.530, 1.474] | 0.685 [0.300, 1.122] |

Break-even lambda of the paired difference, lambda* = (dC - kappa dN) / dW with d = v4 minus baseline:

| baseline | n | dC (sum) | dW (sum) | dU at lambda=0 | break-even lambda | 95% CI | frac. resamples with a genuine crossing |
|---|---|---|---|---|---|---|---|
| baro | 270 | -120 | -78 | -0.444 | 1.54 | [0.96, 2.55] | 1.000 |
| baro_cal | 270 | 20 | -33 | 0.074 | n/a | [0.02, 0.63] | 0.146 |

At the preregistered lambda = 2 the v4 minus BARO difference is 0.133 [-0.119, 0.374]: not significant. The sign flips only below about lambda = 1.54 (CI [0.96, 2.55]). This says v4 is less costly than BARO only when wrong answers are penalised more heavily than about 1.5 correct answers; it does not say v4 diagnoses better. BARO answers every case, so its U falls with lambda; v4 trades accuracy and coverage for fewer wrong answers.

Each method's own break-even lambda (utility equals zero; `main_table.csv`, descriptive):

| method | break-even lambda | 95% CI |
|---|---|---|
| v4 | 35.00 | [7.17, 47.00] |
| baro | 2.38 | [1.62, 3.74] |
| baro_cal | 1.43 | [0.85, 2.33] |
| circa | 2.50 | [1.56, 4.65] |
| circa_cal | n/a | [n/a, n/a] |
| e_diagnosis | 0.00 | [0.00, 0.01] |
| e_diagnosis_cal | n/a | [n/a, n/a] |
| rcd | 0.66 | [0.34, 1.19] |
| rcd_cal | inf | [n/a, n/a] |
| microrca | 0.43 | [0.29, 0.61] |
| microrca_cal | n/a | [n/a, n/a] |
| B0-EARLIEST | 0.58 | [0.34, 0.90] |
| B0-EARLIEST-TOPO | 0.59 | [0.35, 0.90] |
| B0-EARLIEST-ABSTAIN | 2.39 | [1.35, 5.56] |
| ALWAYS-ABSTAIN | n/a | [n/a, n/a] |
| V3-OBS | 2.53 | [1.42, 5.29] |

## 4. (d) Per-system and per-fault-type tables

Source: `artifacts/v4/analysis/test/per_system.csv`, `per_fault.csv` (secondary, descriptive; 3 systems, 6 fault types, 15 cases per cell). Each cell: coverage / AC@1 / precision when answered. CIRCA covers only the cases it completed (see the n column in section 1).

By system (ob = Online Boutique, ss = Sock Shop, tt = Train Ticket):

| method | ob (n=90) | ss (n=90) | tt (n=90) |
|---|---|---|---|
| v4 | 0.32 / 0.32 / 1.00 | 0.42 / 0.40 / 0.95 | 0.06 / 0.06 / 1.00 |
| baro | 1.00 / 0.60 / 0.60 | 1.00 / 0.71 / 0.71 | 1.00 / 0.80 / 0.80 |
| circa | 0.96 / 0.60 / 0.63 | 0.99 / 0.79 / 0.80 | 0.00 / 0.00 / n/a |
| e_diagnosis | 1.00 / 0.01 / 0.01 | 1.00 / 0.00 / 0.00 | 1.00 / 0.00 / 0.00 |
| rcd | 0.98 / 0.68 / 0.69 | 1.00 / 0.40 / 0.40 | 0.92 / 0.08 / 0.08 |
| microrca | 1.00 / 0.36 / 0.36 | 1.00 / 0.42 / 0.42 | 1.00 / 0.12 / 0.12 |
| B0-EARLIEST | 1.00 / 0.49 / 0.49 | 1.00 / 0.51 / 0.51 | 1.00 / 0.10 / 0.10 |
| B0-EARLIEST-TOPO | 1.00 / 0.49 / 0.49 | 1.00 / 0.51 / 0.51 | 1.00 / 0.11 / 0.11 |
| B0-EARLIEST-ABSTAIN | 0.44 / 0.29 / 0.65 | 0.23 / 0.19 / 0.81 | 0.00 / 0.00 / n/a |
| V3-OBS | 0.86 / 0.61 / 0.71 | 0.91 / 0.66 / 0.72 | 0.00 / 0.00 / n/a |

By fault type (`socket` is unseen in dev):

| method | cpu (n=45) | delay (n=45) | disk (n=45) | loss (n=45) | mem (n=45) | socket (n=45) |
|---|---|---|---|---|---|---|
| v4 | 0.38 / 0.38 / 1.00 | 0.07 / 0.07 / 1.00 | 0.38 / 0.38 / 1.00 | 0.13 / 0.09 / 0.67 | 0.31 / 0.31 / 1.00 | 0.33 / 0.33 / 1.00 |
| baro | 1.00 / 0.76 / 0.76 | 1.00 / 0.47 / 0.47 | 1.00 / 0.80 / 0.80 | 1.00 / 0.60 / 0.60 | 1.00 / 0.87 / 0.87 | 1.00 / 0.73 / 0.73 |
| circa | 0.74 / 0.56 / 0.76 | 0.72 / 0.38 / 0.54 | 0.78 / 0.69 / 0.89 | 0.83 / 0.50 / 0.60 | 0.83 / 0.69 / 0.83 | 0.83 / 0.56 / 0.67 |
| e_diagnosis | 1.00 / 0.00 / 0.00 | 1.00 / 0.02 / 0.02 | 1.00 / 0.00 / 0.00 | 1.00 / 0.00 / 0.00 | 1.00 / 0.00 / 0.00 | 1.00 / 0.00 / 0.00 |
| rcd | 0.98 / 0.58 / 0.59 | 1.00 / 0.33 / 0.33 | 0.96 / 0.51 / 0.53 | 0.91 / 0.09 / 0.10 | 1.00 / 0.29 / 0.29 | 0.96 / 0.51 / 0.53 |
| microrca | 1.00 / 0.31 / 0.31 | 1.00 / 0.36 / 0.36 | 1.00 / 0.36 / 0.36 | 1.00 / 0.18 / 0.18 | 1.00 / 0.27 / 0.27 | 1.00 / 0.33 / 0.33 |
| B0-EARLIEST | 1.00 / 0.49 / 0.49 | 1.00 / 0.24 / 0.24 | 1.00 / 0.47 / 0.47 | 1.00 / 0.18 / 0.18 | 1.00 / 0.40 / 0.40 | 1.00 / 0.42 / 0.42 |
| B0-EARLIEST-TOPO | 1.00 / 0.49 / 0.49 | 1.00 / 0.24 / 0.24 | 1.00 / 0.47 / 0.47 | 1.00 / 0.18 / 0.18 | 1.00 / 0.40 / 0.40 | 1.00 / 0.44 / 0.44 |
| B0-EARLIEST-ABSTAIN | 0.24 / 0.24 / 1.00 | 0.27 / 0.13 / 0.50 | 0.29 / 0.22 / 0.77 | 0.22 / 0.13 / 0.60 | 0.11 / 0.09 / 0.80 | 0.22 / 0.13 / 0.60 |
| V3-OBS | 0.60 / 0.53 / 0.89 | 0.51 / 0.20 / 0.39 | 0.64 / 0.56 / 0.86 | 0.60 / 0.29 / 0.48 | 0.58 / 0.51 / 0.88 | 0.60 / 0.44 / 0.74 |

v4 Train Ticket: answered 5 of 90; unseen socket fault: answered 15 of 45 (15 correct; gold root in the ranking top-1 for 36).

## 5. (e) Abstention-gate table (v4, descriptive)

Source: `artifacts/v4/analysis/test_extra/abstention_breakdown.csv` (`scripts/v4_abstention_breakdown.py`; recorded fields only, no pipeline recomputation; EXPLORATORY/descriptive). v4 has two abstention paths in code (empty candidate set; score below the calibrated threshold). Identifiability and corroboration are not gates in v4 (0 by construction). FCI-error cases are labelled but their abstention is still a score-below-threshold event.

| by | group | n | answered | abstained | EBD/prefilter (no candidate) | identifiability | corroboration | FCI error | score below threshold | other | not recorded | answered top-1 correct | abstained, top-1 correct if answered |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| system | ob | 90 | 29 | 61 | 0 | 0 | 0 | 3 | 58 | 0 | 0 | 29 | 33 |
| system | ss | 90 | 38 | 52 | 0 | 0 | 0 | 3 | 49 | 0 | 0 | 36 | 29 |
| system | tt | 90 | 5 | 85 | 0 | 0 | 0 | 2 | 83 | 0 | 0 | 5 | 40 |
| system | ALL | 270 | 72 | 198 | 0 | 0 | 0 | 8 | 190 | 0 | 0 | 70 | 102 |
| fault_type | cpu | 45 | 17 | 28 | 0 | 0 | 0 | 0 | 28 | 0 | 0 | 17 | 22 |
| fault_type | delay | 45 | 3 | 42 | 0 | 0 | 0 | 7 | 35 | 0 | 0 | 3 | 11 |
| fault_type | disk | 45 | 17 | 28 | 0 | 0 | 0 | 0 | 28 | 0 | 0 | 17 | 18 |
| fault_type | loss | 45 | 6 | 39 | 0 | 0 | 0 | 0 | 39 | 0 | 0 | 4 | 11 |
| fault_type | mem | 45 | 14 | 31 | 0 | 0 | 0 | 1 | 30 | 0 | 0 | 14 | 19 |
| fault_type | socket | 45 | 15 | 30 | 0 | 0 | 0 | 0 | 30 | 0 | 0 | 15 | 21 |
| fault_type | ALL | 270 | 72 | 198 | 0 | 0 | 0 | 8 | 190 | 0 | 0 | 70 | 102 |
| system x fault | ob/cpu | 15 | 8 | 7 | 0 | 0 | 0 | 0 | 7 | 0 | 0 | 8 | 5 |
| system x fault | ob/delay | 15 | 0 | 15 | 0 | 0 | 0 | 2 | 13 | 0 | 0 | 0 | 8 |
| system x fault | ob/disk | 15 | 7 | 8 | 0 | 0 | 0 | 0 | 8 | 0 | 0 | 7 | 4 |
| system x fault | ob/loss | 15 | 2 | 13 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 2 | 4 |
| system x fault | ob/mem | 15 | 6 | 9 | 0 | 0 | 0 | 1 | 8 | 0 | 0 | 6 | 4 |
| system x fault | ob/socket | 15 | 6 | 9 | 0 | 0 | 0 | 0 | 9 | 0 | 0 | 6 | 8 |
| system x fault | ss/cpu | 15 | 6 | 9 | 0 | 0 | 0 | 0 | 9 | 0 | 0 | 6 | 9 |
| system x fault | ss/delay | 15 | 3 | 12 | 0 | 0 | 0 | 3 | 9 | 0 | 0 | 3 | 2 |
| system x fault | ss/disk | 15 | 10 | 5 | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 10 | 4 |
| system x fault | ss/loss | 15 | 4 | 11 | 0 | 0 | 0 | 0 | 11 | 0 | 0 | 2 | 5 |
| system x fault | ss/mem | 15 | 8 | 7 | 0 | 0 | 0 | 0 | 7 | 0 | 0 | 8 | 6 |
| system x fault | ss/socket | 15 | 7 | 8 | 0 | 0 | 0 | 0 | 8 | 0 | 0 | 7 | 3 |
| system x fault | tt/cpu | 15 | 3 | 12 | 0 | 0 | 0 | 0 | 12 | 0 | 0 | 3 | 8 |
| system x fault | tt/delay | 15 | 0 | 15 | 0 | 0 | 0 | 2 | 13 | 0 | 0 | 0 | 1 |
| system x fault | tt/disk | 15 | 0 | 15 | 0 | 0 | 0 | 0 | 15 | 0 | 0 | 0 | 10 |
| system x fault | tt/loss | 15 | 0 | 15 | 0 | 0 | 0 | 0 | 15 | 0 | 0 | 0 | 2 |
| system x fault | tt/mem | 15 | 0 | 15 | 0 | 0 | 0 | 0 | 15 | 0 | 0 | 0 | 9 |
| system x fault | tt/socket | 15 | 2 | 13 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 2 | 10 |
| system x fault | ALL | 270 | 72 | 198 | 0 | 0 | 0 | 8 | 190 | 0 | 0 | 70 | 102 |

Overall: 72 answered, 198 abstained of 270; of the abstained, 190 are score below threshold and 8 carry an FCI error; none had an empty candidate set. Would-be top-1 correct among abstained cases: 102 of 198 (what the ranking would have got right had v4 answered; this is not a v4 result).

## 6. (f) Live-run summary (H-C): INCONCLUSIVE

Source: `artifacts/v4/live/analysis/confirmatory/summary.json`, `hc_mcnemar.json`, `artifacts/v4/live/arm_breakdown.csv` (`scripts/v4_live_analyze.py`, `v4_hc_mcnemar.py`, `v4_live_arm_breakdown.py`). **30 of 144 planned runs completed** (27 treated, 3 null); 114 runs `pending`/excluded. Run order is seeded-random, so the 30 are a random subset. Mean run time 169.5 s.

| arm | treated | null | accuracy | coverage | precision | false-action (null) | unsafe rate | mean n_do | U |
|---|---|---|---|---|---|---|---|---|---|
| A_OBS | 27 | 3 | 0.000 | 0.037 | 0.000 | 0.000 | 0.033 | 0.00 | -0.067 [-0.200, 0.000] |
| B_INT | 27 | 3 | 0.000 | 0.037 | 0.000 | 0.000 | 0.033 | 2.63 | -0.198 [-0.337, -0.125] |
| C_ABSTAIN | 27 | 3 | 0.000 | 0.000 | n/a | 0.000 | 0.000 | 0.00 | 0.000 [0.000, 0.000] |
| D_B0_EARLIEST | 27 | 3 | 0.148 | 0.963 | 0.154 | 1.000 | 0.833 | 0.00 | -1.533 [-1.900, -1.133] |
| D_BARO | 27 | 3 | 0.148 | 1.000 | 0.148 | 1.000 | 0.867 | 0.00 | -1.600 [-1.900, -1.200] |

Arm breakdown on the treated runs (`arm_breakdown.csv`):

| arm | abstained | correct | wrong |
|---|---|---|---|
| A_OBS (observational) | 26 | 0 | 1 |
| B_INT (interventional) | 26 | 0 | 1 |

Probes ran (n_do > 0) in 30 of 30 runs (79 probes); the two arms produced different outcomes in 0 of 30 runs.

Exact McNemar (B_INT vs A_OBS correct-root, treated pairs):

| treated pairs | A_OBS only correct (b) | B_INT only correct (c) | both | neither | discordant | p one-sided (int > obs) | p two-sided |
|---|---|---|---|---|---|---|---|
| 27 | 0 | 0 | 0 | 27 | 0 | 1.000 | 1.000 |

Paired bootstrap accuracy difference 0.000 CI [0.000, 0.000]. Unsafe-rate non-inferiority (margin 0.050): diff 0.000, upper 97.5% 0.000, non-inferior = True (vacuous: both arms nearly always abstain, coverage 0.037). Uncorrected H-C supported = False. With zero discordant pairs the exact test carries no information (p = 1 by convention): H-C is neither supported nor refuted, and the data cannot show that interventions help or do not help. Interventions are not shown to help.

Passed to the Holm family: `--hc-p 1.000` (read from `hc_mcnemar.json`); H-C Holm one-sided p = 1.000, reject = False.

Live-dev (20 runs, used for design; not evidence), `live/analysis/live_dev/summary.json`:

| arm | treated | null | accuracy | coverage | false-action (null) | mean n_do | U |
|---|---|---|---|---|---|---|---|
| A_OBS | 16 | 4 | 0.125 | 0.125 | 0.000 | 0.00 | 0.100 |
| B_INT | 16 | 4 | 0.125 | 0.125 | 0.000 | 2.65 | -0.033 |
| C_ABSTAIN | 16 | 4 | 0.000 | 0.000 | 0.000 | 0.00 | 0.000 |
| D_B0_EARLIEST | 16 | 4 | 0.125 | 0.938 | 1.000 | 0.00 | -1.600 |
| D_BARO | 16 | 4 | 0.000 | 1.000 | 1.000 | 0.00 | -2.000 |

## 7. (g) Ablations and tuning logs that exist (dev only, spent data; not evidence for any claim)

* **v4 dev/calibration configurations** (`artifacts/v4/config_log.jsonl`, `report/ablation_v4_dev.csv`): 109 config records (109 + 1 `gate_definition` = 110 lines), 66 distinct config ids, of which 39 records repeat an earlier record with identical content except the timestamp (re-runs of the same calibration a minute or so later), i.e. 70 distinct records. Frozen config `k10_topo1_wt1_wa0.3_wd0_C0.1`. Records cover the headline grid plus ablation variants (topology, prefilter, drift, robust FCI, abstain mode, weights, C, k); drift correction is off in the frozen config.
* **Baseline configurations** (`artifacts/v4/baseline_config_log.jsonl`, `report/ablation_baselines_dev.csv`): 31 lines = 30 config rows + 1 note; 18 distinct baseline configs: baro 5 (5 rows), circa 1 (1 rows), e_diagnosis 6 (18 rows), microrca 5 (5 rows), rcd 1 (1 rows); 12 rows repeat an earlier row except the timestamp (duplicate `--finalize` jobs; see deviations).
* **Live-dev configurations** (`artifacts/v4/live/config_log.jsonl`, `report/ablation_live_dev.csv`): 10 config records, 10 distinct ids, on 20 live-dev runs; in-sample abstainer fit.

Search-effort asymmetry: v4 has 109 logged config records (66 distinct config ids) versus at most 6 distinct configs for any single baseline; best-of-grid on dev is optimistic for v4 and the baselines are if anything under-tuned.

Dev-split main numbers (255 dev cases, RCAEval RE1; spent data used for design, `analysis/dev/main_table.csv`):

| method | n | coverage | precision | AC@1 | U (lambda=2) |
|---|---|---|---|---|---|
| v4 | 255 | 0.271 | 0.928 | 0.251 | 0.212 |
| baro | 255 | 1.000 | 0.376 | 0.376 | -0.871 |
| B0-EARLIEST-TOPO | 255 | 1.000 | 0.341 | 0.341 | -0.976 |
| ALWAYS-ABSTAIN | 255 | 0.000 | n/a | 0.000 | 0.000 |
| V3-OBS | 255 | 0.302 | 0.714 | 0.216 | 0.043 |

Live-dev abstainer / override variants (`report/ablation_live_dev.csv`, in-sample):

| config | abstainer | B_INT accuracy | B_INT coverage | B_INT n_do | B_only_correct | A_only_correct |
|---|---|---|---|---|---|---|
| c01_frozenabs_B0 | frozen | 0.125 | 0.438 | 2.65 | 0 | 0 |
| c02_frozenabs_z1.645 | frozen | 0.125 | 0.438 | 2.65 | 0 | 0 |
| c03_liveabs_C0.1_B0 | live | 0.000 | 0.000 | 2.65 | 0 | 0 |
| c04_liveabs_C1_B0 | live | 0.125 | 0.125 | 2.65 | 0 | 0 |
| c05_liveabs_C0.1_z1.645 | live | 0.000 | 0.000 | 2.65 | 0 | 0 |
| c06_liveabs_C0.1_tx | live | 0.000 | 0.000 | 2.65 | 0 | 0 |
| c07_liveabs_C0.1_settle8 | live | 0.000 | 0.000 | 2.65 | 0 | 0 |
| c08_liveabs_C0.1_on16 | live | 0.000 | 0.000 | 2.65 | 0 | 0 |
| c09_liveabs_C0.1_cpu | live | 0.000 | 0.000 | 2.65 | 0 | 0 |
| c10_liveabs_C0.1_z2.576 | live | 0.000 | 0.000 | 2.65 | 0 | 0 |

## 8. (h) Claim -> script -> artifact map

| claim | value | script | artifact (under artifacts/v4/) |
|---|---|---|---|
| H-A (i) coverage v4 > V3-OBS: FAILED | diff -0.322 | `scripts/v4_analyze.py --split test` | `analysis/test/confirmatory.json`, `paired.csv` |
| H-A (ii) AC@1 v4 > V3-OBS: FAILED | diff -0.163 | same | same |
| H-A (iii) zero SubgraphTooLargeError | v4 0, V3-OBS 90; v4 abstains 198/270 | `scripts/v4_report.py` | `report/failure_summary.json` |
| H-B U > 0 at lambda=2 vs ALWAYS-ABSTAIN: HOLDS (abstention-driven) | U diff 0.244, Holm p 0.0003 | `scripts/v4_analyze.py --split test` | `analysis/test/confirmatory.json`, `main_table.csv` |
| H-C: INCONCLUSIVE | 30/144 runs, b=0, c=0, p=1.000 | `scripts/v4_live_analyze.py`, `v4_hc_mcnemar.py`, `v4_live_arm_breakdown.py` | `live/analysis/confirmatory/summary.json`, `hc_mcnemar.json`, `live/arm_breakdown.csv` |
| v4 vs V3-OBS utility (secondary) | U diff 0.156 CI 0.0185..0.3037 | `scripts/v4_analyze.py --split test` | `analysis/test/paired.csv` |
| v4 vs BARO utility at lambda=2 (secondary, not significant) | U diff 0.133 CI -0.1185..0.3741 | same | `analysis/test/paired.csv` |
| v4 vs BARO break-even lambda (EXPLORATORY) | 1.54 [0.96, 2.55] | `scripts/v4_extra_analysis.py` | `analysis/test_extra/paired_vs_baro_*.csv` |
| Common-222 comparison incl. CIRCA (EXPLORATORY) | v4 U 0.293 vs CIRCA 0.113 | `scripts/v4_extra_analysis.py` | `analysis/test_extra/common_circa_table.csv`, `common_circa_paired_U.csv` |
| Abstention gates (descriptive) | 198 abstained; 190 score below threshold | `scripts/v4_abstention_breakdown.py` | `analysis/test_extra/abstention_breakdown.csv` |
| Method inventory (descriptive) | 14 rows | `scripts/v4_extra_analysis.py` | `analysis/test_extra/method_inventory.csv` |
| Per-system / per-fault tables (secondary) | v4 TT answered 5/90 | `scripts/v4_analyze.py --split test` | `analysis/test/per_system.csv`, `per_fault.csv` |
| Config counts (transparency) | v4 109, baselines 18 distinct, live 10 | `scripts/v4_report.py` | `config_log.jsonl`, `baseline_config_log.jsonl`, `live/config_log.jsonl`, `report/ablation_*.csv` |
| Runtime / cost | v4 0.97 s per case | `scripts/v4_report.py` | `report/runtime_cost.csv` |

Regenerate everything from the per-case artifacts: `make reproduce-v4` (or `bash scripts/reproduce_v4.sh [OUT]`).

## 9. (i) Deviations from the preregistration

PREREG_V4 (`docs/PREREG_V4.md`, tag `prereg-v4`) and the frozen files in `artifacts/v4/freeze_hashes.json` were not modified. The following deviations happened and are reported in full:

1. **Live matrix stopped early: 30 of 144 planned runs** (27 treated, 3 null; 114 `pending`). Stopped by user decision under time pressure, between runs (no run cut mid-way). The preregistered power analysis no longer applies. H-C is inconclusive under the preregistered rule (not supported; not a demonstrated failure and not a positive result), is judged independently of H-A and H-B (PREREG section 6, item 4), and enters the Holm family with the scripted p = 1.000 (`--hc-p`).
2. **CIRCA scored on 222 of 270 cases** (48 missing; job killed for time, so the cases reached follow the run order, not outcomes). CIRCA rows use the 222-case subset; the common-case table is exploratory.
3. **The live matrix overlapped the CIRCA test tail.** Both ran on the same 16-CPU host at the same time; recorded host load stayed low (`artifacts/v4/live/matrix/manifest.json`, `load_high` false). Impact on timing-sensitive live measurements is assumed small, not shown.
4. **Premature podman cleanup.** The podman/testbed cleanup ran before the item-2 analysis had finished. The analyses use per-case artifacts only and need no testbed, so no result is affected; no new method run was done on RE2 or live afterwards.
5. **Config-log duplicate rows.** `baseline_config_log.jsonl` contains 12 rows that repeat an earlier row except for the timestamp (E-Diagnosis rows written 3x by duplicate watcher `--finalize` jobs); distinct baseline configs are 18. `config_log.jsonl` (v4) has 39 of its 109 records repeating an earlier record except for the timestamp (re-runs), which corrects the earlier statement in OPEN_FLAWS item 36 that it had no duplicate rows (that check compared timestamps too). Distinct v4 records: 70; distinct config ids: 66.
6. **No crash/retry ledger** exists under `artifacts/v4/test` (v4 had 8 FCI ValueError cases, recorded as method errors = abstention, n_error 0).
7. **Post hoc analyses** (common-222, v4-vs-BARO sweep and break-even, abstention-gate breakdown, method inventory, arm breakdown, scripted McNemar) were written after the test and live results were seen; all are labelled exploratory/descriptive and none enters a confirmatory family. `scripts/v4_report.py`, the extra scripts and the docs are not in `freeze_hashes.json`; they only read artifacts.
8. **Sieve** was not obtainable (`docs/V4_SIEVE.md`); excluded from all tables. RCD and CIRCA ran a single default config (compute limit).
9. **Credential exposure** (VM password in an agent transcript) is a process issue recorded in `docs/OPEN_FLAWS.md` items 29 and 38; it does not touch results.

## 10. (j) EXPLORATORY: selective-prediction quality at matched coverage (existing per-case results; no method run, no retuning)

**Label: EXPLORATORY, post hoc** (`scripts/v4_selective_prediction.py`, not in `freeze_hashes.json`, written after the RE2 results were seen). Not in the preregistration; no multiplicity adjustment. Methods with complete 270/270 per-case results and a usable confidence score are ordered by that score; error = the method's top-1 is not the true root. Matched coverage = v4's coverage, 72/270 = 0.267 (the k = round(0.267 n) most confident cases in every bootstrap resample). AURC = mean over k = 1..n of the error rate among the k most confident cases (lower is better); AURC up to 0.267 averages k only up to the matched coverage. 95% percentile CIs, cluster bootstrap (system x fault_type, 18 clusters), B = 10000, seed 7, same resamples for paired differences. Ties in scores are broken by a fixed seeded per-case key.

Scores used: v4 = its own calibrated abstain score; BARO, RCD, MicroRCA = `abstain_score` of the `_cal` arm applied to the raw method's ranking (rankings identical, checked); B0-EARLIEST = score of B0-EARLIEST-ABSTAIN on its ranking; BARO raw = BARO's own uncalibrated top-1 service score. RCD has no ranking for 9 cases (placed last). **Single operating point only** (no usable score): V3-OBS (score is the constant 1.0 whenever it answers), B0-EARLIEST-TOPO (5-level heuristic, no abstainer), E-Diagnosis (calibrated score constant, never answers), ALWAYS-ABSTAIN. CIRCA is excluded (222 of 270 cases; `_cal` always abstains). ORACLE-ROOT is an upper bound, not a comparator.

Selective accuracy (precision of the top-1 answer) at matched coverage 0.267, and AURC, per method:

| method | n scored | selective accuracy at coverage 0.267 | AURC (lower better) | AURC up to coverage 0.267 |
|---|---|---|---|---|
| v4 | 270 | 0.972 [0.833, 1.000] | 0.157 [0.079, 0.268] | 0.006 [0.000, 0.056] |
| BARO (cal. score) | 270 | 0.681 [0.514, 0.833] | 0.278 [0.199, 0.349] | 0.199 [0.142, 0.323] |
| BARO (raw top-1 score) | 270 | 0.653 [0.361, 0.972] | 0.280 [0.159, 0.437] | 0.147 [0.003, 0.496] |
| RCD (cal. score) | 261 | 0.750 [0.361, 0.889] | 0.410 [0.264, 0.613] | 0.191 [0.073, 0.424] |
| MicroRCA (cal. score) | 270 | 0.458 [0.236, 0.625] | 0.634 [0.500, 0.748] | 0.583 [0.311, 0.769] |
| B0-EARLIEST (cal. score) | 270 | 0.639 [0.528, 0.819] | 0.444 [0.328, 0.570] | 0.322 [0.129, 0.487] |

Paired difference v4 minus method (same resamples). For selective accuracy positive favours v4; for AURC negative favours v4. CI excluding 0 is marked in the last column.

| v4 minus | sel. acc. at 0.267 | AURC | AURC up to 0.267 | CI excludes 0 (acc / AURC / AURC<=0.267) |
|---|---|---|---|---|
| BARO (cal. score) | 0.292 [0.097, 0.444] | -0.121 [-0.219, 0.018] | -0.193 [-0.310, -0.127] | yes / NO / yes |
| BARO (raw top-1 score) | 0.319 [-0.000, 0.611] | -0.123 [-0.293, 0.037] | -0.141 [-0.476, -0.001] | NO / NO / yes |
| RCD (cal. score) | 0.222 [0.083, 0.583] | -0.253 [-0.427, -0.128] | -0.185 [-0.408, -0.063] | yes / yes / yes |
| MicroRCA (cal. score) | 0.514 [0.347, 0.722] | -0.477 [-0.588, -0.346] | -0.577 [-0.752, -0.306] | yes / yes / yes |
| B0-EARLIEST (cal. score) | 0.333 [0.153, 0.431] | -0.287 [-0.365, -0.204] | -0.316 [-0.467, -0.129] | yes / yes / yes |
| BEST-OF-OTHERS per resample (conservative) | 0.222 [-0.014, 0.319] | -0.121 [-0.201, 0.043] | -0.141 [-0.222, -0.001] | NO / NO / yes |

The last row compares v4 with the best of the other scored methods taken inside each resample (max accuracy / min AURC); it is conservative (the max of noisy estimates is biased upward for the baselines) but it is the comparison that does not pick the best baseline after seeing the data. The baseline with the highest matched-coverage accuracy by point estimate is RCD (cal. score) (accuracy 0.750, CI [0.361, 0.889], a noisy estimate); the lowest AURC is BARO (cal. score) (0.278).

Own operating points (single points, `single_operating_points.csv`): v4 answers 72 cases with precision 0.972 [0.900, 1.000]; BARO_cal answers 85 with precision 0.588 [0.460, 0.700]; V3-OBS answers 159 (coverage 0.589) with precision 0.717 [0.591, 0.832]; B0-EARLIEST-ABSTAIN 61 cases, precision 0.705. A score-less method cannot be thinned to a lower coverage except at random, which leaves its precision unchanged in expectation (V3-OBS 0.717), so v4 at 0.267 is above V3-OBS's single point by construction of the comparison, not because V3-OBS was matched.

Figures (PNG+SVG, from `scripts/v4_make_figs.py`, EXPLORATORY): `artifacts/v4/report/figs/risk_coverage.{png,svg}` (risk-coverage curves, bands for v4 and BARO_cal), `artifacts/v4/report/figs/utility_vs_lambda.{png,svg}` (U(lambda): v4, BARO raw, BARO_cal, V3-OBS, ALWAYS-ABSTAIN; `analysis/test_selective/util_vs_lambda.csv`).

### 10.1 Verdict on claim (5), 'selective-prediction quality'

**v4 does NOT hold up under the conservative comparison; claim (5) 'selective-prediction quality' is REMOVED from the allowed claims.** v4 is ahead by point estimate of every baseline on all three measures, and at matched coverage 0.267 its selective accuracy exceeds that of each single baseline with a CI that excludes 0 (vs BARO (cal. score): 0.292 [0.097, 0.444]; vs RCD (cal. score): 0.222 [0.083, 0.583]). But: (i) against the best of the other methods inside each resample the matched-coverage difference is 0.222 [-0.014, 0.319], which includes 0; (ii) over the whole risk-coverage curve, AURC v4 minus BARO (cal. score) is -0.121 [-0.219, 0.018] (includes 0) and vs the per-resample best -0.121 [-0.201, 0.043] (includes 0); (iii) the risk-coverage curve (`risk_coverage_curves.csv`) shows the v4 advantage is confined to lower coverage: at coverage 1.0 v4's top-1 accuracy is 0.637 against 0.704 for BARO, and BARO's calibrated-score curve is at or above v4's from coverage 0.8 on; the matched point 0.267 is v4's own operating point; (iv) 18 clusters make every CI wide, tuning budgets were unequal and favour v4 (section 11), and the analysis is post hoc. What remains is descriptive (claim 1): when v4 answers it is almost always right (0.972 [0.900, 1.000] at coverage 0.267).

### 10.2 How the 'calibrated BARO' arm (`baro_cal`) was built

`baro_cal` is BARO's unchanged ranking (RCAEval implementation, config `rows150`: {'rows': 150, 'scaler': 'robust'}) plus an abstainer, built by the same procedure as v4's abstainer (scripts/v4_baseline_run.py::fit_abstainer -> src/rift/attribution_v4/abstain.py::calibrate (same code as v4)). Features (label-free, from BARO's own output): s1 (top-1 BARO service score), margin s1-s2, log1p(#services ranked), log1p(#indicators), is_online_boutique, is_sock_shop. An L2 logistic regression (C = 1.0) predicts 'top-1 correct'; the answer threshold 0.637493 maximises mean utility (lambda = 2, kappa = 0.05) on the calibration split (calib utility 0.042).

* **Data that fitted the calibration:** the calibration split only, 120 cases of suite RE1 (labelled, group-level seeded subset of RE1, disjoint from dev). The abstainer's coefficients and threshold were fitted there.
* **Config selection:** among 5 BARO configs, the one with maximum calibrated-abstention utility on the dev split (255 labelled RE1 cases; dev utility 0.106, coverage 0.224, precision 0.825) was chosen (`max dev utility of the calibrated-abstention variant (tie: dev AC@1, then default)`).
* **Test labels used: no.** On RE2 the frozen abstainer is applied unchanged (scripts/v4_baseline_run.py --finalize in FLAT/test mode loads the frozen chosen_config.json abstainer (Abstainer.from_json) and never refits; chosen-config sha256 `f060205e240aac4561f335fada68d75450d564cedb3b4e9acbd4468e7dd29284`, listed in `artifacts/v4/baselines_frozen_config.json`). The RE2 test labels enter only the scoring.
* **Caveats:** calibration and dev are RE1, applied to RE2 (distribution shift, same for v4); BARO's raw scores are very heavy-tailed, the standardised features carry that into the logistic score; the abstainer's objective is utility at lambda = 2, so it abstains on most cases (RE2 coverage 0.315). `baro_cal` is therefore a fair 'same abstention machinery' comparator, not a tuned-for-precision one. Its tuning budget was 5 configs (section 11).

## 11. Tuning-budget asymmetry (distinct configurations tried per method)

Counted from the append-only logs by `scripts/v4_config_counts.py` (rows identical after dropping timestamp and commit are one record; a distinct config is a distinct `config_id`), no run repeated. **The tuning budgets were unequal and favour v4**: v4 had many dev/calibration configurations and ablation variants, the baselines few or only the default, and v4 additionally tuned its abstention (C, weights, topology, prefilter). Comparisons against baselines therefore overstate v4's advantage to an unknown extent.

| method | log rows | distinct records | distinct configs | source | note |
|---|---|---|---|---|---|
| v4 (dev/calib grid + ablation variants) | 109 | 70 | 66 | config_log.jsonl | records include ablation variants (topology, prefilter, drift, robust FCI, abstain mode, weights, C, k) |
| baro | 5 | 5 | 5 | baseline_config_log.jsonl | each config also got its own calib-fitted abstainer (C fixed at 1) |
| microrca | 5 | 5 | 5 | baseline_config_log.jsonl | each config also got its own calib-fitted abstainer (C fixed at 1) |
| e_diagnosis | 18 | 6 | 6 | baseline_config_log.jsonl | each config also got its own calib-fitted abstainer (C fixed at 1) |
| rcd | 1 | 1 | 1 | baseline_config_log.jsonl | each config also got its own calib-fitted abstainer (C fixed at 1) |
| circa | 1 | 1 | 1 | baseline_config_log.jsonl | each config also got its own calib-fitted abstainer (C fixed at 1) |
| B0-EARLIEST-ABSTAIN | 0 | 3 | 3 | baselines_frozen_config.json | C grid {3 values} for the abstainer on calib; not in the jsonl |
| B0-EARLIEST | 0 | 0 | 0 | baselines_frozen_config.json | no tuned parameter (theta fixed) |
| B0-EARLIEST-TOPO | 0 | 0 | 0 | baselines_frozen_config.json | no tuned parameter |
| V3-OBS | 0 | 0 | 0 | baselines_frozen_config.json | frozen V3 (tag v3-frozen), run at its defaults; V3 design history is outside this log |
| v4 live-dev tuning (separate, live-dev only) | 10 | 10 | 10 | live/config_log.jsonl | tuned on 20 live-dev runs; not RE1/RE2 |

v4: 66 distinct config ids (70 distinct records after dedupe of 109 rows); logged baseline configs (BARO, MicroRCA, E-Diagnosis, RCD, CIRCA): 18 in total, at most 6 for any one baseline.

### 11.1 Claim map additions (sections 10 and 11)

| claim | value | script | artifact (under artifacts/v4/) |
|---|---|---|---|
| Selective accuracy at matched coverage, v4 minus BARO_cal (EXPLORATORY) | 0.292 [0.097, 0.444] | `scripts/v4_selective_prediction.py` | `analysis/test_selective/paired_v4_minus.csv` |
| AURC v4 minus BARO_cal (EXPLORATORY) | -0.121 [-0.219, 0.018] | same | same |
| Selective-prediction quality (claim 5) | REMOVED (CI includes 0 vs best-of-others / over full curve) | same | same |
| Calibrated-BARO construction | calib n=120 RE1, test labels used: no | `scripts/v4_selective_prediction.py` | `analysis/test_selective/calibrated_baro_construction.json` |
| Distinct configs per method | v4 66; BARO 5, MicroRCA 5, E-Diagnosis 6, RCD 1, CIRCA 1 | `scripts/v4_config_counts.py` | `analysis/test_extra/config_counts.csv` |
| Figures | risk-coverage; utility vs lambda | `scripts/v4_make_figs.py` | `report/figs/*.png`, `*.svg` |

## 12. Provenance and reproducibility

* Dataset hashes: `sha256(data/SHA256SUMS)` = `806ab69f4347954f5b75cc10bda3db3f1b6814b0e80fceca53950799520b3a12` (1190 lines; the file lives outside the repo, next to the datasets).
* Per-case artifact tree hash, `artifacts/v4/test/` (5803 files): `9d935a7341243f5392319196260d39a9a9eb044c8bbe2a0bccd7e8000fc61d21` (sha256 over sorted `relpath<TAB>sha256` lines).
* Per-case artifact tree hash, `artifacts/v4/live/matrix/` (34 files): `e07cce87fb373be781a61a4fe208d2f666ea02539052d2bc9eb0fdf4bf670176`.
* `artifacts/v4/freeze_hashes.json` sha256 `e231b274ed680335c02aa48a69c53ba8518c92e42f714ed97a8904440d2b1521` (48 frozen files); `artifacts/v4/splits/split_manifest.json` sha256 `2921efe8b43710e84d3b0924a378aa83b365a81955ac8a715208226bdb18cbd8`.
* `artifacts/v4/environment.json` (sha256 `a852b69845a3fbdce98aaf52a52079cf64414e9c7f1c05ae69731c98ce097b10`): Python 3.9.25, causal-learn 0.1.4.8, platform Linux-5.14.0-570.148.1.el9_6.x86_64-x86_64-with-glibc2.34, 60 pinned packages (see the file for the full list).
* Analysis settings: B = 10000, seed 7, lambda = 2, kappa = 0.05; Python 3.11 venv for the analysis scripts, Python 3.9 venv for method runs (not re-run here).
* Reproduce: `make reproduce-v4 OUT=artifacts/v4/reproduced` (reads per-case artifacts only; no method is re-run; diffs the key outputs against the committed ones).

