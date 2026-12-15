# PROGRESS_fresh (local mirror; the VM copy at /root/testproj/PROGRESS_fresh.md lacks the lines below the first Phase 0 note)

Start: 2026-12-14T17:49:39Z (VM clock). Hard limit 21:49Z. Job STOPPED at ~18:45 VM time because the VM became unreachable (internal DNS no longer resolves, so the corporate VPN is probably off). After more than 3 attempts the brief says to stop and report. By the local clock the 4-hour wall-clock window has also expired.

## Deviations at the start
- /root/testproj did not exist on the VM. With user approval it was rebuilt: repo cloned from release/v4.bundle, py39 venv from the canonical lock (causal-learn 0.1.4.8), RE1/RE2/RE3 re-downloaded from Zenodo 14590730 (all 9 zips match the Zenodo md5; RE3-OB needed one re-download).
- `pip install -e` fails (broken build-backend in pyproject). Use `PYTHONPATH=$PWD` instead.

| Phase | Status | Result | Next step |
|---|---|---|---|
| 0 | DONE | branch v4-fresh from tag v4-release. `external_freeze_hashes.py --check` PASS. `verify_manifest.py` PASS (51 files, 0 mismatches). Full tests: 1189 passed, 17 skipped, 1 xfailed. S-1, S-2, S-5 all exist with tests (`tests/unit/test_tc_safety_phase0.py`). | - |
| 0 (note) | OPEN | `scripts/v4_freeze.py::verify` reports `scripts/v4_live_arm_breakdown.py` as unhashed. It was added in commit 74942325 after the v4 freeze; it is not in prereg-v4 and was never hashed. This predates this job. Not re-hashed. Tolerated explicitly in `scripts/v4fresh_common.py`; should be recorded in docs/OPEN_FLAWS.md. | add OPEN_FLAWS entry |
| 1a | DONE (uncommitted) | 22 unprotected files scrubbed. `artifacts/stage4_intervention_results.json` skipped (protected). All verifiers still pass. No secrets found in the tree. docs/CLEANUP_LOG.md has the "Second identifier pass" section. | commit |
| 1b | DONE (uncommitted) | 7 links fixed. About 46 unfixable links in the hashed `docs/FINAL_MANUSCRIPT_EVIDENCE_MAP.md`, listed in CLEANUP_LOG. | commit |
| 2a | DONE (uncommitted) | RE1 375 and RE2 270 views built under /root/testproj/data/views and validated: frozen v4 reproduces the committed results on 8 RE1 and 12 RE2 cases. RE3 view: 90/90 usable (structural checks only; no method run on RE3). 12 clusters (system x fault f1-f5), 3 to 10 cases each. Files: scripts/v4fresh_build_views.py, scripts/v4fresh_validate_views.py, artifacts/v4_fresh/case_manifest.json(+.sha256), docs/FRESH_DATA_NOTES.md, scripts/v4fresh_common.py (fresh-data guard). | commit |
| 2b | NOT STARTED | Plan: v4.1 (calibration-only change, <=40 configs, leave-one-cluster-out CV) in src/rift/attribution_v4_1/. Equal-budget tuning (min(40, grid)) of BARO, MicroRCA and E-Diagnosis on RE1+RE2. | resume |
| 2c | NOT STARTED | PREREG_V4_FRESH.md; tag prereg-v4-fresh | |
| 2d, 3a, 3b, 3c, 4a, 4b, 4c, close-out | NOT STARTED | | |

## Not done
No fresh-data numbers exist. No method has been run on RE3. No v4.1 and no new baseline tuning. No prereg tag, no v4-fresh-final tag, no archive or bundle.

## Notes for resuming
- Everything the VM holds is under /root/testproj: repo (branch v4-fresh, uncommitted edits), logs, data/views, data/zips, env.sh.
- Repo-side findings that need care: RE3 shares the three testbed systems with RE1/RE2. It is a different fault family (code-level faults), so it addresses W1 only in part. v4 was built for service-level resource faults, so low coverage on RE3 is expected.
- The scratch credential helper in /tmp/.rv on the local machine was deleted at stop.
RESUME START 2026-12-15T03:48:51Z hard limit 06:18Z

## RESUME session (start 2026-12-15T03:48:51Z, limit 06:18Z) - STOPPED at the limit
| Phase | Status | Result |
|---|---|---|
| Step 0 | DONE | commit 1cf7ce2c; both verifiers PASS; OPEN_FLAWS 50 (unhashed v4_live_arm_breakdown.py), ENVIRONMENT PYTHONPATH note |
| 2b v4.1 | DONE | 29 distinct configs; LOCO-CV utility 0.223 vs v4-refit reference 0.152 (dev, selection-biased); frozen in artifacts/v4_1 |
| 2b baselines | PARTIAL | 40 configs each BARO/MicroRCA/E-Diag but scored on subsets (109/98/27 of 645 dev cases); RCD, CIRCA 1 default; frozen as-is, deviation stated in PREREG |
| 2c | DONE | docs/PREREG_V4_FRESH.md committed, freeze checks PASS, tag prereg-v4-fresh |
| 2d fresh run | NOT DONE | time limit reached; no method was run on RE3 |
| 3a, 3b, 3c, 4a, 4b | NOT DONE (scripts for 3a/3b/4a written and tested on RE2 stand-in only) | README reframing, HANDOVER_CHECKLIST, RESULTS_FRESH not produced |
To continue: run the one-shot on RE3 (guarded by scripts/v4fresh_common.py::guard_fresh, env RIFT_V4_FRESH_UNLOCK=1) using scripts/v4_1_run.py --fresh and scripts/v4_1_baseline_run.py --fresh, then scripts/v4fresh_analyze.py.
FINAL STRETCH START 2026-12-15T06:41:46Z limit +75min
CUTOFF 2026-12-15T07:22:15Z: RCD/CIRCA killed, missing cases filled as NOT_COMPLETED_TIME_LIMIT
FINAL STRETCH 2026-12-15T07:29:17Z: fresh RE3 run done (v4, v4.1, V3-OBS, ALWAYS-ABSTAIN, BARO, MicroRCA, E-Diagnosis complete; RCD 83/90, CIRCA 59/90 completed, rest abstentions at time cutoff). P1/P2 FAILED, P3 supported. Tests 1211 passed/17 skipped/1 xfailed. Docs: RESULTS_FRESH, LAMBDA_NOTE, HANDOVER_CHECKLIST, README, CLAIMS addendum.
