# RIFT v4: open flaws and limitations

Status: updated 2026-12-14 after the RE2 test and the (truncated) live matrix; results in `docs/PAPER_READINESS.md`. Items 1-31 were written before results and are kept except where marked UPDATE; 32-39 are added.
Each entry is a known fact from the repository docs, logs or run history. Numbers are the dev numbers recorded in `docs/PREREG_V4.md` section 9
unless stated. Update after the analysis; do not delete entries because a result looks good.

## A. Method and dev evidence
1. **V3 abstentions.** The frozen V3 pipeline (`v3-frozen`) abstains on a large share of cases (V3-OBS dev coverage 0.302, U = +0.043 [-0.110, 0.207]).
2. **v4 abstains on every Train Ticket case on dev** (85 of 255 dev cases; 0 answered in `artifacts/v4/dev/<frozen>/per_case`). The prior-registered H-A (coverage, accuracy over V3-OBS) would NOT have held on dev because v4 coverage (0.271) is below V3-OBS (0.302). Known risk, stated in the preregistration. UPDATE: confirmed on test (item 35).
3. **B0-EARLIEST-TOPO beats v4 on top-1.** Dev AC@1 0.341 (answers every case, U = -0.976) vs v4 0.251 (abstention counted as a miss). Top-1 superiority is not a preregistered claim; v4 is only claimed useful under abstention utility at lambda = 2.
4. **The topology prior is external knowledge** (call graph taken from outside the telemetry) and was neutral on dev. It is not learned or discovered.
5. **Adapter aggregates columns to per-service series** (`<service>_<metric>`, prefix before the last underscore, `src/rift/external/rcaeval_adapter.py`). The prefilter therefore operates on services, not on the 23-238 raw RCAEval columns. Statements about "scale" refer to services after aggregation. `SubgraphTooLargeError` counts (H-A iii) are reported from the test records.
6. **Search-effort asymmetry.** v4 was tuned over about 46+ dev/calib configurations (the append-only `artifacts/v4/config_log.jsonl` holds more rows, 109 config records at the time of drafting, including ablation variants); each baseline had at most 10 (BARO 5, MicroRCA 5, E-Diagnosis 6 distinct, RCD 1, CIRCA 1; `baseline_config_log.jsonl` has more rows than distinct configs, reconciled in item 36). Best-of-grid on dev is optimistic for v4; baselines are if anything under-tuned.
7. **Drift correction hurt on dev** and is off in the frozen config (`wd = 0`).
8. **No oracle graph.** There is no ground-truth causal graph for RCAEval or the live testbed; graph quality is only judged through root-cause ranking. ORACLE-ROOT is an upper-bound reference only.
9. **Only 18 clusters** (system x fault type) in the test analysis (15 on dev): cluster-bootstrap CIs are wide by design.

## B. Baselines
10. **RCD and CIRCA ran partial grids** (1 config each, default; compute limit). CIRCA-pruned variants were not run.
11. **E-Diagnosis, CIRCA (and almost MicroRCA, RCD) calibrated `_cal` variants are degenerate** on dev (always or almost always abstain). Reported, not repaired.
12. **MicroRCA is a re-implementation** (`scripts/v4_baseline_run.py`), not the authors code. RCD/CIRCA/E-Diagnosis/BARO come from RCAEval 1.12.3 at 3c3e25f.
13. **Sieve was not obtainable** (`docs/V4_SIEVE.md`); no method carries its name.
14. Baseline raw variants answer every ranked case, so their U is strongly negative by construction at lambda = 2 (all raw baselines have negative U on dev).

## C. Data
15. **RE2 is not independent in systems from RE1**: the same three testbeds and root-cause services; it is fresh in runs, not in systems. It does add the `socket` fault, unseen in dev (flows through as an ordinary case; one fault type only, so little power for conclusions about unseen faults).
16. **Case-id collisions** between RE1 and RE2 (195 identical ids): all test code reads the RE2 view and uses a separate cache; any ad hoc script mixing them by case id is wrong.
17. **RE3, PetShop, Nezha not used as tests.** RE3 (90 cases, code-level faults, directory quirk `ts-route-service_f3_1`, non-service-level fault taxonomy) was designated optional/secondary and excluded (`docs/V4_SPLIT.md`, PREREG section 10). Nezha is a large download (about 2.8 GB) and was not fetched. PetShop was not used; state availability and reason once confirmed (not verified for this draft). Generalisation beyond three RCAEval testbeds is therefore untested.
18. **Spent data**: 108-scenario synthetic held-out, legacy n = 15 held-out and RCAEval RE1 are spent and used for design/calibration only.
19. **Unsafe rate is only measurable live.** The offline analysis reports `wrong` (answered and wrong) and prints the unsafe rate as n/a.
20. **causal-learn pinned** to 0.1.4.8 (`requirements.txt`): the previously pinned 0.1.3.8 gives a different FCI PAG on 2 of 252 dev/val scenarios. Results depend on the pin.

