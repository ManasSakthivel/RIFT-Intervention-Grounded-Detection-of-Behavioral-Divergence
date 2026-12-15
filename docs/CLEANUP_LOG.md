# Repository cleanup log (v4 close-out)

Scope: documentation and hygiene only. No source, test, config, preregistration, per-case result or hash-protected file was modified (verified with `scripts/v4_freeze.py --verify` and the hash manifests). History was not rewritten and no tag was moved.

## Summary

| Action | Count |
|---|---|
| Documents moved with `git mv` into `docs/archive/` | 143 |
| Tracked files deleted | 0 |
| Empty untracked directory removed (`wt/`) | 1 |
| Non-moved files edited (identifier scrub, banners, README, CITATION) | 17 |
| Archived files whose content also changed (links, scrub) | about 96 |

## Deleted files

None tracked. The scan classed 5 files as DEAD (`docs/templates_sprint430/*.md.tpl`, `docs/recovery/sprint7_probes/v3_vs_all_baselines.out.txt`), but the templates are read by `scripts/sprint430_build_docs.py` and the `.out.txt` is linked from two kept docs, so they were left in place. Ignored build output (`__pycache__`, `.pytest_cache`, `artifacts/v4/reproduced/`) is untracked and was not touched. The only removal was the empty, untracked directory `wt/`.

## Moved to docs/archive/ (143 files)

Criteria: classed ARCHIVE by the scan; not hash-protected; not in the reproduce-v4 dependency list; not referenced by path or file name from `tests/`, `scripts/`, `src/`, `Makefile`, `configs/`, `deploy/`, `docker/` or `.github/`. The `docs/D7_*` files were left because `docs/D7_REVIEW_SHA256SUMS.txt` pins them; `docs/recovery/REPRODUCIBILITY_REPORT.md` was left because `scripts/sprint451_doc_consistency_check.py` names it; `docs/telemetry/LIVE_DATA_PATH.md` is referenced by `docker/otel-collector-config.yaml`; `docs/figures/*.svg`, probe `.py` files and `REPORT_LOCAL.md` were left in place. The directory structure under `docs/` is mirrored under `docs/archive/`.

