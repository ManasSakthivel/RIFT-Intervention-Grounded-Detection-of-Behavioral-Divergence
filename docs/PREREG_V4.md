# RIFT v4 preregistration (DRAFT, not tagged)

Status: DRAFT written before the preregistration tag. After the tag no code, configuration, threshold, split or analysis rule may change
(`scripts/v4_freeze.py` hashes the test path; every test runner refuses to start unless `RIFT_V4_TEST_UNLOCK=1` and all hashes match).
All placeholders were filled before tagging.

## 1. Objects under test

* **v4**: `src/rift/attribution_v4`, config `artifacts/v4/frozen_config.json` (`k10_topo1_wt1_wa0.3_wd0_C0.1`: top-10 prefilter, external
  call-graph topology prior on, ranking weights (1, 0.3, 0), calibrated abstainer C = 0.1 fitted on calib only). Observational (no intervention) on RE2.
* **Baselines, frozen configs** (`artifacts/v4/baselines_frozen_config.json`): BARO, CIRCA, E-Diagnosis, RCD (RCAEval 1.12.3 @ 3c3e25f, py311 venv),
  MicroRCA (re-implementation, `scripts/v4_baseline_run.py`), each in two variants: raw (every ranked case answered) and `_cal` (abstention threshold
  fitted on calib with the same procedure as v4). Group B: B0-EARLIEST, B0-EARLIEST-TOPO, B0-EARLIEST-ABSTAIN, ALWAYS-ABSTAIN, frozen V3-OBS
  (`src/rift/attribution_v3`, `src/rift/fci`, tag `v3-frozen`; first intervention target = its single answer, no interventions executed).
  ORACLE-ROOT is an upper-bound reference and is never a comparator.
* Sieve was not obtainable (no runnable public code, `docs/V4_SIEVE.md`); it is not run and no re-implementation carries its name.

## 2. Data and splits

* Manifest `artifacts/v4/splits/split_manifest.json`, SHA-256 `2921efe8b43710e84d3b0924a378aa83b365a81955ac8a715208226bdb18cbd8`
  (recomputed at drafting time; the sidecar `.sha256` agrees). Seed 20260401, generator `scripts/v4_make_split.py`.
* dev = RCAEval RE1 minus calib (255 cases); calib = RE1, group-level (system + root service + fault type, all reps together), 120 cases;
  both are spent data and only used for design and calibration.
* **test = RCAEval RE2, OB / SS / TT, 270 cases** (3 systems x 6 fault types x 15; fault types cpu, mem, disk, delay, loss, **socket**).
  `socket` is unseen in dev and flows through as an ordinary case (no special handling, no exclusion).
  RE2 shares the three testbeds and root-cause services with RE1, so it is fresh in runs but not in systems.
* RE3 (90 cases, code-level faults) is **not used**. Case ids collide between RE1 and RE2 (195 identical ids); all test code reads the RE2 view
  explicitly and shares no cache with the RE1 dev cache.
* Adapter wiring (not tuning): metrics-only RE2 views are read through `src/rift/external/rcaeval_adapter.py` (suite autodetected); metrics are
  aggregated per service by the adapter (columns `<service>_<metric>`, prefix before the last underscore). RCAEval baselines are called with the same
  dataset string family as in dev (`re1-<system>`), which only switches the generic preprocessing on.
* `n_services` = number of per-service series the adapter hands to the method (the width FCI would see); `n_cols` = non-time columns of `data.csv`.
  Both are written into every v4 and V3-OBS test record.

## 3. Metrics (analysis code: `scripts/v4_analyze.py`, validated on dev only)

* **AC@1** = (answered and predicted root = true root) / n (abstention is a miss); **AC@1-rank** = top-1 of the full ranking correct / n (ignores abstention);
  **AC@3** = true root among the first 3 ranked services / n (single-answer methods: their one entry, so AC@3 = AC@1).
* **coverage** = answered / n; **precision** = correct / answered; wrong-answer rate = answered and wrong / n.
* **Unsafe rate**: not defined offline (no action is executed on RE2); reported n/a. It is defined only for the live study (H-C).
* **Utility** U = mean(correct - lambda * wrong_answered - kappa * n_do), lambda = 2, kappa = 0.05 (n_do = 0 offline). **Break-even lambda** =
  (correct - kappa * sum n_do) / wrong_answered (inf if never wrong).
* Coverage-precision curve: sweep of the method's abstention score over cases with a ranking; break-even precision lambda/(1+lambda) is drawn.
* Per-system and per-fault-type tables (no inference, descriptive).

## 4. Statistics

