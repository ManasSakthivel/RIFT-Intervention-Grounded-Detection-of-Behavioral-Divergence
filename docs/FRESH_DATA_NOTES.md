# Fresh-data notes (v4-fresh): RCAEval RE1 / RE2 / RE3 views

Neutral data description. No attribution method, baseline, EBD or any other scoring was run on RE3 data (loading, shape and column checks only).

## Source and integrity
Zenodo record 14590730 (RCAEval). Downloaded zips and md5 (all equal to the Zenodo checksums):

| zip | md5 |
|---|---|
| RE1-OB | 47cce26ed24140e8974e68f9db2a5e9c |
| RE1-SS | d2b15cbd3bb3cf6ec5f3cc65f7fac225 |
| RE1-TT | 48a26925ce47fd4bcfbedbae4f31475b |
| RE2-OB | b9e23f8842c404b396ffd2becff15de4 |
| RE2-SS | bd747a8fc7c5be00c613e13fbf9dd74b |
| RE2-TT | a7fbcd1ada406067dcc50771ae398408 |
| RE3-OB | 96947589084348f9d12cba370313458e |
| RE3-SS | 467964eddb2a4fef4d6486c4679e749b |
| RE3-TT | ae1eb5906fb4d13a16a6a5e58faaf30b |

The first RE3-OB download returned a Zenodo `504 Gateway Time-out` HTML page (160 bytes, wrong md5); it was re-downloaded once and then matched.

## Views (built by `scripts/v4fresh_build_views.py`)
Zips are extracted to `/root/testproj/data/extracted`; adapter-loadable views are copied to `/root/testproj/data/views/<RE>/<RE>-{OB,SS,TT}/<service>_<fault>/<rep>/{data.csv,inject_time.txt}`
(`src/rift/external/rcaeval_adapter.py` is unchanged; `time` = Unix seconds, `inject_time.txt` = Unix seconds, columns `<service>_<metric>`).

| suite | view `data.csv` is | cases |
|---|---|---|
| RE1 | dataset `data.csv` | 375 (manifest roles dev 255 + calib 120) |
| RE2 | dataset service-level `simple_metrics.csv` renamed | 270 (role test) |
| RE3 | dataset service-level `simple_metrics.csv` renamed | 90 (role test_secondary_re3) |

`scripts/v4fresh_validate_views.py ids|repro` checks that every manifest id resolves (manifest sha256 verified) and that frozen v4, run as in `scripts/v4_run_split.py` (not test mode), reproduces committed per-case rankings/scores on RE1 and RE2 views.
`data/views/hashes_RE1RE2.sha256.txt` holds the sha256 of every RE1/RE2 view `data.csv`; RE3 hashes are in `artifacts/v4_fresh/case_manifest.json`.

## RE3 layout and quirks
Per case directory: `inject_time.txt`, `metrics.csv` (container-level), `simple_metrics.csv` (service-level, columns `<service>_<metric>`), `logs.csv`, `metrics_postprocess.log`, plus `traces.csv` (OB 30/30, TT 30/30, SS 13/30), `metrics.png` (some cases) and `root_cause.txt` (8 SS cases; it contains a log line, not used - the root service is the directory prefix). `RE3-TT/.DS_Store` is a stray file. Sampling 1 Hz; OB/SS cases have 1441 rows, TT 1801; injection at row ~720 (OB/SS) / ~900 (TT), i.e. 600 s of data before and after injection exist for every case.

* Directory quirk: `RE3-TT/ts-route-service_f3_1` (reps 1-3) is a second run of the ts-route-service f3 fault (different injection time than `ts-route-service_f3` reps 1-3), not a rep directory. The adapter would parse it as service `ts-route-service_f3`, fault `1`. The view builder maps it to `ts-route-service_f3` reps 4-6 (source rep k -> 3+k). `source_id` in the case manifest keeps the original `RE3-TT/ts-route-service_f3_1/<k>` id used by `split_manifest.json`.
* Non-service-level fault taxonomy: faults are code changes (not resource/network), so the "service-level metric deviates" assumption of RE1/RE2 need not hold.
* Unequal group sizes: SS carts f1/f3/f4 and TT ts-auth-service f1-f3 have 4 reps, the rest 3; not every service x fault pair exists (e.g. OB f2 only on emailservice).
* `simple_metrics.csv` of ts-route-service_f3_1 cases has one more column (317) than the other TT cases (316).

### Fault mapping (RCAEval paper, arXiv 2412.17015 sec. 3.2 "Code-Level Faults")
f1 = Incorrect parameter values; f2 = Missing parameters; f3 = Missing function call; f4 = Incorrect return values; f5 = Missing exception handlers. (The RCAEval README only lists f1..f5; the mapping is from the paper's ordering F1..F5.) Fault ids f1..f5 are kept as the identifiers.

## RE3 usability (structural only)
Rule: loads; `time` and `inject_time` plausible Unix epochs; >= 100 rows in [inject-600, inject) and in [inject, inject+600]; root service (directory prefix) is a column prefix of `data.csv`; >= 1 metric column. See `artifacts/v4_fresh/case_manifest.json` (+ `.sha256`): every one of the 90 cases is listed with `usable`, `exclusion_reason`, `data_sha256`.

Result: **90 usable, 0 excluded** (>= 60 threshold met). Source ids match `split_manifest.json` role `test_secondary_re3` exactly.

### Clusters = system x fault type (cases per cluster; all usable)
| system | f1 | f2 | f3 | f4 | f5 | total |
|---|---|---|---|---|---|---|
| OB | 9 | 3 | 6 | 6 | 6 | 30 |
| SS | 10 | 3 | 10 | 7 | - | 30 |
| TT | 7 | 7 | 10 | 6 | - | 30 |

12 non-empty clusters, 3 to 10 cases each (OB f2 = 3, SS f2 = 3 are the smallest). Cases within a cluster are not independent (same root service/fault, repetitions; for ts-route-service f3 two separate runs).
