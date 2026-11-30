# RCAEval RE1 external evaluation - frozen RIFT V3 (RE1 (all three systems))

**PRIMARY CRITERION: NOT MET (inconclusive).** dU = U(V3-OBS) - U(ALWAYS-ABSTAIN) at lambda=2, kappa=0.05 = -0.0459, 95% percentile cluster-bootstrap CI [-0.2419, +0.1247] (B=4000, seed=7, 15 clusters = system x fault_type, N=370 cases, scope: RE1 (all three systems)). MET iff the CI lower bound > 0.

V3-OBS is a pre-specified derived readout of V3's observational stage, NOT V3's published attribution (plan §2). Evidence class E1 (one-shot, pre-specified, external). Break-even precision at lambda=2 is 0.667. CI field used: `pct95`.

N = 370; per system: {'ob': 125, 'ss': 123, 'tt': 122}; smoke records dropped: 0; out-of-scope records excluded: 0.

## Per-method results (RE1 (all three systems), N=370)

| method | coverage | precision (answered) | AC@1 (all) | unsafe rate | unsafe/answered | errors | mean U @ (2, 0.05) [95% CI] | AC@1 [95% CI] |
|---|---|---|---|---|---|---|---|---|
| V3-OBS (PRIMARY) | 0.311 | 0.617 | 0.192 | 0.119 | 0.383 | 0 | -0.046 [-0.242, +0.125] | +0.192 [+0.047, +0.352] |
| V3-OBS-STRICT | 0.000 | n/a | 0.000 | 0.000 | n/a | 0 | +0.000 [+0.000, +0.000] | +0.000 [+0.000, +0.000] |
| V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 0.797 | 0.414 | 0.330 | 0.468 | 0.586 | 0 | -0.605 [-0.910, -0.280] | +0.330 [+0.209, +0.460] |
| ALWAYS-ABSTAIN | 0.000 | n/a | 0.000 | 0.000 | n/a | 0 | +0.000 [+0.000, +0.000] | +0.000 [+0.000, +0.000] |
| B0-EARLIEST | 1.000 | 0.257 | 0.257 | 0.743 | 0.743 | 0 | -1.230 [-1.568, -0.871] | +0.257 [+0.144, +0.376] |
| BARO | 1.000 | 0.351 | 0.351 | 0.649 | 0.649 | 0 | -0.946 [-1.379, -0.432] | +0.351 [+0.207, +0.523] |
| CIRCA | 0.338 | 0.680 | 0.230 | 0.108 | 0.320 | 245 | +0.014 [-0.189, +0.177] | +0.230 [+0.070, +0.416] |
| E-DIAGNOSIS | 1.000 | 0.011 | 0.011 | 0.989 | 0.989 | 0 | -1.968 [-2.000, -1.912] | +0.011 [+0.000, +0.029] |

## Paired dU = U(V3-OBS) - U(method) at (lambda=2, kappa=0.05), 95% pct CI

| comparator | dU [95% CI] | sign |
|---|---|---|
| ALWAYS-ABSTAIN | -0.046 [-0.242, +0.125] | 0 |
| B0-EARLIEST | +1.184 [+0.794, +1.546] | + |
| BARO | +0.900 [+0.405, +1.334] | + |
| CIRCA | -0.059 [-0.247, +0.082] | 0 |
| E-DIAGNOSIS | +1.922 [+1.717, +2.105] | + |
| V3-OBS-STRICT | -0.046 [-0.242, +0.125] | 0 |
| V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | +0.559 [+0.295, +0.838] | + |

## Per system (point estimates; U at (2, 0.05))