* Cluster bootstrap, clusters = system x fault type (18 on RE2), 10000 resamples with replacement, fixed seed 7, ratio estimator, 95% percentile CIs.
  Paired comparisons use the same cases and the same resamples. Only 18 clusters: CIs are wide by design; this is accepted.
* Bootstrap p-value (one-sided, diff > 0) = (1 + #{b: diff_b <= 0}) / (B + 1); two-sided = min(1, 2 min(p_gt, p_lt)).
* **Confirmatory family** (Holm step-down, one-sided alpha 0.025, matching the 95% two-sided CI): {H-A, H-B, H-C}. A claim is supported iff its Holm-adjusted
  p < 0.025. H-A uses an intersection-union rule (p = max of its two component p-values).
* **Secondary / exploratory** (reported, not confirmatory): paired v4 vs every baseline (raw and `_cal`) for U, AC@1 and coverage, Holm-corrected within each metric family
  (two-sided), AC@3, AC@1-rank, per-system / per-fault tables, curves.
* Utility sensitivity (other lambda values) is exploratory.

## 5. Hypotheses

* **H-A (coverage and accuracy over frozen V3).** On RE2, with v4 and V3-OBS on the same 270 cases: (i) coverage(v4) - coverage(V3-OBS) > 0 and
  (ii) AC@1(v4) - AC@1(V3-OBS) > 0, each with the paired cluster-bootstrap, both Holm-adjusted p < 0.025 (intersection-union), AND (iii) zero v4 cases abstain or
  fail with `SubgraphTooLargeError` (counted in the v4 record fields `error` / `fci`, over all 270 cases, including every case in the 23-238-column range of the master plan; the ranges of `n_services` and `n_cols` actually observed are reported).
  H-A fails if any of (i)-(iii) fails.
* **H-B (value over doing nothing).** U(v4) - U(ALWAYS-ABSTAIN) at lambda = 2, kappa = 0.05 on RE2: lower bound of the paired 95% cluster-bootstrap CI > 0
  (ALWAYS-ABSTAIN has U = 0 on every case, so this is U(v4) > 0); Holm-adjusted p < 0.025.
* **H-C (live, OB testbed; interventional vs observational).** On the live Online Boutique study (N = `128 treated incidents (4 reps x 32 service-by-fault cells) + 16 null windows, seed 4, matrix artifacts/v4/live/matrix/matrix.json` paired runs,
  target design: delta = 0.15, psi = 0.35 per the power file, `N = 128 treated pairs; power 0.87 at delta 0.20, 0.61 at delta 0.15 (so a true 15-point effect is likely missed)`), the same incident windows are scored by v4 with interventions + concurrent control service and by v4 observational-only.
  Primary: the correct-root accuracy of interventional v4 exceeds observational v4, exact two-sided McNemar test on discordant pairs (paired bootstrap as sensitivity),
  one-sided in the direction interventional > observational for the Holm family. Safety co-primary: unsafe rate of interventional v4 is non-inferior to observational v4 with margin
  `0.05 absolute` (one-sided 97.5% upper bound of the paired difference below the margin). H-C is supported only if both parts hold.
  Null windows (12.5%) are excluded from the accuracy comparison and used for the false-action rate.

## 6. Decision tree (fixed in advance)

1. Any hash mismatch or unlock missing -> no test run is made.
2. Run `scripts/v4_test_all.py` once. Crashes (missing record or unreadable case) are logged with case id; method-level errors are results (scored as abstention).
3. If H-A, H-B hold: v4 is reported as superior to V3-OBS and as net-useful at lambda = 2. If H-B holds and H-A fails: v4 is net-useful but the improvement over V3 is not shown.
   If H-B fails: v4 is not shown to beat abstaining at lambda = 2; the break-even lambda and curve are reported as the main result.
4. H-C is judged independently on the live study. Failure of H-C is reported as such; no further runs.
5. No claim of top-1 superiority is made unless it is listed above. **Top-1 superiority over B0-EARLIEST-TOPO is NOT a preregistered claim**: on dev B0-EARLIEST-TOPO
   answers every case with AC@1 0.341, above v4's AC@1 (0.251 with abstention counted as a miss; its coverage is only 0.271). It is reported as a secondary comparison whatever the outcome.
6. Negative or mixed results are reported in full in the same form as positive ones.

## 7. Exclusion and crash policy

* No case is excluded after the tag. All 270 RE2 cases are in every denominator. A case where a method errors or times out (900 s v4, 1500 s RCAEval baselines, 1800 s V3) counts as an abstention.
* A **crash** (process death, missing per-case record, or unreadable case file) is logged with its case id in `artifacts/v4/test/crash_ledger.jsonl`.
  Nothing is ever rerun automatically; a second plain run into a non-empty output directory is refused. Only the explicit flag `--retry-crashed` re-runs exactly the
  crashed cases, keeps the first-attempt records in `_crashed_first_attempt/` and appends to `retry_ledger.jsonl`. Retries are reported with the results. A case that still has no record is counted as an abstention.
* The test run happens once per method with the frozen code and configs; no tuning, threshold, window or hyper-parameter changes after seeing any RE2 output.

## 8. Configurations tried (all on dev/calib; logs are append-only)

* v4: `artifacts/v4/config_log.jsonl` has 109 entries (plus one note line) covering 66 distinct configuration ids (`artifacts/v4/calibration/*`): k in {10, 15, 20}, topology on/off, ranking
  weights, abstainer C in {0.1, 1}, prefilter off, drift, robust FCI, abstain mode variants. The frozen config is the one named in section 1.
* Baselines: `artifacts/v4/baseline_config_log.jsonl` (31 lines; the E-Diagnosis rows were written three times by duplicate finalize jobs and are counted once; plus one note line).
  Distinct configs tried: BARO 5, MicroRCA 5, E-Diagnosis 6, RCD 1 (default only, compute limit), CIRCA 1 (default only, compute limit) = 18. Chosen: BARO `rows150`, CIRCA `default`,
  E-Diagnosis `rows300`, RCD `default`, MicroRCA `damp0.5`. The calibrated variants of E-Diagnosis and CIRCA (and MicroRCA, RCD nearly) are degenerate (always abstain or almost) on dev; this is reported, not repaired.
* Group B: B0-EARLIEST and B0-EARLIEST-TOPO: 0 tuned configs (|z| >= 3 fixed); B0-EARLIEST-ABSTAIN: 3 (C in {0.1, 1, 10}), chosen C = 0.1; V3-OBS: 0 (frozen).
* The test run adds no configuration: one per method.

## 9. Known dev results (spent data, for transparency; not evidence for the claims)

dev n = 255, 15 clusters, 10000 resamples (`artifacts/v4/analysis/dev/report.md`): v4 U = +0.212 [0.074, 0.367], coverage 0.271, precision 0.928, AC@1 0.251, AC@1-rank 0.478, AC@3 0.796;
V3-OBS U = +0.043 [-0.110, 0.207], coverage 0.302, AC@1 0.216; B0-EARLIEST-TOPO AC@1 0.341 (answers everything, U = -0.976); all raw baselines have negative U; the calibrated baselines have U in [0, 0.106].
v4 abstains on all Train Ticket cases in dev; the topology prior was neutral. H-A as defined here would NOT have been supported on dev (v4 coverage is below V3-OBS); this is a known risk.

## 10. Deviations from the master plan

* No paper-style claims are preregistered beyond H-A, H-B, H-C.
* Sieve not obtainable (section 1).
* RE3 not used.
* Per-service aggregation of the RE2/RE1 metric columns is done by the adapter (not by each method), so every method sees the same inputs; RCAEval baselines use their own raw-column preprocessing on `data.csv`.
* CIRCA and RCD were tuned over 1 config each (compute limit); E-Diagnosis and CIRCA calibrated variants are degenerate.
* Calibration is group-level (revised before any tuning).
* The live study (H-C) uses the Online Boutique testbed only; its N is set by the pilot power analysis.

## 11. Artifacts

`artifacts/v4/test/<method>/<case>.json` (one record per case), `run_manifest.jsonl`, `crash_ledger.jsonl`, `retry_ledger.jsonl`; analysis in `artifacts/v4/analysis/test/`
(`scripts/v4_analyze.py --split test [--hc-p P]`). Freeze: `scripts/v4_freeze.py --config artifacts/v4/frozen_config.json` -> `artifacts/v4/freeze_hashes.json`.

## Live dev result (known before tagging)
On 20 live-dev incidents (seed 2004; 16 treated, 4 null; artifacts/v4/live/live_dev, config_log.jsonl with 10 configs) interventional v4 gave NO gain over observational v4 (zero discordant pairs; accuracy 2/16 for both; B pays ~2.65 probes/run). H-C is expected to fail; it is tested anyway. Pilot/smoke data predate the egress priomap fix and are not evidence.

## Freeze
artifacts/v4/freeze_hashes.json SHA-256: e231b274ed680335c02aa48a69c53ba8518c92e42f714ed97a8904440d2b1521 (48 files). Split manifest SHA-256: 2921efe8b43710e84d3b0924a378aa83b365a81955ac8a715208226bdb18cbd8. Test (RE2) untouched at tag time.
