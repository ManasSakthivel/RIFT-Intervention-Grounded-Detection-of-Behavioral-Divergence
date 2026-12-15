# RIFT v4.1 — development report (DEV only, not confirmatory)

**Status.** All numbers below are on the *development* pool RE1 (375 cases) + RE2 (270 cases) = 645 cases. RE2 had already been evaluated by v4 and is
treated as dev here. Nothing in this report is a confirmatory result; the fresh dataset RE3 was not loaded or read by this work. No claim is made
about accuracy or coverage relative to BARO or V3-OBS.

## What v4.1 changes
Only the final answer/abstain decision. The frozen v4 pipeline (EBD → top-k prefilter → topology-constrained FCI → `rank()`; config
`k10_topo1_wt1_wa0.3_wd0_C0.1`) is imported unchanged; its ranking is cached once per case (`scripts/v4_1_extract_features.py`, cache outside git:
`/root/testproj/cache/v4_1_features/<suite>/<case>.json`). v4.1 replaces the single calibrated-logistic score + one threshold by a calibrated decision rule
(`src/rift/attribution_v4_1/`). No new data, no interventions, no labels at inference.

*Reproduction check of the cache vs committed v4 results:* RE2 270/270 rankings, scores and answer decisions identical to `artifacts/v4/test/v4`;
RE1 dev 255/255 rankings identical (committed files store a top-5 prefix; prefix matches), scores and answers identical.

## Protocol (fixed in advance)
* Candidates: 29 distinct configurations (dedup by canonical config JSON; all logged in `artifacts/v4_1/config_log.jsonl`, 29 candidate lines + 1 reference line;
  limit was 40). Budget not extended.
* Selection criterion: pooled mean dev utility `U = mean(correct − 2·wrong)` (λ=2; κ·n_do = 0 offline, same as `scripts/v4_analyze.py`) under
  **leave-one-cluster-out CV**; cluster = system × fault_type over RE1+RE2 pooled (18 clusters: 15 × 40 cases + 3 × 15). Calibration fitted on all other
  clusters' cases, evaluated on the held-out cluster; first maximum wins. Per-cluster-averaged utility, coverage and precision also reported.
* Reference arm (not among the 29): frozen v4's decision (`abstain.calibrate`, C=0.1, in-sample utility-max threshold) **refitted in the identical LOCO manner**.
* Candidate families: score model = L2 logistic regression on the 9 v4 confidence features (`base`) or + 7 label-free gate quantities (`ext`: FCI ok,
  log n_div, log n_nodes, anc/desc of top-1, log-A gap to runner-up, # candidates diverging within 30 s of the top-1); C ∈ {0.1, 1};
  decision ∈ {in-sample threshold, threshold on inner-LOCO out-of-cluster scores, Platt recalibration of out-of-cluster logits with answer iff
  P ≥ p* (p* = 2/3 is the λ=2 break-even; also 0.6, 0.75), same with per-system intercept, per-system thresholds}; two-stage variants with a stage-1 hard gate
  (margin, t-gap, FCI ok).

## Result (LOCO CV, 645 dev cases)
| arm | utility U | per-cluster-avg U | coverage | precision | answered / correct / wrong |
|---|---|---|---|---|---|
| v4 decision, refit LOCO (reference) | 0.152 | 0.182 | 0.319 | 0.825 | 206 / 170 / 36 |
| **v4.1 `v41_ext_C1_bayes_sys_p0.6667_g0.03-0-0`** (best of 29) | **0.223** | 0.232 | 0.302 | 0.913 | 195 / 178 / 17 |

Paired cluster bootstrap (B=5000, 18 clusters) of ΔU = v4.1 − v4(LOCO): +0.071, 95% CI [0.019, 0.127]; descriptive only and **selection-biased** (best of 29).
28 of 29 candidates beat the reference arm (median candidate U = 0.198), i.e. a large part of the gain comes from the LOCO-refit v4 arm being weak
(strong L2 C=0.1 score and in-sample utility-max threshold), not from the particular winner; the winner is only +0.005 above the runner-up
(`v41_base_C0.1_thr_oof_g0-1-0`, `v41_ext_C1_thr_oof`: 0.2186), within noise.

For orientation, the **deployed** frozen v4 decision (threshold 0.595 fitted once on the 120 RE1 calib cases; not cluster-held-out, so not comparable under LOCO) scores on the same cases:
all 645: U 0.211, coverage 0.253, precision 0.945; RE2 (270): U 0.244 / 0.267 / 0.972; RE1 non-calib (255): U 0.212 / 0.271 / 0.928.
v4.1 LOCO on the same subsets: all 0.223 / 0.302 / 0.913; RE2 0.285 / 0.363 / 0.929; RE1 non-calib 0.212 / 0.282 / 0.917.
So against the deployed v4 the dev advantage is small (+0.012 pooled, ≈0 on RE1 non-calib) and mostly on RE2; v4.1 answers more at slightly lower precision.
Per-system (LOCO, v4.1 vs v4 refit): ob U 0.414 vs 0.321, ss 0.242 vs 0.135, tt 0.014 vs 0.000 — thus tt (47 of its 215 cases have an FCI failure) stays nearly always abstained.

## Frozen artifacts
* `artifacts/v4_1/frozen_config.json` (config id `v41_ext_C1_bayes_sys_p0.6667_g0.03-0-0`, hash `3ebe106bbf17`), `artifacts/v4_1/calibration.json`
  (fitted on all 645 dev cases), `artifacts/v4_1/cv_results.json` (all 29 candidates + reference, per-cluster), `artifacts/v4_1/config_log.jsonl`.
* Decision rule: answer iff stage-1 gate (v4 score margin ≥ 0.03 and a candidate exists) passes AND the recalibrated probability that the v4 top-1 is correct
  (Platt on out-of-cluster logits + per-system intercept) ≥ 2/3.
* Runner `scripts/v4_1_run.py` (per-case JSON in the v4 schema, `method: "V4.1"`, plus `v4_answered`, `v4_score`, `v41_reason`);
  freeze `scripts/v4_1_freeze.py` (`--write` pending the lead; baseline configs are globbed at freeze time).

## Caveats
* The final calibration is fitted on all dev data, so in-sample dev numbers (coverage 0.31, precision 0.92, U 0.236) are optimistic; only the LOCO numbers above are out-of-fold.
* LOCO leaves out a cluster but RE1/RE2 share service/fault generators, so the CV is not independent-dataset evidence. Winner's-curse applies.
* One exploratory run of a single candidate (`ext, C=1, bayes_sys, p*=2/3`, no gate) preceded the logged sweep; that configuration is included in the sweep and the log.
* Confirmation requires the fresh data (RE3) run once through `scripts/v4_1_run.py --fresh`.
