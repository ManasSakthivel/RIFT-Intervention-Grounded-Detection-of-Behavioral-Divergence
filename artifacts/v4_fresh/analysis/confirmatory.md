# CONFIRMATORY family (PREREGISTERED: the only three tests)

One-sided; cluster bootstrap B=10000, seed 7; Holm-adjusted across the three; supported only if Holm-adjusted p < 0.025; p = (1 + #{bootstrap diff <= 0}) / (B + 1).

| test | hypothesis | n | clusters | effect [95% CI] | one-sided p | Holm p | verdict |
|---|---|---|---|---|---|---|---|
| P1 | U(v4) > U(ALWAYS-ABSTAIN) at lambda=2 | 90 | 13 | 0.167 [0.000, 0.322] | 0.030 | 0.060 | FAILED / not supported |
| P2 | U(v4_1) > U(ALWAYS-ABSTAIN) at lambda=2 | 90 | 13 | 0.233 [-0.011, 0.488] | 0.034 | 0.060 | FAILED / not supported |
| P3 | coverage(v4_1) > coverage(v4), paired by case | 90 | 13 | 0.167 [0.096, 0.247] | <0.001 | <0.001 | SUPPORTED |