* `docs/BENCHMARK_STRESS_TEST_PLAN.md`
* `docs/EXPERIMENTAL_PROTOCOL_AUDIT.md`
* `docs/EXPLORATORY_COMPARISONS_REGISTRY.md`
* `docs/EXTERNAL_EVAL_VERIFIER_REPORT.md`
* `docs/FINAL_APPROVAL_MATRIX.md`
* `docs/FINAL_BASELINE_INTEGRITY_AUDIT.md`
* `docs/FINAL_EVALUATION_REPORT.md`
* `docs/FINAL_EXECUTION_LEDGER.md`
* `docs/FINAL_GATE_INITIAL_STATE.md`
* `docs/FINAL_GATE_WORK_LEDGER.md`
* `docs/FINAL_HELD_OUT_EVALUATION.md`
* `docs/FINAL_IEEE_SUBMISSION_READINESS.md`
* `docs/FINAL_INDEPENDENT_RED_TEAM_REPORT.md`
* `docs/FINAL_INDEPENDENT_REVIEW_PACKAGE.md`
* `docs/FINAL_INTERVENTION_AUDIT.md`
* `docs/FINAL_PAPER_READINESS_AUDIT.md`
* `docs/FINAL_PREPUBLICATION_STATUS.md`
* `docs/FINAL_PRE_LINUX_COMPLETION_REPORT.md`
* `docs/FINAL_RESEARCH_DECISION.md`
* `docs/FINAL_SAFETY_AND_CODE_QUALITY_REPORT.md`
* `docs/FINAL_SCIENTIFIC_RED_TEAM_REVIEW.md`
* `docs/FINAL_STATISTICAL_AUDIT.md`
* `docs/IEEE_ACCESS_MANUSCRIPT_BLUEPRINT.md`
* `docs/PAPER_SUBMISSION_CHECKLIST.md`
* `docs/PHASE_3_5_FINAL_REPORT.md`
* `docs/PHASE_3_6_PRE_LINUX_READINESS_REPORT.md`
* `docs/PHASE_3_CLAIM_AUDIT.md`
* `docs/PHASE_3_IMPLEMENTATION_REPORT.md`
* `docs/PHASE_3_VALIDATION_REPORT.md`
* `docs/PHASE_4_5_MAC_READINESS_REPORT.md`
* `docs/PHASE_4_LINUX_EXECUTION_REPORT.md`
* `docs/PRE_LINUX_PARALLEL_COMPLETION_REPORT.md`
* `docs/PUBLIC_REPOSITORY_RELEASE.md`
* `docs/RELATED_WORK.md`
* `docs/REMAINING_LIMITATIONS.md`
* `docs/REPRODUCE.md`
* `docs/RIFT_MULTI_SPRINT_PLAN.md`
* `docs/SCIENTIFIC_RED_TEAM_REVIEW.md`
* `docs/SPRINT1_CLAIM_EVIDENCE_MATRIX.md`
* `docs/SPRINT1_FINAL_HANDOFF.md`
* `docs/SPRINT1_REPOSITORY_AUDIT.md`
* `docs/SPRINT1_SCIENTIFIC_GAP_REGISTER.md`
* `docs/SPRINT2_ABLATION_REPORT.md`
* `docs/SPRINT2_EXPERIMENTAL_RESULTS.md`
* `docs/SPRINT2_FINAL_HANDOFF.md`
* `docs/SPRINT2_GRAPH_SEMANTICS.md`
* `docs/SPRINT2_IDENTIFIABILITY_THEORY.md`
* `docs/SPRINT2_IMPLEMENTATION_REPORT.md`
* `docs/SPRINT2_STRUCTURAL_PRIOR_DESIGN.md`
* `docs/SPRINT3_1_BASELINE_INDEPENDENCE_AUDIT.md`
* `docs/SPRINT3_1_CAUSAL_CLAIMS_AUDIT.md`
* `docs/SPRINT3_1_DEPLOYMENT_READINESS.md`
* `docs/SPRINT3_1_FINAL_HANDOFF.md`
* `docs/SPRINT3_1_GENERATOR_VALIDATION.md`
* `docs/SPRINT3_1_METRIC_RECONCILIATION.md`
* `docs/SPRINT3_1_ORACLE_VALIDITY_AUDIT.md`
* `docs/SPRINT3_1_SCENARIO_LEVEL_RECONSTRUCTION.md`
* `docs/SPRINT3_1_STATISTICAL_REVIEW.md`
* `docs/SPRINT3_ABLATION_RESULTS.md`
* `docs/SPRINT3_BASELINE_AUDIT.md`
* `docs/SPRINT3_COVERAGE_RISK_ANALYSIS.md`
* `docs/SPRINT3_FINAL_HANDOFF.md`
* `docs/SPRINT3_SCENARIO_GENERATORS.md`
* `docs/SPRINT3_SPRINT2_RESULTS_AUDIT.md`
* `docs/SPRINT3_STATISTICAL_REPORT.md`
* `docs/SPRINT3_STRESS_TEST_RESULTS.md`
* `docs/SPRINT4_1_2_REMEDIATION_REPORT.md`
* `docs/SPRINT4_1_3_INDEPENDENT_CODE_SAFETY_AUDIT.md`
* `docs/SPRINT4_1_4_FINAL_SAFETY_GATE.md`
* `docs/SPRINT4_1_5_LIVE_VALIDATION_READINESS_RUNBOOK.md`
* `docs/SPRINT4_1_6_READ_ONLY_PREFLIGHT_REPORT.md`
* `docs/SPRINT4_1_7_1_TEARDOWN_AND_LAUNCH_CHECKLIST.md`
* `docs/SPRINT4_1_7_DEPLOYMENT_SAFETY_REVIEW.md`
* `docs/SPRINT4_1_8_STAGE2_DEPLOYMENT_REPORT.md`
* `docs/SPRINT4_1_9_1_TELEMETRY_REMEDIATION_REPORT.md`
* `docs/SPRINT4_1_ISOLATION_AND_DEPLOYMENT_PLAN.md`
* `docs/SPRINT4_2_0_1_FINAL_ROLLBACK_SAFETY_REPORT.md`
* `docs/SPRINT4_2_0_STAGE4_INTERVENTION_READINESS_REPORT.md`
* `docs/SPRINT4_2_1_STAGE4_INTERVENTION_EXECUTION_REPORT.md`
* `docs/SPRINT4_2_2_STAGE4_EVIDENCE_AUDIT.md`
* `docs/SPRINT4_2_3_SCIENTIFIC_REPAIR_REPORT.md`
* `docs/SPRINT4_3_0_DATASET_PROVENANCE_AUDIT.md`
* `docs/SPRINT4_4_0_CAUSAL_DIRECTIONALITY.md`
* `docs/SPRINT4_4_0_CID_EVIDENCE_ANALYSIS.md`
* `docs/SPRINT4_4_0_FCI_GRAPH_QUALITY.md`
* `docs/SPRINT4_4_0_FINAL_REPORT.md`
* `docs/SPRINT4_4_0_V3_DESIGN.md`
* `docs/SPRINT4_QA_PREFLIGHT_REPORT.md`
* `docs/SPRINT_INITIAL_STATE.md`
* `docs/SPRINT_WORK_LEDGER.md`
* `docs/STATISTICAL_VALIDATION_REPORT.md`
* `docs/VM_REQUIREMENTS_AND_EXECUTION.md`
* `docs/analysis/FIGURE_TABLE_PIPELINE.md`
* `docs/analysis/STATISTICAL_AUDIT.md`
* `docs/baselines/BASELINE_FAIRNESS_AUDIT.md`
* `docs/behavioral_divergence.md`
* `docs/closed_loop_model.md`
* `docs/current_capabilities.md`
* `docs/ebd_definition.md`
* `docs/experiments/ABLATION_AUDIT.md`
* `docs/experiments/ABLATION_PLAN.md`
* `docs/experiments/RIFT_ONE_SHOT.md`
* `docs/experiments/ROBUSTNESS_AUDIT.md`
* `docs/experiments/ROBUSTNESS_PLAN.md`
* `docs/external_rcaeval_baselines_env.md`
* `docs/formal_review.md`
* `docs/intervention_cost_model.md`
* `docs/intervention_semantics.md`
* `docs/missing_capabilities.md`
* `docs/novelty_claims.md`
* `docs/novelty_positioning.md`
* `docs/phase3_5/supplementary_gates_status.md`
* `docs/phase4/PHASE4_EVIDENCE_RECONCILIATION.md`
* `docs/prior_art_threats.md`
* `docs/recovery/ALGORITHM_AUDIT.md`
* `docs/recovery/BASELINE.md`
* `docs/recovery/BASELINE_AUDIT.md`
* `docs/recovery/CAUSAL_VALIDITY_AUDIT.md`
* `docs/recovery/DATASET_AUDIT.md`
* `docs/recovery/EXTERNAL_VALIDATION_PLAN.md`
* `docs/recovery/PERFORMANCE_REPORT.md`
* `docs/recovery/PROGRESS.md`
* `docs/recovery/RECOVERY_DASHBOARD.md`
* `docs/recovery/SPRINT7_ENGINEERING_GATE.md`
* `docs/recovery/SPRINT7_FINAL_CLAIMS_LEDGER.md`
* `docs/recovery/SPRINT7_FINAL_DASHBOARD.md`
* `docs/recovery/SPRINT7_FINAL_RESEARCH_REPORT.md`
* `docs/recovery/SPRINT7_LIVE_VALIDATION.md`
* `docs/recovery/SPRINT7_NON_ORACLE_EVALUATION.md`
* `docs/recovery/SPRINT7_RESULTS_REPRODUCTION.md`
* `docs/recovery/TESTING_REPORT.md`
* `docs/related_work_matrix.md`
* `docs/reproduction/REPRODUCIBILITY_AUDIT.md`
* `docs/research/CLAIM_AUDIT.md`
* `docs/research/EXPERIMENT_COMPLETENESS_AUDIT.md`
* `docs/research/RQ_EXPERIMENT_MAP.md`
* `docs/research_alignment.md`
* `docs/research_charter.md`
* `docs/research_gap.md`
* `docs/review/PRE_LINUX_HOSTILE_REVIEW.md`
* `docs/reviewer_risks.md`
* `docs/risk_closure/baseline_fairness.md`
* `docs/safety_model.md`

