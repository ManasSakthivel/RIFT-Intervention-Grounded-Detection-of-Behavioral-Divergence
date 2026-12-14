# RIFT — Authoritative Status

**This file is the single authoritative status document.** Where any other document (README, `docs/FINAL_*.md`, `docs/SPRINT*.md`, `docs/CLAIMS_REGISTRY.yaml`, `REPORT_LOCAL.md`) disagrees with it, this file wins. Older reports are kept for provenance only and carry a HISTORICAL banner.

Branch: `v4` line (frozen V3 = git tag `v3-frozen`, untouched). Last updated: Phase 0 of RIFT v4.

> **v4 close-out note (2026-12).** The v4 outcome is: H-A FAILED, H-B HOLDS (abstention-driven), H-C INCONCLUSIVE; a negative-results / evaluation-methodology study. The only allowed v4 claims are in [`CLAIMS.md`](CLAIMS.md); numbers in [`RESULTS_FOR_PAPER.md`](RESULTS_FOR_PAPER.md). The V3-era statements below (e.g. about V3-OBS vs always-abstain on RE1) remain accurate for V3 and are kept for provenance. Historical reports are in [`archive/`](archive/README.md).

## 1. One-paragraph summary

RIFT is a research prototype. There is **no positive, valid, confirmatory result** for it. On the one external, one-shot evaluation (RCAEval RE1, frozen V3), V3 does not beat the always-abstain baseline. All earlier favourable numbers (0% FAR, "H2/H4 confirmed", ">50% cost reduction", n=15 held-out) come from small synthetic or contaminated evidence and are withdrawn or qualified below.

## 2. Evidence that stands

| Evidence | Result | Source |
|---|---|---|
| External RCAEval RE1, frozen V3 (V3-OBS primary), N = 370 non-smoke cases, 15 clusters (system x fault type), evidence class E1 (one-shot) | **DeltaU = U(V3-OBS) - U(ALWAYS-ABSTAIN) = -0.046, 95% CI [-0.242, +0.125]** at lambda = 2, kappa = 0.05. CI contains 0: V3 is neither shown to beat nor to lose to abstaining. | `docs/EXTERNAL_EVAL_RESULTS.md`, `artifacts/external_rcaeval/` |
| Same run, coverage | Frozen V3 **abstained on 245/370 cases (all Sock Shop 123 and Train Ticket 122) with `SubgraphTooLargeError`**; coverage 0.311 comes entirely from 115 answered Online Boutique cases; precision on answered 0.617 (break-even at lambda = 2 is 0.667). | same |
| Same run, comparators | V3-OBS beats B0-EARLIEST, BARO, E-DIAGNOSIS only because it abstains on 69% of cases; vs CIRCA DeltaU = -0.059 [-0.247, +0.082]. Secondary contrasts are descriptive, uncorrected. | same |
| Synthetic dev/val (V3 was developed on these; non-confirmatory) | Mean U = -0.338 vs always-abstain 0 (V2 -0.562). Unsafe attributions V2 -> V3: 79 -> 48 of 252 (development evidence only). | README, `docs/SPRINT4_5_1_FINAL_REPORT.md` |
| Synthetic held-out, 108 scenarios (SPENT, not valid for new claims) | V2 correct 60/108 vs always-abstain 63/108; V3 re-opened once in Sprint 7: U -0.664 vs V2 -0.594. | README, `docs/recovery/SPRINT7_HELDOUT_EVALUATION.md` |
| Live testbed | Online Boutique, 14/14 containers healthy; **one N=1** tc/netem feasibility trial (50 ms on cartservice, rollback confirmed). No live attribution evaluation exists. | `docs/CLAIMS_REGISTRY.yaml` C011/C012, `docs/phase4/` |
| Confirmatory experiment | Drafted, **not preregistered/approved, not run**. No confirmatory data. | `docs/SPRINT4_5_1_FINAL_REPORT.md` |

## 3. Hypotheses

H1-H4 (live hypotheses): **not tested; no confirmed hypothesis.** Specifically:
- **H2 is NOT confirmed.** Earlier "H2 confirmed" statements came from a small synthetic split where the oracle graph was handed the confounder flag; with a learned graph the pipeline abstains on 0/24 confounded scenarios.
- **H4 is NOT confirmed.** The earlier "50% perturbation/cost reduction" used hard-coded constants (WITHDRAWN); V3 uses ~2.2x the interventions of the random baseline. The observational variants are competitive with interventional ones; no demonstrated benefit of the interventional component.
- H5 and sensitivity grids are exploratory.

