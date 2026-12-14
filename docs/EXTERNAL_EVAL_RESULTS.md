# External Evaluation Results — frozen RIFT V3 on RCAEval RE1 (one-shot, evidence class E1)

**PRIMARY CRITERION: NOT MET (inconclusive).** The pre-registered criterion ([plan §7](EXTERNAL_EVAL_PLAN.md)) required the 95 % cluster-bootstrap CI of
ΔU = U(V3-OBS) − U(ALWAYS-ABSTAIN) at (λ = 2, κ = 0.05) to have a lower bound > 0. Observed: **ΔU = −0.046, 95 % CI [−0.242, +0.125]**
(N = 370 non-smoke cases, 15 clusters = system × fault_type, B = 4000, seed 7). The CI contains 0, so V3-OBS is neither shown to beat nor shown to lose
to abstaining at this operating point. V3 was not tuned after the freeze tag; this is reported as is. No post-hoc subset, metric or operating point is promoted to a headline.

Evidence class **E1** (one-shot, pre-specified, external). Scope: **RE1, all three systems** (Online Boutique 125, Sock Shop 123, Train Ticket 122 = 370 reportable cases;
the 5 smoke cases are excluded, R4). Every number below is produced by [`scripts/external_rcaeval_analyze.py`](../scripts/external_rcaeval_analyze.py)
from [`artifacts/external_rcaeval/per_case/`](../artifacts/external_rcaeval/per_case/) and is written to
[`summary.json`](../artifacts/external_rcaeval/summary.json), [`summary.md`](../artifacts/external_rcaeval/summary.md) and [`grid.json`](../artifacts/external_rcaeval/grid.json).

## 1. What was and was not measured (read before the table)

* **V3-OBS is a derived readout, not V3's published attribution.** Frozen V3 cannot emit an attribution when every intervention is refused
  (0/60 synthetic dev scenarios; [`scripts/external_v3_noint_probe.py`](../scripts/external_v3_noint_probe.py)). V3-OBS answers with V3's first intervention-request target
  (its earliest-divergent candidate) once the EBD, FCI, identifiability and corroboration gates pass (plan §2). **V3-OBS-STRICT** (answer only if V3 itself attributes with n_do = 0)
  abstained on all 370 cases, i.e. it is identical to ALWAYS-ABSTAIN here, as predicted.
* **V3's hard 15-variable FCI limit dominated the outcome.** `run_v3` calls `run_fci(max_variables=15)`; RE1 cases have 23–72 candidate "services" (every column prefix counts, plan §4).
  V3-OBS therefore **abstained on all 245 Sock Shop and Train Ticket cases** (`SubgraphTooLargeError`). Its non-zero coverage (0.311) comes entirely from the 115 answered Online Boutique cases.
  This is a property of frozen V3 on this data, not a bug in the adapter; it was not worked around in the primary arm.
* **No interventions** (n_do = 0 for every record), so κ has no effect on any row; the evaluation says nothing about V3's intervention-based path, which is its actual design.
* The 5 smoke cases were the only cases inspected before the run (R4); the run was executed once (R5; no re-runs were needed, see `run_log.md`).

## 2. Headline table (λ = 2, κ = 0.05; U = C − λ·S − κ·n_do; wrong answer = unsafe, abstention = benign miss)

| method | coverage | precision (answered) | AC@1 (all) | unsafe rate | errors | mean U [95 % CI] | AC@1 [95 % CI] |
|---|---|---|---|---|---|---|---|
| **V3-OBS (PRIMARY)** | 0.311 | 0.617 | 0.192 | 0.119 | 0 | −0.046 [−0.242, +0.125] | 0.192 [0.047, 0.352] |
| V3-OBS-STRICT (≡ ALWAYS-ABSTAIN) | 0.000 | n/a | 0.000 | 0.000 | 0 | 0.000 [0.000, 0.000] | 0.000 |
| V3-OBS-TOP15 (**SECONDARY / SENSITIVITY**) | 0.797 | 0.414 | 0.330 | 0.468 | 0 | −0.605 [−0.910, −0.280] | 0.330 [0.209, 0.460] |
| ALWAYS-ABSTAIN | 0.000 | n/a | 0.000 | 0.000 | 0 | 0.000 [0.000, 0.000] | 0.000 |
| B0-EARLIEST | 1.000 | 0.257 | 0.257 | 0.743 | 0 | −1.230 [−1.568, −0.871] | 0.257 [0.144, 0.376] |
| BARO (RCAEval) | 1.000 | 0.351 | 0.351 | 0.649 | 0 | −0.946 [−1.379, −0.432] | 0.351 [0.207, 0.523] |
| CIRCA (RCAEval) | 0.338 | 0.680 | 0.230 | 0.108 | 245 | +0.014 [−0.189, +0.177] | 0.230 [0.070, 0.416] |
| E-DIAGNOSIS (RCAEval) | 1.000 | 0.011 | 0.011 | 0.989 | 0 | −1.968 [−2.000, −1.912] | 0.011 [0.000, 0.029] |

