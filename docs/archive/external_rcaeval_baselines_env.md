# RCAEval baselines environment (BARO, CIRCA, E-Diagnosis)

Part of the pre-registered external evaluation (`docs/EXTERNAL_EVAL_PLAN.md` §3). Plumbing only; nothing here is tuned.

## Environment

| Item | Value |
|---|---|
| Location | `rift-eval/rcaeval-env` (outside the repo; never committed) |
| Python | 3.14.5 (`/opt/homebrew/bin/python3.14`, macOS arm64) — the RCAEval README default; installed cleanly, so 3.11 was not needed |
| RCAEval | **1.12.3**, git commit **`3c3e25f3f50a511beb777117b63ead4acb8fdf5a`** (`https://github.com/phamquiluan/RCAEval`, master, committed 2026-11-23), cloned to `rift-eval/rcaeval-src`, installed editable |
| Install command | `pip install -e "rcaeval-src[core]"` — the `core` extra is the `default` extra **minus torch** (torch is only needed by `causalrca`, `run`, `mscred`, `cmlp_pagerank`; none is a pre-registered comparator). `rcd`/`ntlr` extras not installed. |
| Reproduce | `bash scripts/external_rcaeval_env_setup.sh` (override with `RCAEVAL_SRC`, `RCAEVAL_ENV`, `RCAEVAL_PY_BASE`) |
| Use from RIFT env | `RCAEVAL_PYTHON=<path>/rcaeval-env/bin/python` (default: `rift-eval/rcaeval-env/bin/python`) |
| Note | `scikit-network` has no cp314 wheel on PyPI and is built from source (needs the Xcode command-line compiler) |

Resolved package versions (`pip freeze`, excluding the editable RCAEval):
numpy 2.5.5, pandas 3.1.1, scipy 1.18.1, scikit-learn 1.9.1, networkx 3.7, statsmodels 0.14.6, matplotlib 3.11.2,
causal-learn 0.1.4.8, tigramite 5.2.10.1, pingouin 0.7.0, scikit-network 0.33.5, tqdm 4.70.1, requests 2.34.2,
toml 0.10.2, pytest 9.2.0, python-dateutil 4.0.0, seaborn 0.13.2, xarray 2026.9.0, joblib 1.6.0, threadpoolctl 3.8.0,
momentchi2 0.1.8, patsy 1.0.3, pandas-flavor 0.8.1, tabulate 0.10.0, pillow 13.0.0, fonttools 4.69.1,
contourpy 1.4.0, cycler 0.12.1, kiwisolver 1.5.1, pyparsing 3.3.3, packaging 26.4, graphviz 0.21, pydot 4.0.1,
cloudpickle 3.1.3, six 1.17.0, tzdata 2026.6, certifi 2026.11.20, charset-normalizer 3.5.3, idna 3.20, urllib3 2.8.0,
iniconfig 2.3.1, pluggy 1.7.0, Pygments 2.21.0. **No torch.**

## How RCAEval invokes the three methods for RE1 (read from `main.py`, `RCAEval/e2e/*.py`, 1.12.3)

* `RCAEval.e2e.baro` — per-metric `RobustScaler` fitted on the pre-injection part, score = max robust z-score over the
  post-injection part; ranks = columns sorted by score (descending).
* `RCAEval.e2e.circa` — PC graph (`causallearn`, fisher-z, alpha 0.05, defaults) on the combined window, then CIRCA
  regression-based hypothesis testing (`rht`), descendant adjustment; **only nodes that are in the PC graph (have ≥ 1
  edge) are ranked**, so the ranking can be empty. Wrapped by `@rca`: on exception RCAEval returns the *unranked column
  order* and only prints a message on stderr (the worker reports that as an error → abstention, see below).
* `RCAEval.e2e.e_diagnosis` — vendored ε-Diagnosis (`RCAEval/e2e/epsilon_diagnosis.py`, PyRCA algorithm; `alpha` from
  env `E_ALPHA`, default **0.01**, `bootstrap_time=200`, `root_cause_top_k=3`): **returns at most 3 indicators and
  may return none** (an empty ranking = abstention in this evaluation). The bootstrap uses the global numpy RNG.

Common call (main.py `process()` with defaults; mirrored by `scripts/external_rcaeval_baseline_worker.py`):
read metrics → drop `time.1` → drop `*_latency-50` → ±inf→NaN → ffill → fillna(0) → normal = rows `time < inject_time`
(`tail(600)`), anomalous = rows `time >= inject_time` (`head(600)`) → rename `*_latency-90`→`*_latency` →
`func(data, inject_time, dataset="re1-<ob|ss|tt>", anomalies=None, dk_select_useful=False, sli=None, verbose=False, n_iter=<n cols>, args=Namespace)`;
`inject_time` is `int(first line of inject_time.txt)` (unix seconds), `time` is unix seconds, ranks are
`<service>_<metric>` strings. Only addition: `numpy.random.seed(7)`.
