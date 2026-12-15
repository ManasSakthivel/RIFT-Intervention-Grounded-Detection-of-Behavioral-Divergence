# V4.1 baseline tuning (equal-budget attempt) - DEV DATA ONLY

Scripts: `scripts/v4_1_baseline_common.py` (grids, hashing, runners), `scripts/v4_1_baseline_tune.py run|select`, `scripts/v4_1_baseline_run.py` (frozen runner, also ALWAYS-ABSTAIN / V3-OBS).
Env: RCAEval 1.12.3 @ 3c3e25f (extra `[core]`) in `/root/testproj/venvs/rcaeval`, Python 3.11.18 (uv); `baro, circa, e_diagnosis, rcd` import OK. RCD additionally needs the
patched causal-learn overlay (stock causal-learn 0.1.2.3 + RCAEval `lib/causallearn`) at `/root/testproj/p3a/rcd_lib` (rebuilt; path hard-coded in `v4_baseline_run.RCD_LIB`).
Data: pooled dev = RE1 dev+calib (375) + RE2 (270) = 645 cases; RE3 was never loaded.
Selection criterion (as v4.1): mean utility, lambda=2, kappa*n_do=0, of the calibrated arm (`<method>_cal` = raw ranking + abstainer from `attribution_v4.abstain.calibrate`,
same 6 label-free features as v4) under leave-one-cluster-out CV (clusters = system x fault_type; calibrator fitted on the other clusters). Tie: raw AC@1, then stock default.
Config log (append-only): `artifacts/v4_1/baseline_config_log.jsonl` (122 lines = 122 distinct hashes, no duplicates). Per-config per-case caches: `/root/testproj/cache/baseline_dev/<method>/<hash>/`.

## Results (**time-boxed: tuned methods were evaluated on a random SUBSET of the 645 dev cases, see caveat 1**)
| method | grid size | configs tried (distinct) | chosen config | cases used | CV utility | CV coverage | CV precision | raw arm U / AC@1 (same cases) |
|---|---|---|---|---|---|---|---|---|
| BARO | 40 (rows x scaler x stat) | 40 | rows=100, robust, stat=p95 | 109 / 645 | +0.303 | 0.578 | 0.841 | -0.266 / 0.578 |
| MicroRCA (re-impl.) | 60 (rows x thr x damp), seeded sample of 40 incl. default | 40 | rows=300, thr=2, damp=0.5 | 98 / 645 | +0.041 | 0.071 | 0.857 | -1.184 / 0.265 |
| E-Diagnosis | 40 (rows x alpha) | 40 | rows=600, alpha=0.01 (default; all configs ~0) | 27 / 645 | 0.000 | 0.000 | - | -1.889 / 0.037 |
| RCD | 1 default (not tuned) | 1 | rows=600, gamma=5, bins=5 | 645 (v4 outputs reused) | -0.019 | 0.102 | 0.606 | -1.006 / 0.318 (13 errors) |
| CIRCA | 1 default (not tuned) | 1 | rows=600, decorr=0 | 645 (222/270 RE2 completed) | +0.016 | 0.267 | 0.686 | +0.009 / 0.313 (345 error/not-completed = abstention) |

BARO `stat=p95` and the rows grid are OUR extension of stock BARO (stock = rows 600, robust, max); E-Diagnosis grid = rows {100,200,300,450,600} x alpha {.001,.005,.01,.02,.05,.1,.2,.3}.
Abstainers (`calibration.json`) are fitted on ALL cases that the config completed (BARO 109, MicroRCA 98, E-Diag 27, RCD/CIRCA 645).

## Budget table
| method | distinct configs tried |
|---|---|
| v4 | 66 distinct |
| v4.1 | to be filled by the lead |
| BARO | 40 (v4 baseline: 5) |
| MicroRCA | 40 (v4: 5) |
| E-Diagnosis | 40 (v4: 6) |
| RCD | 1 default (unequal budget; v4: 1) |
| CIRCA | 1 default (unequal budget; v4: 1); RE2 partial 222/270 original row kept |

## Caveats
1. **Incomplete data coverage.** The 50-minute wall limit (6 CPU workers) only allowed 109 (BARO), 98 (MicroRCA) and 27 (E-Diagnosis) of the 645 cases to finish under all 40 configs
   (cases were processed in a fixed seed-7 shuffled order, so the completed set is a random subset, not stratified). CV utilities for these methods rest on ~100 cases with ~18 clusters
   of 1-8 cases: very noisy, and the max over 40 configs is optimistically biased. E-Diagnosis (27 cases) is essentially untuned. `tune.py run` is resumable (cache) - rerun it and then `select` to use all 645 cases
   BEFORE freezing; `select` re-logs (append-only, dedup by hash) and rewrites chosen_config/calibration.
2. RCD / CIRCA: one default config, per-case rankings reused from the v4 runs (same code/config; RE1 dev+calib and RE2 test outputs). Cases missing/failed/timed out count as abstention
   (CIRCA: 48 RE2 cases never completed + errors on SS/TT, total 345 errors/not-completed). Their abstainer's "#indicators" feature uses len(ranked) because the v4 stage-1 `n_indicators` was not retained; the frozen runner does the same for these two methods.
3. MicroRCA is our re-implementation (RCAEval ships none). Sieve not included (not obtainable). E-Diagnosis returns <= 3 indicators and was near-zero on every config tried.
4. Speed-ups that do not change results: per-case memo of `prepare()`/`preprocess()`; E-Diagnosis bootstrap correlation matrix computed once per (case, rows) and the alpha-quantile taken per config (identical RNG draws).
5. Runner smoke test (8 RE1 dev OB cases per method): baro, e_diagnosis, microrca, rcd (after overlay rebuild), circa, ALWAYS-ABSTAIN, V3-OBS (repo py39 env) all produce per-case JSON; `--fresh` was not run (`scripts/v4fresh_common.py` does not exist on this branch yet: `guard_fresh`, `fresh_ids`, `FRESH_VIEW` are imported lazily).
6. Calibration pooled over systems/fault types with sys_ob/sys_ss features; RE2 contains the socket fault type (unseen in RE1).