Relative links inside moved files, and in editable (non-protected) docs that point to moved files, were rewritten. Links in protected docs cannot be rewritten and may now be broken (see below).

## Identifier scrub (hostnames, IP addresses, internal domains)

Replaced with neutral wording (`the experiment machine`, `<ip omitted>`, `<user>`, `internal cloud`) in non-protected files. Organisation names were deliberately not changed (only hostnames and domains). Files edited (not renames) in this close-out:

* `CITATION.cff`
* `README.md`
* `REPORT_LOCAL.md`
* `artifacts/final_closure/FINAL_CONFIRMATORY_INFRASTRUCTURE_PLAN.parallel_draft.md`
* `docs/EXTERNAL_EVAL_RESULTS.md`
* `docs/IEEE_PAPER_DRAFT.md`
* `docs/LIVE_TESTBED_PROBE.md`
* `docs/REMEDIATION_STATUS.md`
* `docs/SECURITY_AUDIT.md`
* `docs/SPRINT4_1_1_INDEPENDENT_PLAN_AUDIT.md`
* `docs/SPRINT4_1_9_TELEMETRY_AND_BASELINE_VALIDATION_REPORT.md`
* `docs/STATUS.md`
* `docs/recovery/CLAIMS_EVIDENCE_LEDGER.md`
* `docs/recovery/algorithm_audit_probes/probe.py`
* `docs/recovery/algorithm_audit_probes/probe10.py`
* `scripts/stage4_intervention_analysis.py`
* `docs/archive/README.md`

