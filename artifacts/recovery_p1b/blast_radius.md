# H8 Blast Radius & SLA Impact Policy Diagnostic

## Headline Findings
- **Actual Code Denials:** **0 out of 69 typical incidents (0%)** are denied under the current implementation.
  - **Reason:** `max_blast_radius` (0.30) and `max_sla_impact` (0.05) are implemented as *soft checks* in `SafetyController.assess_pre_intervention` (adding strings to `checks_failed` but allowing the decision to remain `APPROVED_SUPERVISED` instead of hard aborting).
- **Strict Policy Denials:** If soft checks were strictly enforced as hard gates, **6 out of 69 typical incidents (8.7%)** would be denied.
  - **Affected Incidents:** Exactly 6 scenarios have roots denied: the 3 Network Latency (NL) scenarios with root `frontend` (blast radius 0.9091) and the 3 Queueing (QU) scenarios with root `checkout` (blast radius 0.5455), which exceed the `max_blast_radius` threshold of 0.30.
- **Autonomous Blockade:** **No service can ever be authorized as AUTONOMOUS** by default. Because the default SLA impact is `0.01` and the autonomous SLA threshold is exactly `0.01`, any intervention is automatically demoted to `SUPERVISED` because `0.01` is not strictly less than `0.01`.

## Master Topology Table
This table displays the static metrics and safety policy decisions for every service in the Online Boutique graph under the default thresholds (`max_blast_radius = 0.30`, `max_sla_impact = 0.05`).

| Service | In-Degree/Out-Degree | Blast Radius | SLA Impact | Actual Decision | Actual Failed Checks | Strict Decision | Strict Failed Checks |
| :--- | :---: | :---: | :---: | :--- | :--- | :--- | :--- |
| `frontend` | 0/7 | 0.9091 | 0.01 | `APPROVED_SUPERVISED` | `blast_radius` | `DENIED` | `blast_radius` |
| `cart` | 2/1 | 0.0909 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |
| `checkout` | 1/5 | 0.5455 | 0.01 | `APPROVED_SUPERVISED` | `blast_radius` | `DENIED` | `blast_radius` |
| `payment` | 1/0 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |
| `product_catalog` | 2/0 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |
| `recommendation` | 1/1 | 0.0909 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |
| `shipping` | 2/0 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |
| `email` | 1/0 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |
| `currency` | 2/0 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |
| `ad` | 1/0 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |
| `redis_cart` | 1/0 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `None` | `APPROVED` | `None` |

## Scenario-Specific Policy Analysis
Analyzing how the default safety policy handles the root cause for each of the 69 default simulator scenarios.

### Policy Decisions on Ground-Truth Roots per Scenario Type

| Scenario Family / ID | Scenario Name (Example) | Root Cause | Occurrences | Blast Radius | SLA Impact | Actual Decision | Strict Decision | Reason (if Denied) |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- | :--- |
| `CF_xx` (CONFOUNDED) | Shared-host confounder: cart ↔ redis_cart (idx 0) | `cart` | 12 | 0.0909 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |
| `CF_xx` (CONFOUNDED) | Shared-host confounder: payment ↔ email (idx 1) | `payment` | 12 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |
| `CF_xx` (CONFOUNDED) | Shared-host confounder: recommendation ↔ product_catalog (idx 2) | `recommendation` | 12 | 0.0909 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |
| `CF_xx` (CONFOUNDED) | Shared-host confounder: shipping ↔ currency (idx 3) | `shipping` | 12 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |
| `DF_xx` (DEPENDENCY_FAILURE) | Product-catalog OOM crash | `product_catalog` | 3 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |
| `MC_xx` (MULTI_CAUSE) | Multi-cause: payment CPU spike + shipping latency | `payment` | 3 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |
| `NL_xx` (NETWORK_LATENCY) | Network latency on frontend | `frontend` | 3 | 0.9091 | 0.01 | `APPROVED_SUPERVISED` | `DENIED` | `blast_radius` |
| `PL_xx` (PACKET_LOSS) | Packet loss on cart↔redis_cart link | `cart` | 3 | 0.0909 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |
| `QU_xx` (QUEUEING) | Checkout request queue saturation | `checkout` | 3 | 0.5455 | 0.01 | `APPROVED_SUPERVISED` | `DENIED` | `blast_radius` |
| `RC_xx` (RESOURCE_CONTENTION) | Redis memory contention | `redis_cart` | 3 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |
| `SD_xx` (SERVICE_DEGRADATION) | Payment service CPU spike | `payment` | 3 | 0.0000 | 0.01 | `APPROVED_SUPERVISED` | `APPROVED` | `None` |

