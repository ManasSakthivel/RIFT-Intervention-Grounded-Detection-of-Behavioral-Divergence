#!/usr/bin/env python
"""RCAEval baseline worker (BARO / CIRCA / E-Diagnosis) for the RIFT external evaluation.

Runs INSIDE the isolated RCAEval environment (see scripts/external_rcaeval_env_setup.sh).
Standard library + pandas + numpy + RCAEval only; it must NOT import anything from src/rift.

    python external_rcaeval_baseline_worker.py --method {baro,circa,e_diagnosis} \
        --slice-csv X.csv --meta-json X.json

``X.csv``  raw-resolution window [inject-600 s, inject+600 s]; columns: ``time`` (unix s) + metric columns.
``X.json`` {case_id, inject_time, services:[...], columns:[...]} (optional: "dataset").

Prints exactly ONE JSON line on stdout:
    {"method", "ranks": [top-20 indicators], "runtime_s", "error"}
``error`` is None on success; any exception -> error string and ranks == [].

The call reproduces RCAEval's own ``main.py`` for RE1 at the DEFAULT parameters (no tuning):
  * read metrics; drop ``time.1`` (repeated header); drop ``*_latency-50``;
  * replace +-inf by NaN, ffill, fillna(0);
  * normal part = rows with time <  inject_time (tail 600 rows), anomalous part = rows with time >= inject_time
    (head 600 rows)  [main.py: ``args.length * 60 // 2`` with default length 20];
  * rename ``*_latency-90`` -> ``*_latency``;
  * ``func(data, inject_time, dataset=<re1-*>, anomalies=None, dk_select_useful=False, sli=None,
    verbose=False, n_iter=<n columns - 1>, args=Namespace)``; ranks are the returned ``out["ranks"]``
    (``<service>_<metric>`` strings).
The only addition is ``numpy.random.seed(7)`` (E-Diagnosis' bootstrap and CIRCA's unused ``sli`` draw use the
global numpy RNG; RCAEval does not seed) so that a run is reproducible.
RCAEval's ``@rca`` wrapper turns a CIRCA exception into the unranked column order and only prints a message on
stderr; the worker detects that message and reports it as an ERROR (plan §8: exception -> abstention) instead of
passing a meaningless column-order "ranking" on as an answer.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import time

TOP_K = 20
SEED = 7


def _emit(method: str, ranks, runtime_s: float, error) -> None:
    sys.__stdout__.write(
        json.dumps({"method": method, "ranks": list(ranks), "runtime_s": round(float(runtime_s), 3), "error": error}) + "\n"
    )
    sys.__stdout__.flush()


def _dataset_name(meta: dict) -> str:
    ds = meta.get("dataset")
    if ds:
        return str(ds)
    head = str(meta.get("case_id", "")).lower().replace("-", "_").split("_")[0]
    return {"ob": "re1-ob", "ss": "re1-ss", "tt": "re1-tt"}.get(head, "re1-ob")


def _prepare(slice_csv: str, inject_time: int):
    """Mirror of RCAEval main.py::process() input preparation (RE1)."""
    import numpy as np
    import pandas as pd

    data = pd.read_csv(slice_csv)
    if "time.1" in data:
        data = data.drop(columns=["time.1"])
    data = data.loc[:, ~data.columns.str.endswith("_latency-50")]
    data = data.replace([np.inf, -np.inf], np.nan)
    data = data.ffill()
    data = data.fillna(0)

    n = 20 * 60 // 2  # main.py default --length 20
    normal_df = data[data["time"] < inject_time].tail(n)
    anomal_df = data[data["time"] >= inject_time].head(n)
    data = pd.concat([normal_df, anomal_df], ignore_index=True)
    num_node = len(data.columns) - 1
    data = data.rename(
        columns={c: c.replace("_latency-90", "_latency") for c in data.columns if c.endswith("_latency-90")}
    )
    return data, num_node


def run(method: str, slice_csv: str, meta_json: str):
    import argparse as _ap
    import os

    import numpy as np

    with open(meta_json) as f:
        meta = json.load(f)
    inject_time = int(meta["inject_time"])
    dataset = _dataset_name(meta)

    data, num_node = _prepare(slice_csv, inject_time)
    if not (data["time"] < inject_time).any() or not (data["time"] >= inject_time).any():
        raise ValueError("slice has no rows on one side of inject_time")

    import RCAEval.e2e as e2e

    func = getattr(e2e, method, None)
    if func is None:
        raise RuntimeError(f"RCAEval.e2e has no method {method!r}")

    run_args = _ap.Namespace(root_path=os.getcwd(), data_path=slice_csv)
    np.random.seed(SEED)

    err_buf = io.StringIO()
    with contextlib.redirect_stdout(sys.stderr), contextlib.redirect_stderr(err_buf):
        out = func(
            data,
            inject_time,
            dataset=dataset,
            anomalies=None,
            dk_select_useful=False,
            sli=None,
            verbose=False,
            n_iter=num_node,
            args=run_args,
        )
    captured = err_buf.getvalue()
    if f"{method} failed (" in captured:  # RCAEval @rca fallback -> unranked column order
        line = [l for l in captured.splitlines() if f"{method} failed (" in l][0]
        raise RuntimeError("RCAEval internal failure fallback: " + line[:300])
    ranks = [str(r) for r in (out.get("ranks") or [])]
    return ranks[:TOP_K]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--method", required=True, choices=["baro", "circa", "e_diagnosis"])
    ap.add_argument("--slice-csv", required=True)
    ap.add_argument("--meta-json", required=True)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        _emit("unknown", [], 0.0, "bad command-line arguments")
        return 0
    t0 = time.time()
    try:
        ranks = run(a.method, a.slice_csv, a.meta_json)
        _emit(a.method, ranks, time.time() - t0, None)
    except BaseException as exc:  # never crash with a traceback on stdout
        _emit(a.method, [], time.time() - t0, f"{type(exc).__name__}: {str(exc)[:500]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