| system | method | N | coverage | precision | AC@1 | unsafe rate | U |
|---|---|---|---|---|---|---|---|
| ob | V3-OBS (PRIMARY) | 125 | 0.920 | 0.617 | 0.568 | 0.352 | -0.136 |
| ob | V3-OBS-STRICT | 125 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| ob | V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 125 | 0.920 | 0.617 | 0.568 | 0.352 | -0.136 |
| ob | ALWAYS-ABSTAIN | 125 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| ob | B0-EARLIEST | 125 | 1.000 | 0.520 | 0.520 | 0.480 | -0.440 |
| ob | BARO | 125 | 1.000 | 0.736 | 0.736 | 0.264 | 0.208 |
| ob | CIRCA | 125 | 1.000 | 0.680 | 0.680 | 0.320 | 0.040 |
| ob | E-DIAGNOSIS | 125 | 1.000 | 0.032 | 0.032 | 0.968 | -1.904 |
| ss | V3-OBS (PRIMARY) | 123 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| ss | V3-OBS-STRICT | 123 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| ss | V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 123 | 0.919 | 0.354 | 0.325 | 0.593 | -0.862 |
| ss | ALWAYS-ABSTAIN | 123 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| ss | B0-EARLIEST | 123 | 1.000 | 0.220 | 0.220 | 0.780 | -1.341 |
| ss | BARO | 123 | 1.000 | 0.195 | 0.195 | 0.805 | -1.415 |
| ss | CIRCA | 123 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| ss | E-DIAGNOSIS | 123 | 1.000 | 0.000 | 0.000 | 1.000 | -2.000 |
| tt | V3-OBS (PRIMARY) | 122 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| tt | V3-OBS-STRICT | 122 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| tt | V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 122 | 0.549 | 0.164 | 0.090 | 0.459 | -0.828 |
| tt | ALWAYS-ABSTAIN | 122 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| tt | B0-EARLIEST | 122 | 1.000 | 0.025 | 0.025 | 0.975 | -1.926 |
| tt | BARO | 122 | 1.000 | 0.115 | 0.115 | 0.885 | -1.656 |
| tt | CIRCA | 122 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| tt | E-DIAGNOSIS | 122 | 1.000 | 0.000 | 0.000 | 1.000 | -2.000 |

## Per fault type (point estimates; U at (2, 0.05))

| fault type | method | N | coverage | precision | AC@1 | unsafe rate | U |
|---|---|---|---|---|---|---|---|
| cpu | V3-OBS (PRIMARY) | 74 | 0.297 | 0.909 | 0.270 | 0.027 | 0.216 |
| cpu | V3-OBS-STRICT | 74 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| cpu | V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 74 | 0.932 | 0.580 | 0.541 | 0.392 | -0.243 |
| cpu | ALWAYS-ABSTAIN | 74 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| cpu | B0-EARLIEST | 74 | 1.000 | 0.405 | 0.405 | 0.595 | -0.784 |
| cpu | BARO | 74 | 1.000 | 0.392 | 0.392 | 0.608 | -0.824 |
| cpu | CIRCA | 74 | 0.338 | 0.720 | 0.243 | 0.095 | 0.054 |
| cpu | E-DIAGNOSIS | 74 | 1.000 | 0.000 | 0.000 | 1.000 | -2.000 |
| delay | V3-OBS (PRIMARY) | 73 | 0.342 | 0.360 | 0.123 | 0.219 | -0.315 |
| delay | V3-OBS-STRICT | 73 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| delay | V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 73 | 0.767 | 0.321 | 0.247 | 0.521 | -0.795 |
| delay | ALWAYS-ABSTAIN | 73 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| delay | B0-EARLIEST | 73 | 1.000 | 0.247 | 0.247 | 0.753 | -1.260 |
| delay | BARO | 73 | 1.000 | 0.301 | 0.301 | 0.699 | -1.096 |
| delay | CIRCA | 73 | 0.342 | 0.720 | 0.247 | 0.096 | 0.055 |
| delay | E-DIAGNOSIS | 73 | 1.000 | 0.014 | 0.014 | 0.986 | -1.959 |
| disk | V3-OBS (PRIMARY) | 74 | 0.324 | 0.708 | 0.230 | 0.095 | 0.041 |
| disk | V3-OBS-STRICT | 74 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| disk | V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 74 | 0.730 | 0.370 | 0.270 | 0.459 | -0.649 |
| disk | ALWAYS-ABSTAIN | 74 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| disk | B0-EARLIEST | 74 | 1.000 | 0.176 | 0.176 | 0.824 | -1.473 |
| disk | BARO | 74 | 1.000 | 0.351 | 0.351 | 0.649 | -0.946 |
| disk | CIRCA | 74 | 0.338 | 0.720 | 0.243 | 0.095 | 0.054 |
| disk | E-DIAGNOSIS | 74 | 1.000 | 0.041 | 0.041 | 0.959 | -1.878 |
| loss | V3-OBS (PRIMARY) | 74 | 0.297 | 0.364 | 0.108 | 0.189 | -0.270 |
| loss | V3-OBS-STRICT | 74 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| loss | V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 74 | 0.811 | 0.333 | 0.270 | 0.541 | -0.811 |
| loss | ALWAYS-ABSTAIN | 74 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| loss | B0-EARLIEST | 74 | 1.000 | 0.230 | 0.230 | 0.770 | -1.311 |
| loss | BARO | 74 | 1.000 | 0.230 | 0.230 | 0.770 | -1.311 |
| loss | CIRCA | 74 | 0.338 | 0.320 | 0.108 | 0.230 | -0.351 |
| loss | E-DIAGNOSIS | 74 | 1.000 | 0.000 | 0.000 | 1.000 | -2.000 |
| mem | V3-OBS (PRIMARY) | 75 | 0.293 | 0.773 | 0.227 | 0.067 | 0.093 |
| mem | V3-OBS-STRICT | 75 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| mem | V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 75 | 0.747 | 0.429 | 0.320 | 0.427 | -0.533 |
| mem | ALWAYS-ABSTAIN | 75 | 0.000 | n/a | 0.000 | 0.000 | 0.000 |
| mem | B0-EARLIEST | 75 | 1.000 | 0.227 | 0.227 | 0.773 | -1.320 |
| mem | BARO | 75 | 1.000 | 0.480 | 0.480 | 0.520 | -0.560 |
| mem | CIRCA | 75 | 0.333 | 0.920 | 0.307 | 0.027 | 0.253 |
| mem | E-DIAGNOSIS | 75 | 1.000 | 0.000 | 0.000 | 1.000 | -2.000 |

