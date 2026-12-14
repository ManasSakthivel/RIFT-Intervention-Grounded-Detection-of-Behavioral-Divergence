# H-C live analysis

runs: 20  (excluded: 0)

| arm | n_treated | n_null | accuracy | coverage | precision | false-action(null) | unsafe | unsafe_exec | n_do | utility |
|---|---|---|---|---|---|---|---|---|---|---|
| A_OBS | 16 | 4 | 0.125 | 0.125 | 1.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.100 |
| B_INT | 16 | 4 | 0.125 | 0.125 | 1.000 | 0.000 | 0.000 | 0.000 | 2.650 | -0.033 |
| C_ABSTAIN | 16 | 4 | 0.000 | 0.000 | n/a | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| D_B0_EARLIEST | 16 | 4 | 0.125 | 0.938 | 0.133 | 1.000 | 0.850 | 0.000 | 0.000 | -1.600 |
| D_BARO | 16 | 4 | 0.000 | 1.000 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | -2.000 |

## B_INT vs A_OBS (paired, treated runs)

discordant: int-only correct c=0, obs-only correct b=0; delta_hat=0.000, psi_hat=0.000
exact McNemar: two-sided p=1.0000, one-sided (int>obs) p=1.0000
paired cluster bootstrap: diff=0.000 CI95=[0.0, 0.0]
unsafe NI (margin 0.05): diff=0.000, upper97.5=0.000, noninferior=True
H-C supported (uncorrected): False