## D. Live testbed (H-C)
21. **Pilot and smoke data predate the egress priomap fix** and are not evidence (`artifacts/v4/live/{pilot,smoke*}`; smoke runs are refused in confirmatory mode).
22. **Live-dev is only 20 runs** (16 treated, 4 null; seed 2004). The interventional arm showed NO gain over observational (0 discordant pairs; 2/16 correct for both; about 2.65 probes per run). H-C was expected to fail and is tested anyway.
23. **The live abstainer was fitted in-sample** on those 20 live-dev runs (`artifacts/v4/live/live_abstainer.json`); in-sample live-dev numbers are optimistic.
24. **Power**: 128 treated pairs; power 0.87 at delta 0.20, 0.61 at delta 0.15 (`artifacts/v4/live/power.json`). A true 15-point effect is likely missed; a null H-C is not evidence of no effect.
25. **Host load overlap** (UPDATE: item 34): the confirmatory live matrix was launched 2026-12-14T04:25:23-08:00 concurrently with the CIRCA test-tail job (load below 0.75 per core, recorded). Timing-sensitive live measurements may be affected.
26. **Side effect on the host**: the kernel module `sch_netem` was loaded on the VM by the testbed (not unloaded; not present before). Pre-existing podman resources untouched (`ledger/before.txt`).
27. **Single VM** (Fyre VM only): one host, one kernel, one container runtime (Podman); no multi-host, no service mesh, single testbed application (Online Boutique) for live faults.
28. Live faults are injected faults (tc netem, CPU, memory ...) on one application; the memory fault severity was retuned (0.85x too harsh, 0.92 used) on pilot data before freezing.

## E. Process
29. **Credential exposure**: the VM password appeared once in an agent transcript. It must be rotated; `/private/tmp/claude-501/{pw,vm.sh}` removed at the final gate. No credential is stored in the repo.
30. The RE2 test was a one-shot run launched 2026-12-13T21:17:23-08:00 (`logs/test_all.log`); crashes are retried only through `--retry-crashed` and reported.
31. `scripts/v4_report.py` and these two docs were written after the preregistration tag and are not in `freeze_hashes.json`; they only read artifacts and call frozen analysis code.

