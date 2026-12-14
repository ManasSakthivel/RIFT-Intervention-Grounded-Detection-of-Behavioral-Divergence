# H-C live analysis

runs: 30  (excluded: 114)

| arm | n_treated | n_null | accuracy | coverage | precision | false-action(null) | unsafe | unsafe_exec | n_do | utility |
|---|---|---|---|---|---|---|---|---|---|---|
| A_OBS | 27 | 3 | 0.000 | 0.037 | 0.000 | 0.000 | 0.033 | 0.000 | 0.000 | -0.067 |
| B_INT | 27 | 3 | 0.000 | 0.037 | 0.000 | 0.000 | 0.033 | 0.000 | 2.633 | -0.198 |
| C_ABSTAIN | 27 | 3 | 0.000 | 0.000 | n/a | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| D_B0_EARLIEST | 27 | 3 | 0.148 | 0.963 | 0.154 | 1.000 | 0.833 | 0.000 | 0.000 | -1.533 |
| D_BARO | 27 | 3 | 0.148 | 1.000 | 0.148 | 1.000 | 0.867 | 0.000 | 0.000 | -1.600 |

## B_INT vs A_OBS (paired, treated runs)

discordant: int-only correct c=0, obs-only correct b=0; delta_hat=0.000, psi_hat=0.000
exact McNemar: two-sided p=1.0000, one-sided (int>obs) p=1.0000
paired cluster bootstrap: diff=0.000 CI95=[0.0, 0.0]
unsafe NI (margin 0.05): diff=0.000, upper97.5=0.000, noninferior=True
H-C supported (uncorrected): False
