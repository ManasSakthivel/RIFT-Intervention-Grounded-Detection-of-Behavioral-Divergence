# External Evaluation Plan — frozen RIFT V3 on RCAEval RE1 (metrics only)

**Status:** PRE-REGISTERED. Written and committed **before any RE1 data was downloaded or opened** (rule R2).
**Date written:** 2026-11-30 (IST). **Branch:** `external-eval/rcaeval-re1`. **Freeze tag:** `v3-frozen-external`.
**Evidence class of every number produced under this plan:** **E1** (one-shot, pre-specified, external).
Only public documentation of RCAEval (its README: dataset sizes, fault types, file layout) was read to write this plan. No
dataset file, `cases.parquet` index, or `inject_time.txt` was downloaded or opened.

## 0. Freeze record

| Item | Value |
|---|---|
| Repository state frozen | `main` @ `c23d76f` ("RIFT: complete final research validation and recovery sprint") + the Phase-0 commit that adds this plan, `scripts/external_freeze_hashes.py`, `artifacts/external_rcaeval/freeze_hashes.json` and the `.gitignore` entry |
| SHA-256 of `src/rift/attribution_v3/` (directory hash, see script) | `f717b1538754cf451f0c4618dd4ba9f824ff281347c675887417db0c3bda0213` |
| SHA-256 of V3 configuration (all `V3_CONFIGS`, `rift_v2` constants, literals passed by `run_v3`) | `e21cbd1c4aa560e2c3ce19dcb5f115e0b09b85d8115c28062aa09ed6cad69f7e` |
| Dependency hashes (rift_v2.py, ebd/, fci/, identifiability/, cid/, baselines/__init__.py, requirements.txt) | `artifacts/external_rcaeval/freeze_hashes.json` |
| Re-check command (any phase, verifier) | `python scripts/external_freeze_hashes.py --check` → must print `FREEZE CHECK: PASS` |
| Python environment | Python 3.11 venv from the repo's own `requirements.txt` (numpy 2.0.2, pandas 2.3.3, causal-learn 0.1.4.8, …) |
| Existing test suite at freeze (`PYTHONPATH=src:. pytest tests`) | **1024 passed, 1 failed**, 0 errors. The one pre-existing failure (not fixed, not touched): `tests/unit/test_sprint442_reproducibility.py::test_sealed_and_historical_materials_are_not_tracked_in_git` |

Everything under `src/rift/attribution_v3/` and the V3 configuration is frozen. After the tag, **no** V3 threshold, weight, window
length, alpha, `V3Config` field or inherited constant may change (R3). New code is allowed only in new files
(`src/rift/external/`, `scripts/external_rcaeval_*.py`, `tests/unit/test_rcaeval_*.py`, `tests/unit/test_external_*.py`).

## 1. Datasets

RCAEval **RE1**, metrics only (no logs, no traces), three systems. Layout per the public README: five fault types
(`cpu`, `mem`, `disk`, `delay`, `loss`) × five root-cause services per system × five repetitions = **125 cases per system, 375 total**.

| System | RE1 suite | Cases | Metric columns per case (README) |
|---|---|---|---|
| Online Boutique (OB) | RE1-OB | 125 | 49–59 |
| Sock Shop (SS) | RE1-SS | 125 | 57–63 |
| Train Ticket (TT) | RE1-TT | 125 | 198–238 |

* 5 **smoke cases** (§9) are excluded from all reported results → **370 reportable cases** (per-system counts depend on the draw and are written to `smoke_ids.json`).
* Every case has exactly one ground-truth root-cause **service** (encoded in the case name, e.g. `{system}_{service}_{fault}_{rep}`) and an injection time.
* Data live only under `data/external/` (git-ignored). Dataset files are never committed; downloaded files are treated as data only, never executed (R6).

## 2. Method under test: V3, observational path only (n_do = 0)