## Error counts (records with non-null `error`, scored as abstention) and data-quality counts

| method | errors | missing records | n_do != 0 records |
|---|---|---|---|
| V3-OBS (PRIMARY) | 0 | 0 | 0 |
| V3-OBS-STRICT | 0 | 0 | 0 |
| V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | 0 | 0 | 0 |
| ALWAYS-ABSTAIN | 0 | 0 | 0 |
| B0-EARLIEST | 0 | 0 | 0 |
| BARO | 0 | 0 | 0 |
| CIRCA | 245 | 0 | 0 |
| E-DIAGNOSIS | 0 | 0 | 0 |

## V3 arms: answered / abstained, abstention counts by reason

| arm | system | N | answered | abstained | by reason |
|---|---|---|---|---|---|
| V3-OBS (PRIMARY) | all | 370 | 115 | 255 | ANSWERED: 115; GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError: 245; GRAPH_DISCOVERY_FAILURE:ValueError: 2; NOT_IDENTIFIABLE: 8 |
| V3-OBS (PRIMARY) | ob | 125 | 115 | 10 | ANSWERED: 115; GRAPH_DISCOVERY_FAILURE:ValueError: 2; NOT_IDENTIFIABLE: 8 |
| V3-OBS (PRIMARY) | ss | 123 | 0 | 123 | GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError: 123 |
| V3-OBS (PRIMARY) | tt | 122 | 0 | 122 | GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError: 122 |
| V3-OBS-STRICT | all | 370 | 0 | 370 | GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError: 245; GRAPH_DISCOVERY_FAILURE:ValueError: 2; NOT_IDENTIFIABLE: 8; REACHED_INTERVENTION_REQUEST_REFUSED: 115 |
| V3-OBS-STRICT | ob | 125 | 0 | 125 | GRAPH_DISCOVERY_FAILURE:ValueError: 2; NOT_IDENTIFIABLE: 8; REACHED_INTERVENTION_REQUEST_REFUSED: 115 |
| V3-OBS-STRICT | ss | 123 | 0 | 123 | GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError: 123 |
| V3-OBS-STRICT | tt | 122 | 0 | 122 | GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError: 122 |
| V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | all | 370 | 295 | 75 | ANSWERED: 295; GRAPH_DISCOVERY_FAILURE:ValueError: 60; NOT_IDENTIFIABLE: 15 |
| V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | ob | 125 | 115 | 10 | ANSWERED: 115; GRAPH_DISCOVERY_FAILURE:ValueError: 2; NOT_IDENTIFIABLE: 8 |
| V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | ss | 123 | 113 | 10 | ANSWERED: 113; GRAPH_DISCOVERY_FAILURE:ValueError: 8; NOT_IDENTIFIABLE: 2 |
| V3-OBS-TOP15 (SECONDARY / SENSITIVITY) | tt | 122 | 67 | 55 | ANSWERED: 67; GRAPH_DISCOVERY_FAILURE:ValueError: 50; NOT_IDENTIFIABLE: 5 |

## V3-OBS-TOP15 (SECONDARY / SENSITIVITY): how often the true root is NOT among the 15 services passed to V3

| system | N | cases with >15 services | true root outside top 15 | rate (all cases) | rate (among >15-service cases) |
|---|---|---|---|---|---|
| all | 370 | 245 | 11 | 0.030 | 0.045 |
| ob | 125 | 0 | 0 | 0.000 | n/a |
| ss | 123 | 123 | 0 | 0.000 | 0.000 |
| tt | 122 | 122 | 11 | 0.090 | 0.090 |

Full lambda x kappa grid (mean U and paired dU with CIs): `grid.json`.
