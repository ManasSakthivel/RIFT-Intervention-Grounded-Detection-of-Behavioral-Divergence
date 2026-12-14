# RIFT v4: open flaws and limitations (DRAFT)

Status: DRAFT written while the confirmatory data (RE2 test, live matrix) were still being produced; no test or matrix result was read.
Each entry is a known fact from the repository docs, logs or run history. Numbers are the dev numbers recorded in `docs/PREREG_V4.md` section 9
unless stated. Update after the analysis; do not delete entries because a result looks good.

## A. Method and dev evidence
1. **V3 abstentions.** The frozen V3 pipeline (`v3-frozen`) abstains on a large share of cases (V3-OBS dev coverage 0.302, U = +0.043 [-0.110, 0.207]).
2. **v4 abstains on every Train Ticket case on dev** (85 of 255 dev cases; 0 answered in `artifacts/v4/dev/<frozen>/per_case`). The prior-registered H-A (coverage, accuracy over V3-OBS) would NOT have held on dev because v4 coverage (0.271) is below V3-OBS (0.302). Known risk, stated in the preregistration.
3. **B0-EARLIEST-TOPO beats v4 on top-1.** Dev AC@1 0.341 (answers every case, U = -0.976) vs v4 0.251 (abstention counted as a miss). Top-1 superiority is not a preregistered claim; v4 is only claimed useful under abstention utility at lambda = 2.
4. **The topology prior is external knowledge** (call graph taken from outside the telemetry) and was neutral on dev. It is not learned or discovered.
5. **Adapter aggregates columns to per-service series** (`<service>_<metric>`, prefix before the last underscore, `src/rift/external/rcaeval_adapter.py`). The prefilter therefore operates on services, not on the 23-238 raw RCAEval columns. Statements about "scale" refer to services after aggregation. `SubgraphTooLargeError` counts (H-A iii) are reported from the test records.
6. **Search-effort asymmetry.** v4 was tuned over about 46+ dev/calib configurations (the append-only `artifacts/v4/config_log.jsonl` holds more rows, 109 config records at the time of drafting, including ablation variants); each baseline had at most 10 (BARO 5, MicroRCA 5, E-Diagnosis 6 distinct, RCD 1, CIRCA 1; `baseline_config_log.jsonl` has more rows than distinct configs, reconcile before quoting). Best-of-grid on dev is optimistic for v4; baselines are if anything under-tuned.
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
25. **Host load overlap**: the confirmatory live matrix was launched 2026-12-14T04:25:23-08:00 concurrently with the CIRCA test-tail job (load below 0.75 per core, recorded). Timing-sensitive live measurements may be affected.
26. **Side effect on the host**: the kernel module `sch_netem` was loaded on the VM by the testbed (not unloaded; not present before). Pre-existing podman resources untouched (`ledger/before.txt`).
27. **Single VM** (Fyre VM only): one host, one kernel, one container runtime (Podman); no multi-host, no service mesh, single testbed application (Online Boutique) for live faults.
28. Live faults are injected faults (tc netem, CPU, memory ...) on one application; the memory fault severity was retuned (0.85x too harsh, 0.92 used) on pilot data before freezing.

## E. Process
29. **Credential exposure**: the VM password appeared once in an agent transcript. It must be rotated; `/private/tmp/claude-501/{pw,vm.sh}` removed at the final gate. No credential is stored in the repo.
30. The RE2 test was a one-shot run launched 2026-12-13T21:17:23-08:00 (`logs/test_all.log`); crashes are retried only through `--retry-crashed` and reported.
31. `scripts/v4_report.py` and these two docs were written after the preregistration tag and are not in `freeze_hashes.json`; they only read artifacts and call frozen analysis code.
