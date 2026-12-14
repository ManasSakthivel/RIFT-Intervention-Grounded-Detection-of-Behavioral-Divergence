# RIFT v4: paper readiness (DRAFT skeleton)

Placeholders `<<RESULT>>` are filled only from `scripts/v4_report.py` output after the one-shot test and the confirmatory live matrix are complete.
No claim below is supported until its row is filled. Negative or mixed results go in the same form as positive ones (PREREG section 6).

Regenerate everything: `python scripts/v4_report.py --out artifacts/v4/report` (Python 3.11 venv `py311`), which calls
`scripts/v4_analyze.py --split test` -> `artifacts/v4/analysis/test/` and `scripts/v4_live_analyze.py artifacts/v4/live/matrix` -> `artifacts/v4/live/analysis/confirmatory/`.
If H-C is in the Holm family, rerun test analysis with `--hc-p <one-sided p from the live summary>`.

## 1. Claim -> script -> artifact

| Claim | Definition (PREREG) | Script | Artifact | Result |
|---|---|---|---|---|
| H-A (i) coverage v4 > V3-OBS, Holm p < 0.025 | section 5 | `v4_analyze.py --split test` | `analysis/test/confirmatory.json`, `paired.csv` | <<RESULT>> |
| H-A (ii) AC@1 v4 > V3-OBS, Holm p < 0.025 (intersection-union) | section 5 | same | same | <<RESULT>> |
| H-A (iii) zero v4 abstain/`SubgraphTooLargeError` over all 270 cases | section 5 | `v4_report.py` (failure summary) | `report/failure_summary.json` | <<RESULT>> |
| H-A overall (fails if any of i-iii fails) | section 5 | -- | -- | <<RESULT>> |
| H-B utility U(v4) > 0 at lambda = 2 (vs ALWAYS-ABSTAIN), Holm p < 0.025 | section 5 | `v4_analyze.py --split test` | `confirmatory.json`, `main_table.csv` | <<RESULT>> |
| H-B break-even lambda and curves | section 3 | same | `curves.csv`, `coverage_precision.png` | <<RESULT>> |
| H-C accuracy: interventional > observational v4 (exact McNemar, one-sided) | section 5 | `v4_live_analyze.py` | `live/analysis/confirmatory/summary.json` | <<RESULT>> |
| H-C safety: unsafe-rate non-inferiority, margin 0.05 | section 5 | same | same | <<RESULT>> |
| H-C overall (both parts) | section 5 | same | same | <<RESULT>> |
| False-action rate on null windows (12.5%) | section 5 | same | same | <<RESULT>> |
| v4 vs BARO / CIRCA / E-Diagnosis / RCD / MicroRCA (raw and `_cal`) | secondary | `v4_analyze.py` | `paired.csv`, `main_table.csv` | <<RESULT>> |
| v4 vs B0-EARLIEST, B0-EARLIEST-TOPO, B0-EARLIEST-ABSTAIN, ALWAYS-ABSTAIN, V3-OBS | secondary (top-1 vs B0-EARLIEST-TOPO is NOT preregistered) | same | same | <<RESULT>> |
| Per-system and per-fault tables | secondary | same | `per_system.csv`, `per_fault.csv` | <<RESULT>> |
| Train Ticket abstention | failure analysis | `v4_report.py` | `report/failure_v4_by_group.csv`, `failure_summary.json` | <<RESULT>> |
| Unseen `socket` fault | failure analysis | `v4_report.py` | `failure_summary.json` | <<RESULT>> |
| Ablations (topology, prefilter, drift, robust FCI, abstain mode, weights, C, k) | dev only, spent data | `v4_report.py` | `report/ablation_v4_dev.csv`, `artifacts/v4/config_log.jsonl`, `artifacts/v4/calibration/*`, `artifacts/v4/dev/*` | <<RESULT>> (dev; not evidence for the claims) |
| Baseline tuning effort | transparency | `v4_report.py` | `report/ablation_baselines_dev.csv`, `baseline_config_log.jsonl` | <<RESULT>> |
| Live-dev configs | transparency | `v4_report.py` | `report/ablation_live_dev.csv`, `live/config_log.jsonl` | <<RESULT>> |
| Runtime / cost (runtime_s, n_do per case) | cost | `v4_report.py` | `report/runtime_cost.csv`, `artifacts/v4/costs/measured_costs.json` | <<RESULT>> |

## 2. Decision tree (PREREG section 6) and outcome

1. Hash mismatch or unlock missing -> no test run.
2. One run of `scripts/v4_test_all.py`; crashes logged with case id; method errors are results (abstention).
3. H-A and H-B hold -> v4 superior to V3-OBS and net-useful at lambda = 2. H-B holds, H-A fails -> net-useful, improvement over V3 not shown. H-B fails -> not shown to beat abstaining at lambda = 2; break-even lambda and curve are the main result.
4. H-C judged independently on the live study; failure reported as such; no further runs.
5. No top-1 superiority claim beyond what is listed; B0-EARLIEST-TOPO comparison is secondary.
6. Negative/mixed results reported in full.

Outcome: **<<OUTCOME: H-A = <<RESULT>>, H-B = <<RESULT>>, H-C = <<RESULT>> -> branch <<N>>>>**

## 3. Checklist (fill with values and the command that produced them)

| Item | Expected | Observed |
|---|---|---|
| Prereg tag `prereg-v4` commit hash | `git rev-parse prereg-v4` | <<HASH>> |
| `freeze_hashes.json` SHA-256 | e231b274ed680335c02aa48a69c53ba8518c92e42f714ed97a8904440d2b1521 (48 files) | <<HASH>> |
| All frozen files still match their hashes | `python scripts/v4_freeze.py` verify mode | <<PASS/FAIL>> |
| Split manifest SHA-256 | 2921efe8b43710e84d3b0924a378aa83b365a81955ac8a715208226bdb18cbd8 | <<HASH>> |
| Matrix `matrix.json` / `seeds.json` / `frozen_live_config.json` hashes unchanged | per `freeze_hashes.json` | <<PASS/FAIL>> |
| Test run exactly once | one `run_manifest.jsonl` generation, `logs/test_all.log` | <<RESULT>> |
| Crash log and retry ledger | `crash_ledger.jsonl`, `retry_ledger.jsonl`, `_crashed_first_attempt/` | <<n crashed / n retried / n still missing (counted as abstention)>> |
| Case counts | 270 per method; all 270 present | <<RESULT>> |
| Config logs append-only | `config_log.jsonl`, `baseline_config_log.jsonl`, `live/config_log.jsonl` (git history, no rewritten lines) | <<RESULT>> |
| `environment.json` | `artifacts/v4/environment.json` matches the host used for the test and live runs | <<RESULT>> |
| Host load during live matrix recorded | CIRCA test-tail overlap disclosed | <<RESULT>> |
| Tests pass | `pytest tests` in py311 venv (1109 at Phase 0, 1098 on V3 reproduction) | <<n passed / n failed>> |
| Report regenerated from artifacts | `python scripts/v4_report.py` exit 0; no hand-edited numbers | <<PASS/FAIL>> |
| OPEN_FLAWS.md updated with results | `docs/OPEN_FLAWS.md` | <<DONE>> |
| Credential rotated, `pw`/`vm.sh` removed | Final Gate | <<DONE>> |
| `sch_netem` module and testbed containers/networks cleaned per ledger | `ledger/started.txt` | <<DONE>> |
