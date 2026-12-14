# Reproducibility note: test-suite counts (1189/17 vs 1191/15)

Two different pass/skip counts were seen for the full test suite during close-out: 1191 passed / 15 skipped, and 1189 passed / 17 skipped. This note records a fresh pair of runs and the cause of the difference.

## Runs (both on branch `v4`, commit `58bcdc21`)

Command (same virtual environment, CPython 3.9.25, pytest 8.4.2, the one recorded in `artifacts/v4/environment.json`):

`python -m pytest -q -rs -p no:cacheprovider --junitxml=<out>.xml`

| Checkout | Description | Result |
|---|---|---|
| Working repository | the development checkout, clean worktree, `v4` checked out | 1189 passed, 17 skipped, 1 xfailed, 17 warnings (292 s) |
| Fresh clone | `git clone` of the local repository, then `git checkout v4`, same environment | 1189 passed, 17 skipped, 1 xfailed, 17 warnings (295 s) |

The two checkouts agree exactly, including the skip list. A fresh clone therefore does not change the result.

## The 17 skips (identical in both checkouts)

| Count | Test | Reason |
|---|---|---|
| 1 | `tests/test_v4_fin.py:62` | `artifacts/v4/freeze_hashes.json` exists ("already frozen") |
| 1 | `tests/unit/test_v4_guards_analyze.py:69` | artifact tree already frozen |
| 1 | `tests/unit/test_rcaeval_adapter.py:194` | `data/external/rcaeval` absent |
| 5 | `tests/unit/test_rcaeval_adapter.py:203` | `data/external/rcaeval` absent |
| 5 | `tests/unit/test_rcaeval_adapter.py:226` | `data/external/rcaeval` absent |
| 4 | `tests/unit/test_rcaeval_baselines.py:223` | RCAEval worker interpreter not found at the configured path |

## Cause of the 2-test difference (inferred)

The 1191/15 figure has two fewer skips and two more passes. Exactly two tests skip because the repository is in the frozen state: `tests/test_v4_fin.py:62` and `tests/unit/test_v4_guards_analyze.py:69` (each skips when `freeze_hashes.json` / the frozen artifact tree is present). A run made before the freeze files existed, or in a checkout where they were absent, executes both and passes them, giving 1191 passed / 15 skipped; every run on the frozen v4 tree gives 1189 passed / 17 skipped. The remaining 15 skips (RCAEval data and worker interpreter) are environment-dependent and were skipped in both. This explanation is inferred from the skip conditions and the matching count of 2; the original 1191/15 run's log was not available to confirm it directly, and no run was made in an unfrozen state (that would require new test runs on frozen artifacts, which was out of scope).

The 1189/17 count is the one that corresponds to the final, frozen v4 tree and is the figure to report.