## 4. Withdrawn or qualified claims

| Legacy claim | Status | Why |
|---|---|---|
| "H2 confirmed", "H4 confirmed / 50%" (e.g. `docs/FINAL_*`, `docs/RESEARCH_CONTRIBUTION_AUDIT.md`, `docs/REMEDIATION_STATUS.md`, `docs/BASELINE_INTEGRITY_AUDIT.md`) | WITHDRAWN | See section 3. |
| "RIFT eliminates false attributions / 0.00% FAR across all splits", "confounding eliminated" | WITHDRAWN | Trivially achieved by abstaining (also 100% abstention); oracle graph given the confounder flag; learned graph abstains on 0/24; 4 distinct confounded scenarios; the simulator does not put confounding in the data. |
| Held-out n=15 results (`datasets/rift_faults/held_out_test.json`, "100% conditional P@1", "93.33% P@1") | WITHDRAWN | All 15 have content-identical twins in dev/val (contaminated); n=15 CIs are very wide; the file is legacy and unused. |
| "24/24 confounded abstentions" | QUALIFIED | Oracle-only. |
| "39.2% fewer unsafe attributions" | QUALIFIED | Dev evidence, partly via abstaining more. |
| "Beats 7/8 baselines" | QUALIFIED | Not always-abstain; B6/B7 outcome-identical. |
| `CLAIMS_REGISTRY.yaml` C010 (P@1 50% / cond. 60%) | QUALIFIED | Frozen synthetic dev, mock telemetry only. |
| `docs/IEEE_PAPER_DRAFT.md` | WITHDRAWN | Do not cite. |

## 5. Safety state (Phase 0 changes)

Before Phase 0 (audit SF-1): hard stops existed but were not on the executed live path of `src/rift/pipeline/e2e_runner.py`; `rollback()` ignored nonzero `tc` exit; `LinuxTcNetemBackend.rollback()` always deleted the shared root qdisc.

Phase 0 fixes (unit-tested with a fake tc runner; **never validated against a real interface**, so still not live-validated):
- **S-1:** `RIFTEndToEndRunner(dry_run=False)` raises unless given a `SafetyController` and an approved `rift-eval-*` namespace; every live action goes through `SafetyController.assess_pre_intervention` and `LinuxTcNetemBackend` only (SUPERVISED decisions refused unless `allow_supervised=True`; per-service destination IPs required; rollback always attempted in `finally`).
- **S-2:** rollback returns `ROLLBACK_FAILED` (record retained) on any nonzero `tc` exit, in both `NetworkInterventionEngine` and `LinuxTcNetemBackend`; the runner activates the kill switch if end-of-run rollback fails.
- **S-5:** the shared root qdisc is deleted only when no sibling band remains active; a pre-existing root qdisc no longer fails the second band's apply; `verify` runs inside the namespace.
- Tests: `tests/unit/test_tc_safety_phase0.py`.

## 6. Empty / placeholder analysis artifacts

- Deleted (all cells `PENDING` or empty, no data): `analysis/tables/table1_main_results.csv`, `table2_ablation.csv`, `table3_statistics.csv`, `table_ablation.csv`, `table_cost.csv`, `table_main_results.csv`, `table_statistics.csv`, `analysis/figures/fig1_rq_precision.csv`.
- Flagged, not deleted (template-generated, contain **no results**, must not be cited): `analysis/figures/fig1_rq_precision.{png,pdf}`, `fig2_baseline_comparison.{png,pdf}`, `fig3_ablation.{png,pdf}`, `fig4_runtime.{png,pdf}` (generated from the empty tables above). `analysis/tables/table4_scenarios.csv` is a legacy scenario-count table (includes the contaminated 15-scenario split) and is not a result.
- No zero-byte files were found in the repository.

## 7. Open items

- Independent human reviewer (D7) and owner-run full protected test run (D12) are outstanding.
- Frozen V3 `SubgraphTooLargeError` on larger topologies (Sock Shop, Train Ticket) is a property of V3, not fixed in the frozen arm.
- No live (Category C) evidence for any attribution claim.
