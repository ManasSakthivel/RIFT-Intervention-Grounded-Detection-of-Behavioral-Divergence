# EXPLORATORY selective-prediction analysis (RE2 test, existing per-case results; no method run)

B=10000 cluster bootstrap (system x fault_type), seed 7; matched coverage = 0.2667 (72/270).

| method | n scored | selective accuracy at matched coverage [95% CI] | AURC [CI] (lower better) | AURC up to matched coverage [CI] |
|---|---|---|---|---|
| v4 | 270 | 0.972 [0.833, 1.000] | 0.157 [0.079, 0.268] | 0.006 [0.000, 0.056] |
| BARO (cal. score) | 270 | 0.681 [0.514, 0.833] | 0.278 [0.199, 0.349] | 0.199 [0.142, 0.323] |
| BARO (raw top-1 score) | 270 | 0.653 [0.361, 0.972] | 0.280 [0.159, 0.437] | 0.147 [0.003, 0.496] |
| RCD (cal. score) | 261 | 0.750 [0.361, 0.889] | 0.410 [0.264, 0.613] | 0.191 [0.073, 0.424] |
| MicroRCA (cal. score) | 270 | 0.458 [0.236, 0.625] | 0.634 [0.500, 0.748] | 0.583 [0.311, 0.769] |
| B0-EARLIEST (cal. score) | 270 | 0.639 [0.528, 0.819] | 0.444 [0.328, 0.570] | 0.322 [0.129, 0.487] |
