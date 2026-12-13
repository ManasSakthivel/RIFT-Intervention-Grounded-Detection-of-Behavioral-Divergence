# V4 baseline fairness audit (group B: B0-EARLIEST, ALWAYS-ABSTAIN, ORACLE, frozen V3 / V3-OBS)

Runner: `scripts/v4_baseline_run_b.py`; outputs `artifacts/v4/baselines/<method>/<split>/` (per-case JSON + summary.json), splits dev (255) and calib (120).
Test (RE2) is refused unless `RIFT_V4_TEST_UNLOCK=1` and `artifacts/v4/freeze_hashes.json` exist (and the loader is deliberately unwired until the lead supplies it).
V3-OBS dev numbers reproduce the earlier artifact exactly (cov 0.302, AC@1 0.216).

## Dev results (n=255; U = (correct - 2*wrong)/n; n_do=0 for all so the kappa term is 0)
| method | coverage | precision | AC@1 (all) | AC@3 (ranking) | U |
|---|---|---|---|---|---|
| ALWAYS-ABSTAIN | 0 | - | 0 | 0 | 0 |
| ORACLE-ROOT (upper bound, not a method) | 1 | 1 | 1 | 1 | 1 |
| B0-EARLIEST (answers whenever any z>=3 onset exists) | 1.00 | 0.251 | 0.251 | 0.525 | -1.247 |
| B0-EARLIEST-TOPO (candidates restricted/aggregated via documented call graph) | 1.00 | 0.341 | 0.341 | 0.612 | -0.976 |
| B0-EARLIEST-ABSTAIN (abstainer fit on calib) | 0.114 | 0.897 | 0.102 | 0.525 | +0.078 |
| V3-OBS (frozen) | 0.302 | 0.714 | 0.216 | n/a (single answer) | +0.043 |
| best v4 dev config (k10_topo1_wa0.3_C0.1, of 49 logged) | 0.271 | - | 0.251 | 0.796 | +0.212 |
Calib: B0-EARLIEST AC@1 0.442; B0-EARLIEST-ABSTAIN U +0.042 (in-sample); V3-OBS U -0.233.

Honest reading: v4 wins on AC@3 and on utility (abstention), but on AC@1 it does NOT beat B0-EARLIEST-TOPO (0.341 vs at most 0.278 for the
best v4 configs). Paper claims must be about ranking quality (AC@3) and safe abstention, not top-1 over naive earliest onset. v4 U values are
dev-selected maxima (optimistically biased); baselines are not dev-selected.

## Audit items
1. Identical inputs: all methods consume the same adapter output (`rcaeval_adapter.to_rift_obs`: per-service series, baseline stats, incident window; cache/v4obs), the same case ids from the manifest, the same per-case schema and the same metrics code (`external_rcaeval_analyze._metrics`, lambda=2, kappa=0.05). B0 uses the repo B0 rule verbatim (first |z|>=3 in the incident window) with the full ranking exposed (the repo class returns only top-3).
2. Tuning budgets: v4 has about 46-49 dev configs (`artifacts/v4/config_log.jsonl`: k, topology, 3 ranking weights, C) with calib-fit abstention. Baselines <=10: B0 has 0 tuned configs (theta=3 fixed repo constant), B0-ABSTAIN has 3 (C in {0.1,1,10}, calib only; features onset gap, #anomalous, relative first onset), V3 frozen (0). So v4 had roughly 10-15x the tuning budget.
3. Abstention variants: B0-EARLIEST never abstains (except no onset); B0-EARLIEST-ABSTAIN is the counterpart of the v4 abstainer (same logistic + calib-threshold machinery, `attribution_v4.abstain.calibrate`, but 3 features vs 9). V3-OBS abstains by its own gates. ORACLE and ALWAYS-ABSTAIN bracket the utility scale.
4. Who sees what: no method sees dev/calib labels at inference. Labels are used only to fit abstainers on calib (v4, B0-ABSTAIN) and to score. v4 additionally uses the EBD top-k prefilter and FCI; V3 uses its own EBD/FCI/identifiability gates; B0 uses raw onsets.
5. Topology asymmetry: v4 topo1 configs use an EXTERNAL call graph (public manifests, not RCAEval data) to forbid PAG edges; plain B0 does not. Implemented fix: B0-EARLIEST-TOPO maps metric nodes to owning call-graph services via the same `topology.owner_of`, drops unmappable nodes, aggregates by earliest onset. It lifts AC@1 from 0.251 to 0.341, so part of v4 advantage over B0 comes from external knowledge. Compare topo1 v4 against B0-TOPO and topo0 v4 against plain B0. Not done (recommended): topology-restricted V3, and checking that p3a graph-based baselines receive the same graph.
6. ORACLE-GRAPH is infeasible as specified: RCAEval ships no ground-truth causal graph, only the root-cause service label; the documented call graph is a prior, not the true causal graph. We provide ORACLE-ROOT (true root at rank 1) strictly as an upper bound, never in the main comparison. An oracle call-graph arm is effectively B0-EARLIEST-TOPO.
7. V3-OBS comparability: V3 returns one answer (its first intervention target, interventions refused), so AC@3 equals AC@1; V3-OBS-TOPk arms (same prefilter budget) are in artifacts/v4/dev/*/summary.json.
8. RE2 shift: test has the socket fault type, which is unseen in dev/calib. All abstainers are calibrated without it; expect coverage/precision drift; report per-fault-type results and treat socket as out-of-distribution. v4 system features (sys_ob, sys_ss) assume the same three systems, which holds for RE2.
9. Statistics: dev cases are cluster-correlated (5 reps per group); use cluster-bootstrap CIs (as in v4_run_dev) for paired differences against these baselines.
