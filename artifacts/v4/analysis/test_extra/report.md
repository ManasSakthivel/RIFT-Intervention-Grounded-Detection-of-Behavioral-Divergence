# v4 extra analysis on RE2 test (re-scoring only; no new method runs)

B=10000 cluster-bootstrap (system x fault_type clusters), seed 7, kappa=0.05, 95% percentile CIs; same Boot class as scripts/v4_analyze.py.

## (3) Paired v4 vs BARO utility, lambda sweep

**Label: EXPLORATORY.** docs/PREREG_V4.md section 3 defines break-even lambda only per method, as (correct - kappa*sum n_do)/wrong_answered, i.e. the lambda at which that method's own U equals ALWAYS-ABSTAIN (U=0); the confirmatory test H-B is v4 vs ALWAYS-ABSTAIN at lambda=2 only. A per-baseline paired break-even lambda (v4 vs BARO / BARO_cal) and the lambda sweep 0..5 are NOT specified in the prereg.

Break-even of the paired difference: lambda* = (dC - kappa dN)/dW with d = v4 minus baseline (sums over the 270 cases); D(lambda) = mean U_v4 - mean U_baro is linear in lambda. CI = percentile over resamples where the crossing is genuine (v4 has fewer wrong answers and lower U at lambda=0, so lambda*>0); the fraction of such resamples is reported. nan point estimate = no crossing at lambda>=0 (for baro_cal v4 has more corrects AND fewer wrong answers, i.e. it is ahead at every lambda>=0 in point estimate; dU(0) CI includes 0 and dominance is not established in about 85% of resamples).

| baseline | dC | dW | dU at lambda=0 | break-even lambda* | 95% CI | frac genuine crossing | frac dW>=0 |
|---|---|---|---|---|---|---|---|
| baro | -120 | -78 | -0.444 | 1.54 | [0.96, 2.55] | 1.000 | 0.000 |
| baro_cal | 20 | -33 | 0.074 | nan | [0.02, 0.63] | 0.146 | 0.002 |

Sweep (dU = v4 - baseline [95% CI]); full grid in paired_vs_baro_sweep.csv; plot paired_vs_baro_lambda.png.

| lambda | v4-baro | v4-baro_cal |
|---|---|---|
| 0 | -0.444 [-0.570, -0.330] | 0.074 [-0.063, 0.215] |
| 0.5 | -0.300 [-0.452, -0.163] | 0.135 [0.022, 0.250] |
| 1 | -0.156 [-0.341, 0.015] | 0.196 [0.085, 0.304] |
| 1.5 | -0.011 [-0.228, 0.193] | 0.257 [0.133, 0.380] |
| 2 | 0.133 [-0.119, 0.374] | 0.319 [0.170, 0.474] |
| 2.5 | 0.278 [-0.009, 0.556] | 0.380 [0.198, 0.578] |
| 3 | 0.422 [0.100, 0.737] | 0.441 [0.222, 0.685] |
| 3.5 | 0.567 [0.207, 0.920] | 0.502 [0.244, 0.793] |
| 4 | 0.711 [0.315, 1.104] | 0.563 [0.263, 0.904] |
| 4.5 | 0.856 [0.424, 1.289] | 0.624 [0.281, 1.013] |
| 5 | 1.000 [0.530, 1.474] | 0.685 [0.300, 1.122] |

## (4a) Common-case table: the 222 cases CIRCA completed (cases in artifacts/v4/test/circa), lambda=2