Content was also changed inside about 96 of the moved documents.

## Credential in docs/VM_REQUIREMENTS_AND_EXECUTION.md

`docs/VM_REQUIREMENTS_AND_EXECUTION.md` (now `docs/archive/VM_REQUIREMENTS_AND_EXECUTION.md`) and `docs/SPRINT3_FINAL_HANDOFF.md` contained a plaintext VM password in `sshpass` examples and a host address. Both were replaced by `<password omitted>` and `the experiment machine` / `<user>`. **The credential still exists in older git history (including `main`) and must be rotated; removing it from the working tree does not remove it from history, and history was not rewritten.**

## Identifiers in protected files (not edited; path, type and count only)

Hash-protected files, tests, reproduce-v4 dependencies and config/source files were not modified. Matches there (fresh scan of the current tree):

| Path | Type | Count |
|---|---|---|
| `artifacts/phase3_5/network/intervention_test_results.json` | ip | 2 |
| `artifacts/phase3_5/testbed_health/testbed_config.json` | ip | 1 |
| `artifacts/phase4/PHASE_4_MANIFEST.json` | domain | 3 |
| `artifacts/phase4/PHASE_4_MANIFEST.json` | org | 1 |
| `artifacts/phase4/environment/linux_environment.json` | domain | 6 |
| `artifacts/phase4/environment/linux_environment.json` | org | 2 |
| `artifacts/phase4/intervention/net4_wrong_target.json` | ip | 3 |
| `artifacts/phase4/intervention/net5_destination_isolation.json` | ip | 4 |
| `artifacts/phase4/linux_execution_plan.json` | domain | 3 |
| `artifacts/phase4/linux_execution_plan.json` | org | 1 |
| `artifacts/stage4_intervention_results.json` | ip | 1 |
| `artifacts/stage4_intervention_results.json` | domain | 3 |
| `artifacts/stage4_intervention_results.json` | org | 1 |
| `artifacts/v4/live/live_dev/manifest.json` | path | 1 |
| `artifacts/v4/live/matrix/manifest.json` | path | 1 |
| `artifacts/v4/live/smoke/manifest.json` | path | 1 |
| `artifacts/v4/live/smoke_v0_prepool/manifest.json` | path | 1 |
| `artifacts/v4/live/smoke_v1_killed_seed/manifest.json` | path | 1 |
| `docs/OPEN_FLAWS.md` | org | 1 |
| `docs/phase3_5/testbed_validation.md` | ip | 2 |
| `scripts/reproduce_v4.sh` | path | 4 |
| `scripts/v4_baseline_run.py` | path | 7 |
| `scripts/v4_baseline_run_b.py` | path | 2 |
| `scripts/v4_common.py` | path | 2 |
| `scripts/v4_live_stack.py` | path | 3 |
| `scripts/v4_make_results_md.py` | path | 1 |
| `scripts/v4_run_split.py` | path | 1 |
| `scripts/v4_test_all.py` | path | 6 |
| `src/rift/attribution_v4/live_arms.py` | path | 1 |
| `src/rift/external/rcaeval_baselines.py` | path | 1 |
| `src/rift/pipeline/e2e_runner.py` | ip | 1 |
| `tests/integration/fault_injection/__init__.py` | ip | 1 |
| `tests/unit/test_network_intervention.py` | ip | 5 |
| `tests/unit/test_phase36_new_modules.py` | ip | 1 |
| `tests/unit/test_tc_safety_phase0.py` | ip | 3 |
| `tests/unit/test_v4_live.py` | ip | 3 |
| `tests/unit/test_v4_live_arms.py` | ip | 1 |
| `deploy/podman-compose.yaml` | ip | 2 |
| `docker/docker-compose.yml` | ip | 1 |
| `docker/docker-compose.yml` | org | 1 |