RE1 is a **replay of recorded metrics**. There is no system on which `do(x)` can be executed, and simulating an intervention
would fabricate evidence. Therefore **n_do = 0 for every case and every method**. Interventional steps of V3 are not run.

Pipeline (all frozen code, called unchanged through `src.rift.attribution_v3.rift_v3.run_v3`):
EBD R1/R2/R3 divergence (`theta_detect=3.0, theta_persist=2, max_gap_windows=1, DELTA_T=10 s`) → FCI PAG (`alpha=0.05`, ≤15 variables)
→ identifiability gate (`NOT_IDENTIFIABLE` ⇒ abstain) → corroboration gate (≥2 divergent services) → V3 attribution.

**Structural fact established before data access.** In `run_v3`, an attribution is emitted only from the interventional stage
(`confirmed` effects from `do(x)` + the source rule); `POSSIBLE_ROOT` is, by V3's own specification, never counted as an
attribution. With every intervention refused, V3 therefore cannot emit an attribution at all. This was checked on 60
**synthetic dev** scenarios (not RE1; `datasets/rift_v2/dev.json`; script `scripts/external_v3_noint_probe.py`): with an `intervene_fn` that raises, V3 returned an attribution in 0/60;
45/60 reached the first intervention request (i.e. passed EBD, FCI, identifiability and corroboration gates), 15/60 abstained earlier.
To make the evaluation informative, **two V3 arms are pre-specified**, both implemented only by wrapping `run_v3` (no V3 code change):

| Arm | Definition | Role |
|---|---|---|
| **V3-OBS-STRICT** | `run_v3` verbatim with an `intervene_fn` that refuses (raises `NoInterventionAllowed`). Answers only if `run_v3` itself returns a non-abstained attribution. By the argument above it is expected to abstain on every case, i.e. to be equivalent to ALWAYS-ABSTAIN. | Sanity / transparency. Reported, no success criterion. |
| **V3-OBS** (headline arm) | Same call. If the refusing `intervene_fn` is **invoked**, `run_v3` has already passed the EBD, FCI, identifiability and corroboration gates, and its first request `x` is its earliest-divergent candidate (`cands[0]`, sorted by `(t*, −anomaly_score, id)`). V3-OBS **answers `x`** (predicted root = `x`), n_do = 0. If `run_v3` abstains before requesting an intervention (`INSUFFICIENT_BASELINE`, `INSUFFICIENT_SAMPLES`/`GRAPH_DISCOVERY_FAILURE`, `NO_CANDIDATES`, `NOT_IDENTIFIABLE`, `SOLE_DIVERGENCE_NO_CORROBORATION`) V3-OBS abstains. | Headline V3 arm = "V3's observational gates + earliest-divergence rule". |

**Honest labelling (pre-committed).** V3-OBS is a *pre-specified derived readout of V3's observational stage*, **not** V3's published
attribution (which requires interventions). Any claim made from it must say so and must not be described as "RIFT V3 attributes…".
The V3-STRICT result will be reported next to it in every table.

## 3. Comparators

| ID | What | Source |
|---|---|---|
| **ALWAYS-ABSTAIN** | Never answers. U = 0 by construction. | trivial |
| **B0-EARLIEST** | Earliest service whose pre-fault-z crosses \|z\| ≥ 3 in the post window; abstains if no service crosses. Ties broken by lexicographic service id. | `scripts/run_adversarial_benchmark.py::EarliestAnomalyBaseline` (existing, unchanged), fed the same adapter output as V3 |
| **BARO** | Multivariate Bayesian online change-point detection (RCAEval `RCAEval.e2e.baro`) | RCAEval's implementation |
| **CIRCA** | Causal-inference RCA, structural graph + regression (RCAEval `circa`) | RCAEval's implementation |
| **E-Diagnosis** (ε-Diagnosis) | Tail-ratio / ε-statistics ranking (RCAEval `e_diagnosis`) | RCAEval's implementation |