Break-even precision at λ = 2 is 0.667: an answering method has positive utility only if its precision on answered cases exceeds that (V3-OBS: 0.617).

### Paired ΔU = U(V3-OBS) − U(comparator), (λ = 2, κ = 0.05), 95 % CI

| comparator | ΔU [95 % CI] | CI excludes 0? |
|---|---|---|
| ALWAYS-ABSTAIN (**primary**) | −0.046 [−0.242, +0.125] | no |
| B0-EARLIEST | +1.184 [+0.794, +1.546] | yes (V3-OBS better) |
| BARO | +0.900 [+0.405, +1.334] | yes (V3-OBS better) |
| CIRCA | −0.059 [−0.247, +0.082] | no |
| E-DIAGNOSIS | +1.922 [+1.717, +2.105] | yes (V3-OBS better) |
| V3-OBS-STRICT | −0.046 [−0.242, +0.125] | no |
| V3-OBS-TOP15 (secondary) | +0.559 [+0.295, +0.838] | yes (V3-OBS better) |

V3-OBS beats the always-answering baselines only because it abstains on 69 % of cases; it does **not** beat abstaining. These secondary contrasts are descriptive (no multiplicity correction).

### Sensitivity of the primary contrast to λ (κ = 0.05; from `grid.json`)

| λ | 0.25 | 0.5 | 1 | 1.5 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|---|---|
| ΔU vs ALWAYS-ABSTAIN | +0.162 | +0.132 | +0.073 | +0.014 | −0.046 | −0.165 | −0.284 | −0.403 |
| 95 % CI lower bound | +0.038 | +0.008 | −0.041 | −0.137 | −0.242 | −0.474 | −0.696 | −0.922 |

The CI excludes 0 (positive) only for λ ≤ 0.5. This is descriptive and **not** the pre-registered operating point; it is not a headline.

## 3. Per-system point estimates (U at λ = 2, κ = 0.05)

| system | V3-OBS cov / prec / U | V3-OBS-TOP15 cov / prec / U | B0-EARLIEST U | BARO U | CIRCA cov / U |
|---|---|---|---|---|---|
| Online Boutique (125) | 0.920 / 0.617 / −0.136 | 0.920 / 0.617 / −0.136 | −0.440 | **+0.208** | 1.000 / +0.040 |
| Sock Shop (123) | 0.000 / n/a / 0.000 | 0.919 / 0.354 / −0.862 | −1.341 | −1.415 | 0.000 / 0.000 |
| Train Ticket (122) | 0.000 / n/a / 0.000 | 0.549 / 0.164 / −0.828 | −1.926 | −1.656 | 0.000 / 0.000 |

Per-fault-type tables are in [`summary.md`](../artifacts/external_rcaeval/summary.md). Only 15 clusters exist, so the cluster-bootstrap CIs are wide and approximate.

## 4. Abstention counts by reason (both V3 arms)

| arm | answered | abstained | reasons |
|---|---|---|---|
| V3-OBS (primary) | 115 | 255 | `SubgraphTooLargeError` 245 (SS 123, TT 122); `GRAPH_DISCOVERY_FAILURE:ValueError` 2; `NOT_IDENTIFIABLE` 8 (all OB) |
| V3-OBS-STRICT | 0 | 370 | `REACHED_INTERVENTION_REQUEST_REFUSED` 115; remaining reasons as above |
| V3-OBS-TOP15 (secondary) | 295 | 75 | `GRAPH_DISCOVERY_FAILURE:ValueError` 60 (TT 50, SS 8, OB 2); `NOT_IDENTIFIABLE` 15 |

**TOP15 — true root outside the 15 services passed to V3:** 11 of 370 cases (3.0 %); 11 of the 245 cases with > 15 services (4.5 %). All 11 are Train Ticket (11/122 = 9.0 %); 0 for Online Boutique (never > 15 services) and 0 for Sock Shop.
Hence the TOP15 service pre-selection rarely removes the true root; its much worse precision (0.414) is V3's own, not caused by the pre-selection.