Types: `ip` = IP-like numbers (mostly private or sandbox addresses in tests and fixtures), `domain` = internal domain suffixes, `org` = organisation or platform wording, `path` = absolute home or root paths. Totals: hash-protected/tests/reproduce files ip 28, domain 15, org 6, path 33; config/source ip 3, org 1. About 41 remaining unprotected `path` matches (generic `/root/`, `/home/` style) were left.

`docs/OPEN_FLAWS.md` (a reproduce-v4 dependency read by `scripts/v4_make_results_md.py`) contains one organisation/platform name and was not edited.

## Claims-policy conflicts

Non-archived, non-protected docs were searched for `outperforms`, `state-of-the-art`, `beats`, `better than`, `superior`. Fixed: `README.md` (rewritten), `docs/IEEE_PAPER_DRAFT.md` (HISTORICAL banner; withdrawn MSIS claim marked withdrawn), `docs/recovery/CLAIMS_EVIDENCE_LEDGER.md` (HISTORICAL banner: C7/C8 are scoped to V3 synthetic data), `docs/STATUS.md` (v4 close-out note pointing to `docs/CLAIMS.md`). Other hits are negations or qualified statements (for example "does not beat always-abstain") and were left.

Protected files containing such phrases (not edited; 13 files, historical or negated statements, to be read together with `docs/CLAIMS.md`):

* `docs/EVALUATION_PROTOCOL_V2.md` (3)
* `docs/FINAL_CONFIRMATORY_STATISTICAL_PLAN.md` (1)
* `docs/FINAL_GROUND_TRUTH_INDEPENDENCE_REPORT.md` (2)
* `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md` (1)
* `docs/FINAL_SCIENTIFIC_VALIDITY_CLOSURE.md` (2)
* `docs/IEEE_ACCESS_MANUSCRIPT_DRAFT.md` (5)
* `docs/OPEN_FLAWS.md` (1)
* `docs/PREREG_V4.md` (3)
* `docs/RESULTS_FOR_PAPER.md` (2)
* `docs/SPRINT4_5_0_CID_EXPERIMENT_DESIGN.md` (1)
* `docs/SPRINT4_5_0_EXECUTION_PLAN.md` (4)
* `docs/SPRINT4_5_0_FINAL_PREREGISTRATION_AUDIT.md` (3)
* `docs/SPRINT4_5_0_PREREGISTRATION.md` (6)

Protected docs may also contain links to documents that were moved to `docs/archive/`; those links could not be rewritten (about 47 broken links across protected markdown files, some already broken before the move, for example links with line-number suffixes).


## Second identifier pass

Scope: whole tree except `.git`. Identifier categories scanned: internal host names, machine-identifying internal IPs, names of other users or workloads on the shared experiment machine, other-tenant network names. Loopback, example ranges (10.0.0.x, 192.168.1.x) and container subnets (172.30.x, 10.89.x) were left alone. Placeholders used: `experiment-vm`, `internal-host`, `other-workload`, `another-user`.

* Files edited: 22 (3 metadata files under `artifacts/phase4/`, 18 docs, `scripts/stage4_intervention_analysis.py`). None is covered by a hash, freeze, manifest or ledger record (path, basename and sha256 were checked).
* Files skipped (hash or ledger protected), by path only. Identifier category: host name, other-workload and other-user names:
  * `artifacts/stage4_intervention_results.json`
* `docs/SPRINT4_2_4_CRITICAL_REPAIR_REPORT.md` is excluded by rule and was not edited.
* Secret scan (private key, password, token, api_key, AWS key patterns): no private keys, no AWS keys, no literal credentials in the tree. Remaining matches are scanner patterns (`.github/workflows/test.yml`, `Makefile`, `docs/SECURITY_AUDIT.md`, `src/rift/provenance/logger.py`) and four protocol-label strings in `scripts/`.

## Link fixes (second pass)

* Fixed: 7 links in `docs/SPRINT4_1_1_INDEPENDENT_PLAN_AUDIT.md` and `docs/SPRINT4_1_9_TELEMETRY_AND_BASELINE_VALIDATION_REPORT.md` (invalid `path:line` targets rewritten to `path#Lline`).
* Unfixable because the document is hash-protected (path:line only):
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:5`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:13`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:14`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:15`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:16`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:17`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:18`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:28`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:29`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:30`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:31`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:32`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:33`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:34`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:42`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:43`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:44`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:45`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:46`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:47`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:48`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:56`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:57`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:58`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:59`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:60`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:61`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:62`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:63`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:64`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:65`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:66`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:74`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:75`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:76`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:77`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:78`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:79`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:80`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:81`
  * `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md:82`
