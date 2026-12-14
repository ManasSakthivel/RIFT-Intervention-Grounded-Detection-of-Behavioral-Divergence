# V4 baselines, group A: reproduction and dev results

Runner: `scripts/v4_baseline_run.py <method> <split> [--config ID|all] [--finalize]`. Same dev (255) and calib (120) RE1 cases from `artifacts/v4/splits/split_manifest.json` for every method; test (RE2) was never loaded (guard: `RIFT_V4_TEST_UNLOCK=1` and `artifacts/v4/freeze_hashes.json`).
Per-case outputs: `artifacts/v4/baselines/<method>/<split>/` (raw ranking) and `<method>_cal/<split>/` (calibrated-abstention variant). `_cfg/` (all configs) stays on disk, git-ignored. Config log: `artifacts/v4/baseline_config_log.jsonl` (append-only; the E-Diagnosis rows appear 3x because finalize ran 3 times by accident, count each config once; a note line records this).

## Environment (deviations from the repo's Python)
- Separate Python 3.11.18 venv `/root/testproj/py311` installed with uv (interpreter in `/root/testproj/p3a/pyinst`); RCAEval 1.12.3 @ 3c3e25f (`/root/testproj/p3a/src`, editable, no torch).
- RCD: RCAEval documents it as Python 3.8 only. It runs here on 3.11 with causal-learn 0.1.2.3 overlaid with RCAEval's `lib/causallearn` (`/root/testproj/p3a/rcd_lib`, added to `sys.path` for RCD only).
- MicroRCA: RCAEval ships no MicroRCA. `run_microrca` is our re-implementation (clearly not the public code): RE1 has no traces, so the service graph is v4's static topology files (undirected), anomaly = max |z| of latency, edge weight = max |corr|, personalised PageRank.
- Service-level scoring: indicator ranks `<service>_<metric>` are folded to services by first occurrence. Abstention features (label-free): top score, margin, log #services, log #indicators, system one-hot; fitted on calib only with `attribution_v4.abstain.calibrate` (lambda=2, kappa=0.05, n_do=0), same procedure as v4. Rank-only methods (E-Diagnosis, RCD) use -rank as score.
- Tuning: <=10 configs per method on dev, chosen by dev utility of the calibrated variant (tie: AC@1, then default). Configs run: BARO 5, MicroRCA 5, E-Diagnosis 6, RCD 1 of 3, CIRCA 1 of 3.
- **Not run (cost):** RCD `b3` and `rows300` (calib done for `b3`, no dev); CIRCA `decorr0.999` and `decorr0.99_rows300` (column-pruning variants, not part of RCAEval). RCD/CIRCA are therefore reported at the RCAEval default config only.

## Dev table (255 cases)
AC@1/AC@3 from the raw ranking (no abstention); coverage, "correct&answered/n" (the v4 `ac1_all` convention) and U from the calibrated-abstention variant at lambda=2, kappa=0.05. v4 dev gate for reference: U=+0.212.

| method | chosen cfg | n | AC@1 rank | AC@3 rank | errors | coverage (cal) | correct&answered/n (cal) | U (cal) | U (no abstention) |
|---|---|---|---|---|---|---|---|---|---|
| BARO | rows150 (5 cfg) | 255 | 0.376 | 0.647 | 0 | 0.224 | 0.184 | +0.106 | -0.871 |
| CIRCA | default (1 cfg) | 255 | 0.216 | 0.310 | 170 | 0.000 | 0.000 | +0.000 | -1.353 |
| E-Diagnosis | rows300 (6 cfg) | 255 | 0.020 | 0.059 | 0 | 0.000 | 0.000 | +0.000 | -1.941 |
| RCD | default (1 cfg) | 255 | 0.318 | 0.388 | 4 | 0.012 | 0.012 | +0.012 | -1.047 |
| MicroRCA (re-impl.) | damp0.5 (5 cfg) | 255 | 0.220 | 0.635 | 0 | 0.000 | 0.000 | +0.000 | -1.341 |

Per system (AC@1 / AC@3 on dev): RCD OB 0.67/0.73, SS 0.21/0.33, TT 0.07/0.11; CIRCA OB 0.65/0.93, SS 0/0, TT 0/0 (all SS and TT cases error: Fisher-z "data correlation matrix is singular", plus timeouts; an error counts as no ranking).

## Reproduction vs published (tolerance verdicts)
Published RE1 numbers were only found in the RCAEval repo docs (`docs/AGENTS.md`, `docs/SETUP.md`); the paper text fetched had no RE1 table. Tolerance: |delta| <= 0.05 on AC@k, <= 0.15 on per-fault Avg@5.
- **BARO: PASS.** Default config, all 125 RE1-OB cases (dev+calib), service level: AC@1 0.736, AC@3 0.928 vs published 0.74 / 0.93. Top-1 identical to the earlier `artifacts/external_rcaeval` run on 370/370 cases.
- **RCD: PASS (loose).** RE1-OB Avg@5 per fault, ours vs published: cpu 0.88/0.94, mem 0.80/0.67, disk 0.72/0.68, delay 0.26/0.25, loss 0.51/0.51 (max |delta| 0.13). Granularity of the published figure is not stated, so the check is approximate.
- **CIRCA: no published RE1 reference found; verdict N/A.** Default fails on 170/255 dev cases in our environment (all SS and TT); the repo changelog notes a fix for CIRCA's silent column-order fallback, which here surfaces as errors counted as abstentions.
- **E-Diagnosis: N/A (no published RE1 reference).** AC@1 0.016-0.020 for every alpha in {0.001..0.3}; matches the earlier external run (0.011); it returns at most 3 indicators and ranks `main`/non-service columns highly.
- **MicroRCA: N/A** (re-implementation, no public RCAEval reference).
