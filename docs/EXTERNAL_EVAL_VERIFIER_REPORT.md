# External Evaluation — Independent Verifier Report (Subagent D)

Verifier worked in a fresh clone of branch `external-eval/rcaeval-re1` at commit `5bc4530` and had no knowledge of Phases 1–2. Recomputation script: `scripts/external_rcaeval_verifier_check4.py`. Results doc was not changed by the verifier.

# Verifier report (Subagent D) — external eval of frozen RIFT V3 on RCAEval RE1

Clone: `/Users/manassakthivel/Desktop/RIFT-FINAL/rift-eval/verify`, branch `external-eval/rcaeval-re1`, HEAD `5bc45300e01a0f6d00bda0f23af263f137dbd35a`.
No tracked file modified (`git status --short` empty after all runs); nothing pushed; RCAEval dataset never downloaded or opened.
Independent script: `/Users/manassakthivel/Desktop/RIFT-FINAL/rift-eval/verifier_check4.py` (does not import repo analysis code).

| # | Check | Result |
|---|---|---|
| 1 | Plan commit precedes data-touching commits; tag; Amendment 1 before per_case | **PASS** |
| 2 | V3 hashes unchanged since tag | **PASS** |
| 3 | Smoke IDs excluded; 370 files x 8 methods | **PASS** |
| 4 | Every number in RESULTS doc recomputes | **PASS** (all within 0.001; CIs reproduced to 3 decimals) |
| 5 | No dataset files committed | **PASS** |
| 6 | No force-push / history rewrite; origin/main untouched | **PASS** (with caveat on what can be verified, see below) |

## 1. Ordering (PASS)
`git log --diff-filter=A` first-add commits (author dates, IST):

| File | First-add commit | Date |
|---|---|---|
| docs/EXTERNAL_EVAL_PLAN.md | `82444bb` Phase 0 | 2026-11-30 10:14:05 |
| src/rift/external/rcaeval_adapter.py | `770cbd3` | 10:50:24 |
| artifacts/external_rcaeval/smoke_ids.json | `770cbd3` | 10:50:24 |
| docs/EXTERNAL_EVAL_PLAN_AMENDMENTS.md (Amendment 1) | `a4e5214` | 11:48:00 |
| artifacts/external_rcaeval/smoke_per_case/ | `715b92a` | 12:04:26 |
| artifacts/external_rcaeval/per_case/ | `a4b4ed7` | 15:06:14 |

- `git merge-base --is-ancestor 82444bb X` is true for X = `a4e5214`, `770cbd3`, `a4b4ed7`. So the plan commit is an ancestor of every data-touching commit.
- `git merge-base --is-ancestor a4e5214 a4b4ed7` is true, so Amendment 1 precedes the first per_case file. It also precedes the first smoke_per_case commit.
- The tag `v3-frozen-external` is an annotated tag object (`f30aecf607a0d0c49947eb3cba4b518b7cb877b5`). `git rev-parse 'v3-frozen-external^{commit}'` gives `82444bbef762225fa74c1d867c7710e4eb3a2ce9`, which is the plan commit. The same value appears as `refs/tags/v3-frozen-external^{}` on origin.
- Limit: commit dates are author-supplied metadata. Only topological ancestry is cryptographically meaningful, and ancestry confirms the order.
- Note: the plan's Phase-0 commit and the tag are the same commit. docs/EXTERNAL_EVAL_PLAN.md, scripts/external_freeze_hashes.py and freeze_hashes.json are unchanged tag to HEAD (`git diff v3-frozen-external HEAD --stat` on them is empty).

## 2. Freeze (PASS)
- `PYTHONPATH=src:. venv/bin/python scripts/external_freeze_hashes.py --check` printed `FREEZE CHECK: PASS`.
- `git diff v3-frozen-external HEAD --stat -- src/rift/attribution_v3` has empty output.
- The same diff over all frozen paths is also empty. Those paths are `src/rift/attribution_v3 src/rift/ebd src/rift/fci src/rift/identifiability src/rift/cid src/rift/baselines/__init__.py src/rift/evaluation/rift_v2.py requirements.txt`. It is also empty against base `c23d76f`.
- V3_CONFIGS lives in `src/rift/attribution_v3/rift_v3.py:61`, inside the frozen directory. The config and constants are also covered by `src/rift/evaluation/rift_v2.py`.
- Git tree hashes of attribution_v3, ebd, fci, identifiability and cid are identical at the tag, at HEAD and at c23d76f. For example, attribution_v3 is `e16a4b645a7a2206e59168c67c8bd4c3235adcf6`.
- `freeze_hashes.json` records `v3_dir` = `f717b153…bda0213` and `v3_config_sha256` = `e21cbd1c…9f69f7e`. Both match the values in plan §0.
- Tag to HEAD changes outside artifacts per_case and smoke_per_case are only these:
  - `.gitignore`
  - docs: new EXTERNAL_EVAL_* and baselines env docs; modified `docs/recovery/SPRINT7_FINAL_CLAIMS_LEDGER.md`
  - new scripts/external_rcaeval_*
  - new `src/rift/external/*`
  - new tests
