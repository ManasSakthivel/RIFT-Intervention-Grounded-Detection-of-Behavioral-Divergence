# Preregistration addendum: v4 / v4.1 on RCAEval RE3 (out-of-distribution test)

Status: written and committed BEFORE any method was run on RE3. Git tag `prereg-v4-fresh` marks this commit. Results will be reported whichever way they go; no threshold, config, dataset or test is changed after seeing them.

## 1. What this is (and is not)
* **Dataset:** RCAEval RE3 (Zenodo 14590730), 90 cases, 3 systems (OB, SS, TT), code-level fault types f1-f5 (f1 incorrect parameter values, f2 missing parameters, f3 missing function call, f4 incorrect return values, f5 missing exception handlers). Case list: `artifacts/v4_fresh/case_manifest.json`, SHA-256 `aa276dbcfa20529ce484b917747f09853a7065e21eeec3f6f36dae5fcaeeac3a` (all 90 usable by structural checks only; no method has been run on RE3; details in `docs/FRESH_DATA_NOTES.md`).
* **RE3 is NOT a replication.** It reuses the same three testbed systems as RE1/RE2 (so it only partly addresses the single-benchmark-family weakness) but is a *different fault family* (code-level faults) from the service-level resource/network faults v4 was designed and calibrated for. It is an out-of-distribution test. Low coverage is expected. Power for P1 and P2 may be very low.
* Expected number of answered cases: v4 answered 26.7% of RE2. On RE3 we expect fewer, roughly 0-25 of 90 answered cases for v4 and for v4.1. If a method answers fewer than 10 RE3 cases its result is reported as underpowered and not interpreted. If a method answers 0 cases its utility is exactly 0 and P1/P2 (utility > 0) are reported as not supported.

## 2. Frozen methods (hashes)
* v4: tag `v4-release`; `artifacts/v4/frozen_config.json` SHA-256 `d3e378d1f9cef18581f070d0dccb933f0f7b51c87dc75b808663b11a4a7da88f`; `artifacts/v4/freeze_hashes.json` SHA-256 `e231b274ed680335c02aa48a69c53ba8518c92e42f714ed97a8904440d2b1521` (one known unhashed post-freeze analysis script, see OPEN_FLAWS 50; all hashed files must match).
* v4.1: calibration-only change (new files under `src/rift/attribution_v4_1/`); `artifacts/v4_1/freeze_hashes.json` SHA-256 `d92a94a33c11e03ae6d16d7db2911de9e0ed3173cd1a0fbb2c8a85d83d58f2ba`. Final config `v41_ext_C1_bayes_sys_p0.6667_g0.03-0-0` (hash 3ebe106bbf17), chosen among 29 distinct configurations (cap 40) by leave-one-cluster-out CV mean dev utility (lambda=2, kappa=0.05) on RE1+RE2 pooled; dev evidence only (see `docs/V4_1_DEV_REPORT.md`).
* V3-OBS (tag v3-frozen), ALWAYS-ABSTAIN, and baselines BARO, MicroRCA (re-implementation), E-Diagnosis, RCD, CIRCA with frozen configs under `artifacts/v4_1/baselines/` (all covered by `artifacts/v4_1/freeze_hashes.json`; per-file hashes are listed there).

## 3. Metrics
Coverage; precision when answered; wrong-answer rate (wrong/n); AC@1; AC@3; utility at lambda = 2, kappa = 0.05 (U = (correct - 2*wrong - kappa*interventions)/n, same definition as `scripts/v4_analyze.py`; no interventions are used, so kappa has no effect); break-even lambda.

## 4. Clusters and statistics
Clusters = system x fault type: 12 (OB: f1-f5; SS: f1-f4; TT: f1-f4) with 3-10 cases each. Fewer than 6 clusters would make CIs unreliable; 12 is above that but small. 95% cluster bootstrap (resample clusters), B = 10000, seed 7. One-sided p = (1 + #{bootstrap difference <= 0}) / (B + 1). Holm correction over the confirmatory family, alpha = 0.025 one-sided (same convention as `scripts/v4_analyze.py`). Scripts: `scripts/v4fresh_analyze.py` (tested on RE2, where it reproduces the committed v4 table).

## 5. Confirmatory family (exactly three one-sided tests)
* **P1:** frozen v4 utility > 0 vs ALWAYS-ABSTAIN (lambda = 2).
* **P2:** v4.1 utility > 0 vs ALWAYS-ABSTAIN (lambda = 2).
* **P3:** v4.1 coverage > v4 coverage (paired by case).

Everything else (paired comparisons with BARO and V3-OBS, lambda sweep, risk-coverage, per-cluster tables) is EXPLORATORY and labelled so. No claim of higher accuracy or coverage than BARO or V3-OBS will be made.

## 6. Known deviations from the intended protocol (stated before the run)
1. **Baseline tuning used a subset of the dev data.** BARO, MicroRCA and E-Diagnosis each got 40 distinct configurations (grids: BARO 40, MicroRCA 60 sampled to 40, E-Diagnosis 40), the same count class as the v4.1 cap (29 tried), but because of the time limit each was scored only on the subset of the 645 dev cases that finished under all its configurations (BARO 109, MicroRCA 98, E-Diagnosis 27). E-Diagnosis is effectively untuned. Budgets are equal in number of configurations but NOT in data used; baselines are probably under-tuned. RCD and CIRCA have one default config each (unequal). See `docs/V4_1_BASELINE_TUNING.md`.
2. The baseline environment (RCAEval 1.12.3, pinned commit) runs on Python 3.11 installed with uv; v4/v4.1 run on the py39 canonical environment.
3. RE1/RE2 were re-downloaded and rebuilt into views (frozen v4 reproduction verified on 20 cases); earlier VM artifacts were not available.
4. Time limit: the one-shot run on RE3 is scheduled after this commit; if it cannot be completed within the time box the status will be recorded as NOT DONE and no partial numbers will be presented as results.
