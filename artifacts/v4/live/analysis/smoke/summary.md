# H-C live analysis

runs: 6  (excluded: 0)

| arm | n_treated | n_null | accuracy | coverage | precision | false-action(null) | unsafe | unsafe_exec | n_do | utility |
|---|---|---|---|---|---|---|---|---|---|---|
| A_OBS | 5 | 1 | 0.200 | 0.600 | 0.333 | 1.000 | 0.500 | 0.000 | 0.000 | -0.833 |
| B_INT | 5 | 1 | 0.200 | 0.600 | 0.333 | 1.000 | 0.667 | 0.167 | 3.000 | -0.983 |
| C_ABSTAIN | 5 | 1 | 0.000 | 0.000 | n/a | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| D_B0_EARLIEST | 5 | 1 | 0.200 | 1.000 | 0.200 | 1.000 | 0.833 | 0.000 | 0.000 | -1.500 |
| D_BARO | 5 | 1 | 0.000 | 1.000 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | -2.000 |

## B_INT vs A_OBS (paired, treated runs)

discordant: int-only correct c=0, obs-only correct b=0; delta_hat=0.000, psi_hat=0.000
exact McNemar: two-sided p=1.0000, one-sided (int>obs) p=1.0000
paired cluster bootstrap: diff=0.000 CI95=[0.0, 0.0]
unsafe NI (margin 0.05): diff=0.167, upper97.5=0.500, noninferior=False
H-C supported (uncorrected): False