- Observation: `run_v3`'s literals (theta_detect, etc.) are hashed through the source directory hash. `RUN_V3_LITERALS` in the hash script is a hand-copied constant dict and is not read from `run_v3`. Source immutability is covered by the directory hash and the empty diff.

## 3. Smoke exclusion (PASS)
- `smoke_ids.json` ids: `ss_user_delay_3`, `tt_ts-auth-service_delay_1`, `tt_ts-travel-service_cpu_1`, `ss_payment_loss_2`, `tt_ts-train-service_disk_1`.
- None appears as a file name or `case_id` in any per_case file (script reports `problems: []`; file name equals case_id and method equals directory in all 2960 files).
- Files per method directory: ALWAYS-ABSTAIN, B0-EARLIEST, BARO, CIRCA, E-DIAGNOSIS, V3-OBS, V3-OBS-STRICT, V3-OBS-TOP15 each have **370**. 8 directories. The case set is identical across all methods.
- Extra check: the sorted union of the 370 per_case ids and the 5 smoke ids has 375 entries. `np.random.default_rng(7).choice(375, 5, replace=False)` on that sorted list reproduces exactly the 5 listed smoke ids, in the listed order. This matches the plan §9 rule.
- Per-system counts are OB 125, SS 123, TT 122.

## 4. Recomputation (PASS)
- Utility definition follows plan §6: U = C − λS − κ·n_do per case. U = +1 if answered and correct, −2 if answered and wrong, 0 if abstained, minus 0.05·n_do. I recomputed correct/unsafe from `predicted_root == true_root` rather than the stored flags. All stored flags agree.
- n_do = 0 on every record.

| method | coverage | prec(ans) | AC@1 | unsafe rate | errors | mean U | doc value |
|---|---|---|---|---|---|---|---|
| V3-OBS | 115/370=0.3108 | 71/115=0.6174 | 0.1919 | 44/370=0.1189 | 0 | −0.0459 | 0.311 / 0.617 / 0.192 / 0.119 / −0.046 ✓ |
| V3-OBS-STRICT | 0 | n/a | 0 | 0 | 0 | 0.000 | ✓ |
| V3-OBS-TOP15 | 295/370=0.7973 | 122/295=0.4136 | 0.3297 | 0.4676 | 0 | −0.6054 | 0.797 / 0.414 / 0.330 / 0.468 / −0.605 ✓ |
| ALWAYS-ABSTAIN | 0 | n/a | 0 | 0 | 0 | 0 | ✓ |
| B0-EARLIEST | 1.0 | 95/370=0.2568 | 0.2568 | 0.7432 | 0 | −1.2297 | ✓ (−1.230) |
| BARO | 1.0 | 130/370=0.3514 | 0.3514 | 0.6486 | 0 | −0.9459 | ✓ |
| CIRCA | 125/370=0.3378 | 85/125=0.680 | 0.2297 | 0.1081 | 245 | +0.0135 | ✓ (+0.014) |
| E-DIAGNOSIS | 1.0 | 4/370=0.0108 | 0.0108 | 0.9892 | 0 | −1.9676 | ✓ (−1.968) |

- Per-system table (§3 of doc) recomputed and matches:
  - OB V3-OBS cov 0.920, prec 0.617, U −0.136
  - SS and TT V3-OBS cov 0
  - TOP15 SS 0.919 / 0.354 / −0.862
  - TOP15 TT 0.549 / 0.164 / −0.828
  - B0 −0.440 / −1.341 / −1.926
  - BARO +0.208 / −1.415 / −1.656
  - CIRCA OB cov 1.0, U +0.040
- Abstention reasons:
  - V3-OBS: answered 115 (`REACHED_INTERVENTION_REQUEST`, all OB), `SubgraphTooLargeError` 245 (SS 123, TT 122), `GRAPH_DISCOVERY_FAILURE:ValueError` 2 (OB), `NOT_IDENTIFIABLE` 8 (OB). Abstained total is 255. ✓
  - V3-OBS-STRICT: `REACHED_INTERVENTION_REQUEST_REFUSED` 115, other reasons identical to V3-OBS. Answered 0. ✓
  - TOP15: answered 295, `GRAPH_DISCOVERY_FAILURE:ValueError` 60 (TT 50, SS 8, OB 2), `NOT_IDENTIFIABLE` 15. ✓