## Code-Derived Thresholds & Inputs Reference
Below are the exact values and file references for the thresholds used in these calculations:

| Parameter / Threshold | Default Value | File Path & Line Reference | Type / Description |
| :--- | :---: | :--- | :--- |
| `max_blast_radius` | `0.30` | [`src/rift/safety/safety.py:67`](../../src/rift/safety/safety.py:67) | Hard stop threshold (soft check) |
| `max_sla_impact` | `0.05` | [`src/rift/safety/safety.py:68`](../../src/rift/safety/safety.py:68) | Hard stop threshold (soft check) |
| `autonomous_br_threshold` | `0.1` | [`src/rift/safety/safety.py:69`](../../src/rift/safety/safety.py:69) | Autonomous threshold |
| `autonomous_slai_threshold` | `0.01` | [`src/rift/safety/safety.py:70`](../../src/rift/safety/safety.py:70) | Autonomous threshold |
| `sc < 0.3` (Safety Compliance) | `< 0.3` | [`src/rift/optimizer/cost_model.py:193`](../../src/rift/optimizer/cost_model.py:193) | Cost-model denial condition |
| Default SLA Impact | `0.01` | [`src/rift/optimizer/cost_model.py:146`](../../src/rift/optimizer/cost_model.py:146) | Value when impact lookup is missing |

## Assumptions vs. Code-Derived Statements
- **Code-Derived Statements:**
  - The call graph topology structure is loaded directly from `SyntheticBenchmark.CALL_GRAPH` in `src/rift/benchmark/synthetic_benchmark.py:160`.
  - Blast radius is computed strictly as the fraction of downstream descendants over the total service count (11) as implemented in `src/rift/optimizer/cost_model.py:138-143`.
  - Safety controller decisions (`APPROVED_SUPERVISED`, `APPROVED_AUTONOMOUS`, etc.) and thresholds are loaded directly from `src/rift/safety/safety.py`.
- **Assumptions:**
  - *Default SLA impact:* SLA impact defaults to `0.01` because `impact_lookup` is not defined or configured in default simulator scenarios.
  - *SLA Weights:* Default cost weights are set to equal parts (`w_br = w_slai = w_rc = w_sc = 0.25`) per the configuration in `configs/validation.yaml:40-43`.

---

## ADDENDUM (Bob, after review): what the executed path actually decides

The tables above describe `SafetyController.assess_pre_intervention` in isolation, where the blast-radius and
SLA-impact limits are *soft* checks (they only add to `checks_failed`). **The only executed path is
`ProbeExecutor`**, which (a) DENIES whenever `assessment.checks_failed` is non-empty
(`src/rift/intervention/probe_executor.py`, "soft safety checks failed") and (b) DENIES an
`APPROVED_SUPERVISED` assessment unless a `supervisor_approval` hook is configured. The headline
"0 of 69 denied" therefore does NOT describe probe execution. Reproduce with
`PYTHONPATH=. python3 artifacts/recovery_p1b/h8_executor_effective.py` (dry-run backend, default thresholds;
output `h8_executor_effective.json`; run on macOS, Python 3.9.6):

| Condition (default thresholds, Online Boutique graph, 11 services) | Services DENIED by the executor | Reason |
|---|---|---|
| No supervisor hook (what `scripts/stage4_intervention_orchestrator.py` configures for live probes) | **11 / 11** | `frontend`, `checkout`: `blast_radius` 0.9091 / 0.5455 ≥ 0.30. All other 9: `SUPERVISED probe without supervisor approval` (default `sla_impact` 0.01 is not < `autonomous_slai_threshold` 0.01, so nothing is ever AUTONOMOUS). |
| With a supervisor hook that approves everything (the `e2e_runner` DRY-RUN executor configures exactly this, `e2e_runner.py:571`) | **2 / 11** (`frontend`, `checkout`) | `blast_radius` ≥ `max_blast_radius` (0.30). |

Consequences for the 69 default simulator scenarios (ground-truth roots from the table above):
- no supervisor hook: the root is DENIED for probing in **69 / 69** scenarios;
- supervisor hook present: the root is DENIED in **6 / 69** scenarios (3 NETWORK_LATENCY with root `frontend`,
  3 QUEUEING with root `checkout`); the other 63 roots are probe-able.

Answer to the question "is the root of a typical incident undeniable-by-policy?": **No.** With default thresholds and
the P1 executor, the root is deniable in every scenario unless a supervisor approval hook exists, and denied
regardless of supervision for the two high-fan-out roots (`frontend`, `checkout`). No threshold was changed.
Assumptions as above (SLA impact defaults to 0.01 because no impact lookup is configured; blast radius = descendants/11).