## F. Results-time deviations and findings (added after analysis)
32. **Live matrix stopped at 30 of 144 planned runs** (27 treated, 3 null; `live/analysis/confirmatory/summary.json`: n_runs 30, 114 excluded as `pending`). Stopped by user decision under time pressure; the stopping rule was fixed before viewing any outcomes, and the watcher stopped it between runs (no run cut mid-way). Run order is seeded-random (seed 4), so the 30 are a random subset, not a cherry-pick, but the power in item 24 no longer applies: with 27 treated pairs and 0 discordant pairs, H-C is inconclusive. Both arms' accuracy is 0.000 (interventional = observational), coverage 0.037; only 3 null windows (false-action 0 of 3, uninformative).
33. **CIRCA scored on 222 of 270 cases** (48 missing; `main_table.csv` `missing_vs_v4` = 48). The job was killed for time; which cases were reached follows the run order, not outcomes. Other methods were scored on all 270. CIRCA comparisons use the 222-case subset; mean CIRCA runtime 281 s per case. CIRCA_cal is degenerate (always abstains).
34. **Live matrix overlapped the CIRCA test tail.** The matrix (launched 2026-12-14T04:25:23-08:00) ran concurrently with the CIRCA job. Host load is in `live/matrix/manifest.json`: load1 2.27 at start, 2.28 at end on 16 CPUs (cpu_busy 0.131), `load_high` false. Impact on timing-sensitive live measurements is assumed small, not shown.
35. **H-A fails; the negative result is the main outcome.** v4 coverage 0.267 vs V3-OBS 0.589 (diff -0.322, CI [-0.459,-0.185]); AC@1 0.259 vs 0.422 (diff -0.163, CI [-0.237,-0.081]). v4 removes `SubgraphTooLargeError` (0 vs 90 V3 cases) but abstains on 198 of 270. H-B holds (U diff vs ALWAYS-ABSTAIN +0.244, CI [0.133,0.352], Holm p 0.0003) but the benefit comes from abstention, not better ranking. BARO answers all 270 with AC@1 0.704 [0.619,0.785] vs v4 0.259; U 0.111 vs 0.244 at lambda = 2 (v4 minus BARO +0.133, CI [-0.119,0.374], not significant). Train Ticket: 5 of 90 answered.
36. **Config-count reconciliation.** `config_log.jsonl`: 110 lines = 1 `gate_definition` + 109 config records (no duplicate rows), covering grid, calibration and ablation variants. `baseline_config_log.jsonl`: 31 lines = 30 config rows + 1 note; E-Diagnosis rows appear 3x (13:34:09, 13:34:10, 13:34:27: duplicate watcher jobs triggered `--finalize`, identical content), so 18 E-Diagnosis rows = 6 distinct configs; distinct baseline configs total 18 (BARO 5, MicroRCA 5, E-Diagnosis 6, RCD 1, CIRCA 1). `live/config_log.jsonl`: 10 lines. The "about 46+" in item 6 is the headline grid; ablation rows come on top, so v4 had far more tuning than any single baseline.
37. **H-C p passed to Holm via `--hc-p`; now scripted.** The one-sided exact McNemar p (int>obs) is computed by `scripts/v4_hc_mcnemar.py` -> `artifacts/v4/live/analysis/confirmatory/hc_mcnemar.json`: b=0, c=0, n=27 treated pairs, one-sided p = 1.0, two-sided p = 1.0 (p=1 by convention with no discordant pairs). It was passed as `--hc-p 1.0` to `scripts/v4_analyze.py --split test`; regenerated test outputs were byte-identical (H-A, H-B unchanged; H-B Holm p 0.0003). Verdict for H-C: inconclusive (see `artifacts/v4/live/arm_breakdown.md`).
38. **VM password transcript exposure.** The VM password appeared in an agent transcript (see item 29). Rotate it and remove `pw`/`vm.sh` at the Final Gate (pending at this commit). No credential is in the repo or these docs.
39. **No crash/retry ledger in the test artifacts.** `artifacts/v4/test` has no `crash_ledger.jsonl`/`retry_ledger.jsonl`. v4 recorded 8 `FCI ValueError` cases as method errors (abstention, `n_error` 0). The pytest result (1164 passed) predates the test and was not re-run.

## v4.1 proposals (not tested; need new preregistration and fresh data)

Derived from `artifacts/v4/analysis/test_extra/abstention_breakdown.md` (descriptive, RE2 test). None is a claim of improvement; RE2 is spent for tuning and every item needs a new preregistration and fresh data.

- **Single effective gate.** All 198 abstentions are score < threshold (0.595); 8 of them also had an FCI ValueError. No case had an empty candidate set. Identifiability and corroboration are not gates in the v4 code, so any v4.1 gate of that kind would be new and unvalidated.
- **Train Ticket.** 85 of 90 abstained (5 answered, all correct); would-be top-1 accuracy among the abstained is 0.47 vs 0.54 (ob) and 0.56 (ss). Candidate: system-specific or larger prefilter k / confidence features for the larger graph, calibrated with TT calibration cases.
- **Single global threshold.** The threshold was fitted on a calibration mix; per-system coverage is 0.32 (ob), 0.42 (ss), 0.06 (tt). Candidate: per-system or conformal threshold, with a preregistered coverage floor.
- **Delay faults.** 3 of 45 answered; 7 of the 8 FCI errors are delay cases; would-be top-1 accuracy 0.26. Candidate: FCI robustness for delay (e.g. fci_robust by default) and a delay-aware feature set.
- **Loss faults.** 6 of 45 answered, 4 correct (the only fault type with answered errors); would-be top-1 0.28. Candidate: loss-specific divergence evidence.
- **Socket fault.** 15 of 45 answered, all correct; would-be top-1 among the 30 abstained 0.70 (TT 2 of 15 answered). Candidate: check whether the confidence features under-score socket cases, on fresh data.
- **Over-abstention on cpu/disk/mem.** Abstained would-be top-1 accuracy is 0.79 / 0.64 / 0.61, against a lambda = 2 cost model that needs precision above 2/3. Candidate: a threshold with a different lambda or a risk-controlled selective rule, tested only as a new preregistered arm.
- **Record the gate.** Future per-case records should store which gate fired, the pre-threshold score, and candidate count, so this breakdown does not depend on inference.