- TOP15 `true_root_in_passed=false` = **11** (all TT; 11/370 = 3.0 %, 11/245 cases with >15 services = 4.5 %, 11/122 TT = 9.0 %). SS and OB have 0. ✓
- CIRCA errors: 245 (SS 123 + TT 122; 0 on OB). The error text contains `ValueError: Data correlation matrix is singular. Cannot run fisherz test` wrapped in "RCAEval internal failure fallback … returning the unranked column order". Scored as abstention. Consistent with doc §5.
- Cluster bootstrap with my own implementation (15 clusters system×fault_type; `default_rng(7).integers(0,15,(4000,15))`; ratio estimator; percentile 95 % CI):
  - ΔU V3-OBS − ALWAYS-ABSTAIN = **−0.046 [−0.242, +0.125]**. Same as the doc. The CI is reproduced exactly to 3 decimals.
  - Other paired ΔU values vs the doc:
    - B0 +1.184 [+0.794, +1.546]
    - BARO +0.900 [+0.405, +1.334]
    - CIRCA −0.059 [−0.247, +0.082]
    - E-DIAG +1.922 [+1.717, +2.105]
    - STRICT −0.046 [−0.242, +0.125]
    - TOP15 +0.559 [+0.295, +0.838]
    - All match the doc.
  - Per-method U CIs match the doc table: TOP15 [−0.910, −0.280]; B0 [−1.568, −0.871]; BARO [−1.379, −0.432]; CIRCA [−0.189, +0.177]; E-DIAG [−2.000, −1.912].
  - AC@1 CIs match: V3-OBS [0.047, 0.352]; TOP15 [0.209, 0.460]; and so on.
  - The λ-grid ΔU row and CI lower bounds match doc §2:
    - ΔU: +0.162, +0.132, +0.073, +0.014, −0.046, −0.165, −0.284, −0.403
    - lower bounds: +0.038, +0.008, −0.041, −0.137, −0.242, −0.474, −0.696, −0.922
- Also ran the repo script: `PYTHONPATH=src:. python scripts/external_rcaeval_analyze.py --expected-cases 370 --out-dir /tmp/verD_out` printed verdict `NOT MET (inconclusive)`. `summary.json`, `summary.md` and `grid.json` are byte-identical (`cmp`) to the committed files. The `--out-dir` option kept tracked files untouched.
- The primary verdict (CI contains 0, so NOT MET / inconclusive) is stated in the first paragraph of the doc, as the plan requires.

## 5. No dataset files committed (PASS)
- `git ls-files | grep -Ei 'data\.csv|inject_time|data/external|\.parquet|\.zip|\.tar|\.gz|RE1|RE2|RE3'` returned nothing. `git ls-files data` is empty, and no tracked path starts with `data/`.
- `.gitignore` has `data/external/`.
- Tracked files under artifacts/external_rcaeval: 2961 files. Total content is 1,205,357 bytes (about 1.15 MiB). per_case is 997,805 bytes. Non-JSON files there are only `run_log.md` and `summary.md`. Each per_case file is about 0.3 KB.
- The largest tracked files in the repo are pre-existing sprint artifacts (≤ 3.4 MB, JSON).
- One mention to note: `smoke_ids.json` contains a `raw_paths` field with local dataset-relative strings such as `data/RE1/RE1-SS/user_delay/3`. These are path strings only, not data.
- All per_case JSON files hold numeric/metadata records only (case_id, predicted_root, etc.).

## 6. History (PASS)
- `git ls-remote origin`:
  - `refs/heads/main` = `c23d76f9f7a5…` (base commit)
  - `refs/heads/external-eval/rcaeval-re1` = `5bc45300e01a…` (HEAD)
  - `refs/tags/v3-frozen-external^{}` = `82444bbe…`
- `git merge-base --is-ancestor origin/main HEAD` is true. `git merge-base c23d76f HEAD` = `c23d76f`, and base is an ancestor of HEAD.
- origin/main equals the base commit, so it is not ahead and has no branch commits; it was not modified.
- origin/external-eval/rcaeval-re1 equals HEAD and is an ancestor of HEAD.
- `git log --first-parent c23d76f..HEAD` gives 9 commits in a single chain: 82444bb, 24c4da9, a4e5214, ea7d558 (merge), e03c89f (merge), 715b92a, a4b4ed7, c5b0ef5, 5bc4530.
- The only merges are `ea7d558` and `e03c89f`. These are local merges of the subagent worktrees (`9c79795` and `0d0d267`) into the branch. There are no rewritten or rebased commits visible.
- `git fsck --no-dangling` is clean.
- Caveats:
  - A fresh clone has no reflog, so I cannot prove that no force-push ever occurred on the remote branch. The present state is consistent with a linear, non-rewritten history: the tag object, the plan commit and the ancestry all line up.
  - The doc (§7 D2) says the user asked for a merge. origin/main is still at `c23d76f` and has not been merged. The doc says it was "interpreted as a normal `gh pr merge`; no force-push". Whether any PR exists was not checked (no GitHub PR API call). `refs/pull/*` on origin only lists PRs 1 to 3 (older sprint PRs).

## Discrepancies / observations (none affect the PASS verdicts)
1. `docs/EXTERNAL_EVAL_RESULTS.md` §8 links to `EXTERNAL_EVAL_VERIFIER_REPORT.md`, which does not exist in the clone (a placeholder for this verification).
2. Plan §3 said RCAEval baselines always answer. Amendment 1.4 corrected this (CIRCA/E-Diag may be empty); in practice CIRCA abstains on all SS/TT cases via error, as disclosed.
3. The plan's "1024 passed, 1 failed" test baseline was not re-run. This verification was limited to the six requested items.
4. Per-case `runtime_s` and run timing (6357 s) were not independently verifiable.