| method | n | AC@1 | AC@3 | coverage | precision | wrong rate | U | break-even lambda |
|---|---|---|---|---|---|---|---|---|
| v4 | 222 | 0.311 [0.206, 0.404] | 0.923 [0.859, 0.971] | 0.320 [0.218, 0.409] | 0.972 [0.900, 1.000] | 0.009 [0.000, 0.028] | 0.293 [0.171, 0.397] | 34.50 [7.12, 46.50] |
| baro | 222 | 0.671 [0.591, 0.748] | 0.905 [0.844, 0.955] | 1.000 [1.000, 1.000] | 0.671 [0.591, 0.748] | 0.329 [0.252, 0.409] | 0.014 [-0.227, 0.243] | 2.04 [1.43, 3.04] |
| baro_cal | 222 | 0.225 [0.086, 0.363] | 0.905 [0.844, 0.955] | 0.383 [0.144, 0.611] | 0.588 [0.460, 0.700] | 0.158 [0.056, 0.268] | -0.090 [-0.246, 0.030] | 1.43 [0.85, 2.33] |
| circa | 222 | 0.563 [0.414, 0.687] | 0.734 [0.562, 0.856] | 0.788 [0.608, 0.914] | 0.714 [0.613, 0.821] | 0.225 [0.130, 0.313] | 0.113 [-0.122, 0.359] | 2.50 [1.56, 4.65] |
| circa_cal | 222 | 0.000 [0.000, 0.000] | 0.734 [0.562, 0.856] | 0.000 [0.000, 0.000] | nan [nan, nan] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | nan [nan, nan] |
| e_diagnosis | 222 | 0.005 [0.000, 0.014] | 0.063 [0.020, 0.112] | 1.000 [1.000, 1.000] | 0.005 [0.000, 0.014] | 0.995 [0.986, 1.000] | -1.986 [-2.000, -1.958] | 0.00 [0.00, 0.01] |
| e_diagnosis_cal | 222 | 0.000 [0.000, 0.000] | 0.063 [0.020, 0.112] | 0.000 [0.000, 0.000] | nan [nan, nan] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | nan [nan, nan] |
| rcd | 222 | 0.455 [0.306, 0.593] | 0.559 [0.431, 0.671] | 0.968 [0.936, 0.992] | 0.470 [0.319, 0.607] | 0.514 [0.383, 0.652] | -0.572 [-1.000, -0.174] | 0.89 [0.46, 1.56] |
| rcd_cal | 222 | 0.014 [0.000, 0.027] | 0.559 [0.431, 0.671] | 0.014 [0.000, 0.027] | 1.000 [1.000, 1.000] | 0.000 [0.000, 0.000] | 0.014 [0.000, 0.027] | inf [nan, nan] |
| microrca | 222 | 0.324 [0.235, 0.403] | 0.770 [0.676, 0.850] | 1.000 [1.000, 1.000] | 0.324 [0.235, 0.403] | 0.676 [0.597, 0.765] | -1.027 [-1.294, -0.791] | 0.48 [0.31, 0.68] |
| microrca_cal | 222 | 0.000 [0.000, 0.000] | 0.770 [0.676, 0.850] | 0.000 [0.000, 0.000] | nan [nan, nan] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | nan [nan, nan] |
| B0-EARLIEST | 222 | 0.441 [0.344, 0.524] | 0.824 [0.707, 0.911] | 1.000 [1.000, 1.000] | 0.441 [0.344, 0.524] | 0.559 [0.476, 0.656] | -0.676 [-0.968, -0.429] | 0.79 [0.51, 1.11] |
| B0-EARLIEST-TOPO | 222 | 0.446 [0.349, 0.527] | 0.842 [0.734, 0.925] | 1.000 [1.000, 1.000] | 0.446 [0.349, 0.527] | 0.554 [0.473, 0.651] | -0.662 [-0.953, -0.418] | 0.80 [0.52, 1.13] |
| B0-EARLIEST-ABSTAIN | 222 | 0.194 [0.126, 0.259] | 0.824 [0.707, 0.911] | 0.275 [0.185, 0.357] | 0.705 [0.576, 0.850] | 0.081 [0.034, 0.131] | 0.032 [-0.078, 0.144] | 2.39 [1.35, 5.56] |
| ALWAYS-ABSTAIN | 222 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | nan [nan, nan] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | nan [nan, nan] |
| ORACLE-ROOT | 222 | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 0.000 [0.000, 0.000] | 1.000 [1.000, 1.000] | inf [nan, nan] |
| V3-OBS | 222 | 0.514 [0.365, 0.636] | 0.514 [0.365, 0.636] | 0.716 [0.548, 0.833] | 0.717 [0.591, 0.832] | 0.203 [0.113, 0.292] | 0.108 [-0.155, 0.351] | 2.53 [1.42, 5.29] |

Paired U(lambda=2), v4 minus each method on these cases (exploratory; no multiplicity adjustment):

| baseline | dU [CI] | p two-sided |
|---|---|---|
| baro | 0.279 [0.081, 0.467] | 0.0072 |
| baro_cal | 0.383 [0.215, 0.538] | 0.0004 |
| circa | 0.180 [-0.023, 0.374] | 0.0860 |
| circa_cal | 0.293 [0.171, 0.397] | 0.0002 |
| e_diagnosis | 2.279 [2.143, 2.394] | 0.0002 |
| e_diagnosis_cal | 0.293 [0.171, 0.397] | 0.0002 |
| rcd | 0.865 [0.522, 1.225] | 0.0002 |
| rcd_cal | 0.279 [0.159, 0.384] | 0.0002 |
| microrca | 1.320 [1.103, 1.550] | 0.0002 |
| microrca_cal | 0.293 [0.171, 0.397] | 0.0002 |
| B0-EARLIEST | 0.968 [0.808, 1.162] | 0.0002 |
| B0-EARLIEST-TOPO | 0.955 [0.793, 1.149] | 0.0002 |
| B0-EARLIEST-ABSTAIN | 0.261 [0.148, 0.366] | 0.0004 |
| ALWAYS-ABSTAIN | 0.293 [0.171, 0.397] | 0.0002 |
| V3-OBS | 0.185 [0.018, 0.355] | 0.0308 |

## (4b) Method inventory (RE2; per-case files in artifacts/v4/test/<label>/, excluding summary.json)

| method | labels | N completed /270 | N among the 222 common | notes |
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

Note: a per-case file carrying an error field counts as completed (scored as abstention per prereg); CIRCA has files for 222 cases only.