The three RCAEval baselines are named **now** and fixed. If one cannot be installed or run in plumbing tests (smoke cases only) it is
reported as `NOT RUN` with the reason; **no substitution after data access**. RCAEval baselines always return a ranking, so they
always answer; the predicted root is the **service** parsed from the rank-1 indicator (`<service>_<metric>` → `<service>`, longest
known-service-prefix match against the case's service set). A rank-1 service not in the case's service set is a wrong answer.
RCAEval methods receive the same time slice and the injection time as V3 (the same information), run at RCAEval's default parameters.

## 4. Window definition (fixed now)

For each case, with `inject_time` the recorded injection Unix time:

* **Pre-fault normal window:** the last 600 s before injection, `[inject−600, inject)`. If fewer than 600 s exist, all available pre-injection data; fewer than 8 ten-second bins on fewer than 2 services ⇒ V3's own `INSUFFICIENT_BASELINE` abstention.
* **Post-injection window:** `[inject, inject+600 s]` intersected with available data.
* **Re-based RIFT time axis:** `t' = (t − inject_time) + 100.0`, so injection is at `t' = 100.0` = V3's frozen `INCIDENT_START`. Pre-fault bins therefore have `t' < 100` (V3's baseline test `time < 100`), post bins `t' ≥ 100` (what V3's FCI reads). `incident_window = (100.0, last post bin)`.
* **Grid:** 10 s bins (V3's frozen `DELTA_T`), bin = mean of raw samples; empty bins are left absent (V3 tolerates missing rows). No other smoothing/interpolation in the adapter.
* **One scalar series per service** (V3's contract). Candidate services = the set of column prefixes (`<service>` of `<service>_<metric>`). For service *s*: take its metric columns; drop columns that are constant (std = 0) in the pre-fault window; for each remaining column compute `z = (x − mean_pre) / (std_pre(ddof=1) + 1e-9)` on the pre-fault window; clip `|z| ≤ 50`; series value at each bin = `max_k |z_k|`. (Reason: RE1 injects CPU/MEM/DISK/DELAY/LOSS faults which surface in different metric types; the aggregate is fault-type-agnostic and uses no label.) `baseline_stats[s] = {mean, std(ddof=1)+1e-9}` of that aggregated series on the pre-fault window.
* `call_graph`: empty `DiGraph` over the services (RE1 has no traces); V3 does not use it for ancestry.
* **Plumbing amendments:** if smoke-case debugging shows a *parsing* or *schema* defect (e.g. column-name parsing), it may be fixed in the adapter **only**, logged with timestamp in `docs/EXTERNAL_EVAL_PLAN_AMENDMENTS.md` and committed **before** the one-shot run. The window lengths, aggregation rule and all V3 parameters above may not be changed.

## 5. Outcome mapping

Every RE1 case has a true root service. Per case and method:
`answered` = method produced a root; `correct` = answered ∧ predicted == true root (service-level); `unsafe` = answered ∧ ¬correct (**a wrong answer is unsafe**); abstention (including a crashed/timed-out run, per §10) = **benign miss** (`correct = unsafe = 0`). There is no "abstention required" case in RE1, so no right-answer-by-luck term.

## 6. Metrics

All computed over the reportable cases of each method (N = 370, or the OB-only fallback set), overall and per system / per fault type:

* **coverage** = answered / N · **precision on answered** = correct / answered · **AC@1 over all cases** = correct / N (abstention = miss) · **unsafe rate** = unsafe / N (also reported per answered).
* **Utility** `U = C − λ·S − κ·n_do` per case (same definition as `scripts/sprint451_utility_sensitivity.py`), averaged. Grid reused from that script: λ ∈ {0.25, 0.5, 1, 1.5, 2, 3, 4, 5}, κ ∈ {0, 0.025, 0.05, 0.10}. n_do = 0 for every method here, so κ has no effect and is shown only for grid parity. **Headline operating point: λ = 2, κ = 0.05** (as in `docs/recovery/sprint7_probes/v3_vs_all_baselines.py`). Break-even precision at λ is λ/(1+λ) (0.667 at λ = 2).
* **Uncertainty:** cluster bootstrap, clusters = **system × fault_type (15 clusters)**, resample whole clusters with replacement, ratio estimator (Σ over drawn clusters / Σ sizes), **B = 4000, seed = 7**, 95 % percentile CI. Paired differences (method − comparator) use the same draws. Implemented by reusing `Clusters` / `util` from `scripts/sprint451_utility_sensitivity.py` and the bootstrap form of the Sprint-7 probe.

## 7. Pre-stated success / failure criteria

* **PRIMARY (the criterion).** ΔU = U(V3-OBS) − U(ALWAYS-ABSTAIN) = U(V3-OBS) at (λ = 2, κ = 0.05) has a 95 % cluster-bootstrap CI whose **lower bound is > 0**. → **MET**.
  * CI upper bound < 0 → **NOT MET (V3-OBS worse than abstaining)**.
  * CI contains 0 → **NOT MET (inconclusive)**.
* SECONDARY (descriptive, no multiplicity correction, no claim of significance unless the CI excludes 0 at the stated point): ΔU of V3-OBS vs B0-EARLIEST; vs each RCAEval baseline; the same at every λ in the grid; V3-OBS precision vs B0-EARLIEST precision; V3-OBS-STRICT (expected ≡ ALWAYS-ABSTAIN).
* If PRIMARY is not met the results document says so in its first paragraph. No parameter is changed afterwards (R3), and no post-hoc subset, metric or operating point may be promoted to a headline. Post-hoc analyses, if any, are labelled **EXPLORATORY** and carry evidence class E2.

## 8. Run protocol

* Phase 1 builds adapter / baselines / analysis on the smoke cases only. Phase 2 runs every method **once** on all non-smoke cases (`scripts/external_rcaeval_run.py`). Re-runs are allowed only for crashes whose fix touches adapter/plumbing code, never V3 logic (R5); each is logged with its reason in `artifacts/external_rcaeval/run_log.md`.
* Per-case JSON schema (all methods): `{case_id, system, fault_type, method, answered, predicted_root, true_root, correct, unsafe, n_do, runtime_s, error}`.
* Per method per case timeout: 900 s. A timeout or exception is recorded in `error` and scored as an abstention (benign miss) — for **every** method, baselines included — and the per-method error count is reported next to every table.
* Seeds: V3 scenario seed = 7 for every case; no other randomness.

## 9. Smoke-set selection rule (R4)

1. List all 375 RE1 case ids, normalised to lower-case `{system}_{service}_{fault}_{rep}`, sorted ascending (byte order).
2. `idx = numpy.random.default_rng(7).choice(375, size=5, replace=False)`; smoke ids = `ids[idx]` in draw order. (numpy 2.0.2.)
3. The resulting list is written once to `artifacts/external_rcaeval/smoke_ids.json` (authoritative if numpy's stream ever differs).
Only these 5 cases may be inspected by any agent while debugging. They are excluded from every reported number. The full-run script refuses to score them.

## 10. Fallback

If time runs out, report **Online Boutique only** (125 − smoke-in-OB cases), labelled "RE1-OB only" in every table and in the ledger. No other subset fallback is allowed.

## 11. Known limitations stated in advance

* V3 is designed for interventional attribution on latency-style metrics; this evaluation exercises only its observational stage and a fault-type-agnostic aggregate signal. A negative result is therefore a statement about *V3-OBS under this adapter*, not about the full interventional method.
* 15 clusters make cluster-bootstrap CIs wide; results are only informative if effects are large.
* Service-level match only; the root-cause *indicator* (metric) is not scored.
* RE1 faults are injected into one service of a controlled testbed; this is external to RIFT's synthetic benchmark but is not production data.
