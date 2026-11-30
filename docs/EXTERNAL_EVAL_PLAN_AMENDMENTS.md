# External Evaluation Plan — Amendments

Amendments to [`EXTERNAL_EVAL_PLAN.md`](EXTERNAL_EVAL_PLAN.md). Every amendment here was committed **before** any method was run on a non-smoke
RE1 case. The plan file itself is **not edited**; where an amendment supersedes plan text it says so.
No amendment changes frozen V3 (`src/rift/attribution_v3/`, its configuration, `max_variables=15`, windows, alpha, thresholds); this is
checked with `python scripts/external_freeze_hashes.py --check` (PASS at the time of each amendment).

## Amendment 1 — 2026-11-30 (IST), PRE-RUN. Added secondary arm V3-OBS-TOP15; baseline/adapter clarifications

### 1.1 Why (observed on the 5 smoke cases only)

Frozen `run_v3` passes **every** service to `run_fci(..., max_variables=15)`. The 5 smoke cases have 23, 70, 70, 23 and 72 candidate services
(plan §4: every column prefix), so FCI refuses (`GRAPH_DISCOVERY_FAILURE:SubgraphTooLargeError`) and V3 abstains before EBD runs on **all 5**.
Consequently the as-registered V3 arms will abstain on most SS/TT cases (and on every OB case with > 15 prefixes). The pre-registered
primary result is **not changed** by this; a sensitivity arm is added so the result can be interpreted.

### 1.2 Arms after this amendment (supersedes plan §2 table by addition only)

| Arm | Status | Definition |
|---|---|---|
| **V3-OBS** | **PRIMARY — unchanged** | Exactly as registered in plan §2. The success criterion in plan §7 applies to this arm only. |
| **V3-OBS-STRICT** | unchanged | As registered; sanity arm, no criterion. |
| **V3-OBS-TOP15** | **SECONDARY / SENSITIVITY — new** | Same wrapper and same frozen `run_v3` call as V3-OBS, but the adapter passes V3 only the **15 services with the largest post-window aggregate z-score** (below). No criterion; never promoted to headline; every table/summary/ledger row carries the label "SECONDARY / SENSITIVITY". |

**Label-free service pre-selection rule (TOP15).** For each service *s* in the case's aggregated series (plan §4) define
`score_s = max over post-window bins (t' ≥ 100) of (value_s(t') − baseline_stats[s].mean) / baseline_stats[s].std`.
Rank services by `score_s` descending; **ties broken by service name ascending (byte order)**; keep the first 15; services with no post bins are
ranked last. If a case has ≤ 15 services, nothing is removed (TOP15 ≡ V3-OBS on that case). The ground truth is never read by the selection.
The restriction is applied to `metrics`, `baseline_stats` and `call_graph` nodes of the object handed to `run_v3`; nothing else changes
(`incident_window`, seed 7, V3 config). n_do = 0 as everywhere.

### 1.3 Extra reporting required (superset of plan §6)

* For **both** V3 arms (and STRICT): abstention counts **by `abstention_reason`** (and answered count), overall and per system.
* For **TOP15**: per system and overall, the number and rate of cases whose ground-truth service is **not** among the 15 passed (`true_root_in_passed = false`). Computed after the fact from `true_root` for reporting only.
* Per-case records keep the plan §8 schema and may carry **optional extra keys**: `abstain_reason` (str|null), `n_services` (int), `n_services_passed` (int), `true_root_in_passed` (bool|null). The analysis tolerates extra keys.
* V3-OBS (primary) is reported first in every table; the primary verdict in plan §7 is unchanged and is stated in the first paragraph of the results document regardless of TOP15.

### 1.4 Clarifications of plan text found while building the plumbing (no behavioural change to V3 or to the windows/aggregation)

1. **RCAEval baselines do not always answer** (plan §3 said they always return a ranking). In RCAEval 1.12.3, CIRCA ranks only nodes with ≥ 1 PC-graph edge and ε-Diagnosis returns ≤ 3 indicators; either can be empty. An empty ranking = abstention (benign miss), same as any error.
2. **Available data are shorter than ±600 s.** On the smoke cases `data.csv` holds ±360–480 s around injection at 1 Hz. Plan §4 already says "all available data" when less than the nominal window; the adapter uses all of it (36–48 pre bins, 36–48 post bins).
3. **Adapter interpretations of §4:** constancy is tested on raw pre-window samples (max == min or < 2 non-NaN ⇒ dropped); z-scores use mean/std(ddof=1) of the 10 s *binned* pre-window series; bins are `floor((t − inject)/10)` so injection is the left edge of a bin and maps to `t' = 100.0`; `baseline_stats` emitted for a service when it has ≥ 2 pre bins. `time` is integer unix seconds at 1 Hz; `inject_time.txt` is integer unix seconds.
4. **Candidate services include non-service prefixes** (e.g. node-exporter hosts `192-168-…-9100`, truncated network prefixes `front`, `queue`, `session`, `ts`), exactly as the plan's "set of column prefixes" rule implies; they are kept (label-free rule).
5. **RCAEval baselines run at RCAEval's own defaults** (`main.py` preprocessing: drop `*_latency-50`, rename `*_latency-90`→`*_latency`, normal = last 600 rows before injection, anomalous = first 600 rows from injection; with the data length above this is all available data), numpy seed 7. Environment: RCAEval 1.12.3 @ `3c3e25f3f50a511beb777117b63ead4acb8fdf5a`, Python 3.14, no torch (`docs/external_rcaeval_baselines_env.md`).

### 1.5 What is NOT changed

V3 code, `V3_CONFIGS`, `max_variables=15`, `theta_*`, `alpha`, `DELTA_T`, windows (600 s / 600 s, injection at t'=100), aggregation rule, metrics, λ/κ grid, bootstrap (B=4000, seed 7, clusters system×fault_type), the primary success criterion, the smoke set.