## 5. Baseline errors

* **CIRCA** raised RCAEval's own `Data correlation matrix is singular. Cannot run fisherz test` on **all 245 Sock Shop and Train Ticket cases** (0 errors on Online Boutique). Per the plan, an error is scored as an abstention. CIRCA's coverage (0.338) is therefore Online Boutique only. This is a disclosed finding, not a bug fixed during the run (R5 allows fixes only for adapter/plumbing, and this originates in RCAEval's own code on the short, near-collinear RE1 windows).
* BARO and E-Diagnosis produced 0 errors. E-Diagnosis returns ≤ 3 indicators and is almost never right on this data (AC@1 = 0.011).
* B0-EARLIEST and the three RCAEval baselines are not tuned; they ran at RCAEval defaults (Amendment 1.4).

## 6. Caveats

1. **V3's 15-variable limit** means the primary arm effectively evaluates Online Boutique only; "RE1 (all three systems)" refers to the case set, not to V3 coverage.
2. **V3-OBS is a derived readout**; the result does not evaluate V3's intervention-based attribution (n_do = 0 by design here).
3. **15 clusters** (system × fault_type); CIs are approximate.
4. **Data shorter than ±600 s** (±360–480 s at 1 Hz, 36–48 pre and 36–48 post 10 s bins); all available data were used (Amendment 1.4).
5. Candidate "services" include non-service column prefixes (node-exporter hosts, truncated prefixes) under the plan's label-free rule; this inflates the candidate set to 23–72.
6. E-Diagnosis/CIRCA ran in a Python 3.14 RCAEval 1.12.3 environment without torch, at defaults; no other RCAEval baselines were run.
7. Metrics only (no logs/traces).

## 7. Deviations from the rules and plan (disclosed)

| # | Deviation | Handling |
|---|---|---|
| D1 | **Amendment 1** ([`EXTERNAL_EVAL_PLAN_AMENDMENTS.md`](EXTERNAL_EVAL_PLAN_AMENDMENTS.md)) added secondary arm V3-OBS-TOP15 and clarifications after observing the 15-variable limit on the 5 smoke cases. | Committed (`a4e5214`) **before** any non-smoke run; primary arm and criterion unchanged; V3 hashes unchanged (`external_freeze_hashes.py --check` = PASS). |
| D2 | **R7 "Do NOT merge" overridden by the user** ("finish it and force merge"). | Interpreted as a normal `gh pr merge`; no force-push, no history rewrite. |
| D3 | Subagent spawning for A and B failed/was cancelled once each and was restarted; their work was merged locally from `wt-A`/`wt-B` clones. | No effect on results; no non-smoke data touched by the failed attempts. |
| D4 | The `Clusters.ci` helper in `scripts/sprint451_utility_sensitivity.py` raises `IndexError` for constant utility (ALWAYS-ABSTAIN, STRICT). | Worked around inside `external_rcaeval_analyze.py`; the frozen sprint script is unmodified. |
| D5 | Push-time secret scan skipped for the artifact commit (too many files, 2961 > 500). | Commit-time scan was clean; artifacts are numeric JSON only. |

## 8. Runtime

One-shot run: **6357 s (1 h 46 min)**, 2026-11-30 12:04:47 → 13:50:44 IST, 8 parallel workers, 370 cases × 8 methods = 2960 records, 0 missing, 245 logged errors (all CIRCA). Almost all of the time is RCAEval CIRCA on Train Ticket (4–14 min per case).
Full log: [`artifacts/external_rcaeval/run_log.md`](../artifacts/external_rcaeval/run_log.md). Independent verification: see [`EXTERNAL_EVAL_VERIFIER_REPORT.md`](archive/EXTERNAL_EVAL_VERIFIER_REPORT.md) — **6/6 checks PASS** (plan-before-data ordering, V3 hashes unchanged, smoke excluded, all numbers recomputed independently, no dataset files committed, no history rewrite). Caveats the verifier noted: a fresh clone has no reflog, so absence of a force-push is inferred from linear ancestry; commit dates are author-supplied.

Full test suite after the run: 1113 passed, 1 failed (`test_sprint442_reproducibility.py::test_sealed_and_historical_materials_are_not_tracked_in_git`, pre-existing since Phase 0, unrelated).

## 9. Reproduce

```
python scripts/external_freeze_hashes.py --check
PYTHONPATH=src:. python scripts/external_rcaeval_analyze.py --expected-cases 370
```
(per-case inputs are committed; the dataset itself is not and is not needed for the analysis.)
