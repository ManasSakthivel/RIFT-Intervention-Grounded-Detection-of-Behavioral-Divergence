#!/usr/bin/env python3
"""Throughput helper for the one-shot fresh run (NOT a rerun): process the fresh ids of a baseline in REVERSE order alongside the
forward-running scripts/v4_1_baseline_run.py, skipping ids whose output already exists.  Uses the same worker() (same code path)."""
import os, sys, json
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parent))
import v4_1_baseline_run as R
import v4fresh_common as F
method, jobs, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
F.guard_fresh()
ids = [str(x).split("/", 1)[-1].lower() for x in F.fresh_ids()][::-1]
todo = [c for c in ids if not (Path(out) / method / f"{c}.json").exists()]
with Pool(jobs) as pool:
    for k, (cid, err) in enumerate(pool.imap_unordered(R.worker, [(method, F.FRESH_VIEW, c, out) for c in todo]), 1):
        print(method, "shard", cid, err, flush=True)
