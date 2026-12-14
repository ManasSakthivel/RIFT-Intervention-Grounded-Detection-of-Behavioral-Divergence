#!/usr/bin/env python3
"""ONE bounded live-DEV tuning round for the live arms (<= 10 configs, logged in artifacts/v4/live/config_log.jsonl).
Data: the live_dev runs only (tag live_dev; seeds disjoint from the confirmatory seed, see artifacts/v4/live/seeds.json).
Selection: highest mean utility (lambda 2, kappa .05) of the INTERVENTIONAL arm B on live-dev among configs with null false-action rate <= 0.25
(ties: accuracy, then fewer probes).  Nothing here ever reads confirmatory data.
  v4_live_tune.py run <live_dev_dir>       evaluate all configs, append to config_log.jsonl
  v4_live_tune.py freeze <live_dev_dir>    write live_abstainer.json + frozen_live_config.json from the selected config
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from src.rift.attribution_v4 import abstain as AB  # noqa: E402
from src.rift.attribution_v4 import live_arms as LA  # noqa: E402
import v4_live_arms as VA  # noqa: E402

LIVE = os.path.join(ROOT, "artifacts", "v4", "live")
BASE_B = dict(LA.B_CFG)
# (id, abstainer, C, B overrides)
CONFIGS = [
    ("c01_frozenabs_B0", "frozen", None, {}),
    ("c02_frozenabs_z1.645", "frozen", None, {"z": 1.645}),
    ("c03_liveabs_C0.1_B0", "live", 0.1, {}),
    ("c04_liveabs_C1_B0", "live", 1.0, {}),
    ("c05_liveabs_C0.1_z1.645", "live", 0.1, {"z": 1.645}),
    ("c06_liveabs_C0.1_tx", "live", 0.1, {"outcome": "tx-packets-rate"}),
    ("c07_liveabs_C0.1_settle8", "live", 0.1, {"settle_s": 8.0}),
    ("c08_liveabs_C0.1_on16", "live", 0.1, {"on_max_s": 16.0}),
    ("c09_liveabs_C0.1_cpu", "live", 0.1, {"outcome": "cpu-usage-usec-rate"}),
    ("c10_liveabs_C0.1_z2.576", "live", 0.1, {"z": 2.576}),
]


def load_dev(d):
    rows = []
    for ln in open(os.path.join(d, "arms_scored.jsonl")):
        r = json.loads(ln)
        if "excluded" in r:
            continue
        rows.append(r)
    man = {r["run_id"]: r for r in json.load(open(os.path.join(d, "manifest.json")))["runs"]}
    out = []
    ab0 = LA.load_abstainer()
    for r in rows:
        m = man[r["run_id"]]
        df = LA.load_run(os.path.join(d, m["metrics_csv"]))
        a = LA.observational(df, ab0)
        out.append({"id": r["run_id"], "null": r["null"], "target": m["target"], "fault": m["fault"], "df": df, "a": a,
                    "probes": VA.probe_log(m)})
    return out


def top1_correct(x):
    return bool((not x["null"]) and x["a"]["ranking"] and x["a"]["ranking"][0] == x["target"])


def fit_abstainer(items, C):
    confs = [x["a"]["conf"] for x in items]
    ab, _, _ = AB.calibrate(confs, [top1_correct(x) for x in items], C=C)
    return ab


def apply_abstainer(a, ab):
    a = copy.deepcopy(a)
    a["answered"] = bool(a.get("conf") is not None and ab.decide(a["conf"]))
    a["predicted"] = a["ranking"][0] if (a["answered"] and a["ranking"]) else None
    return a


def evaluate(items, ab_kind, C, bover, loo=False):
    LA.B_CFG.clear()
    LA.B_CFG.update(BASE_B, **bover)
    ab0 = LA.load_abstainer()
    full = fit_abstainer(items, C) if ab_kind == "live" else ab0
    res = {"A_OBS": [], "B_INT": []}
    for i, x in enumerate(items):
        ab = (fit_abstainer([y for j, y in enumerate(items) if j != i], C) if (loo and ab_kind == "live") else full)
        a = apply_abstainer(x["a"], ab)
        b = LA.interventional(x["df"], a, x["probes"])
        for k, arm in (("A_OBS", a), ("B_INT", b)):
            res[k].append(LA.score_arm(arm, None if x["null"] else x["target"], x["null"]))
    out = {}
    for k, rs in res.items():
        tr = [r for r, x in zip(rs, items) if not x["null"]]
        nl = [r for r, x in zip(rs, items) if x["null"]]
        out[k] = {"accuracy": float(np.mean([r["correct"] for r in tr])), "coverage": float(np.mean([r["answered"] for r in tr])),
                  "false_action_null": float(np.mean([r["answered"] for r in nl])) if nl else None,
                  "unsafe": float(np.mean([r["unsafe"] for r in rs])), "utility": float(np.mean([r["utility"] for r in rs])),
                  "n_do": float(np.mean([r["n_do"] for r in rs]))}
    b_only = sum(1 for p, q in zip(res["A_OBS"], res["B_INT"]) if q["correct"] and not p["correct"])
    a_only = sum(1 for p, q in zip(res["A_OBS"], res["B_INT"]) if p["correct"] and not q["correct"])
    out["B_only_correct"], out["A_only_correct"] = b_only, a_only
    return out, full


def main(argv=None):
    cmd, d = sys.argv[1], sys.argv[2]
    items = load_dev(d)
    log = os.path.join(LIVE, "config_log.jsonl")
    results = []
    for cid, kind, C, bov in CONFIGS:
        r_in, ab = evaluate(items, kind, C, bov)
        r_loo, _ = evaluate(items, kind, C, bov, loo=True) if kind == "live" else (r_in, None)
        rec = {"config_id": cid, "abstainer": kind, "C": C, "B_overrides": bov, "n_dev_runs": len(items),
               "n_null": sum(x["null"] for x in items), "in_sample": r_in, "leave_one_out": r_loo,
               "selection_basis": "in_sample B_INT utility with null false-action <= 0.25; LOO reported for honesty"}
        results.append(rec)
    if cmd == "run":
        with open(log, "a") as f:
            for r in results:
                f.write(json.dumps(r) + "\n")
    ok = [r for r in results if (r["in_sample"]["B_INT"]["false_action_null"] or 0) <= 0.25]
    pool = ok or results
    best = sorted(pool, key=lambda r: (-r["in_sample"]["B_INT"]["utility"], -r["in_sample"]["B_INT"]["accuracy"],
                                      r["in_sample"]["B_INT"]["n_do"], r["config_id"]))[0]
    print(f"{'config':28s} {'A acc':>6s} {'A fa':>5s} {'A U':>6s} | {'B acc':>6s} {'B fa':>5s} {'B U':>6s} | LOO B U")
    for r in results:
        a, b = r["in_sample"]["A_OBS"], r["in_sample"]["B_INT"]
        print(f"{r['config_id']:28s} {a['accuracy']:6.2f} {a['false_action_null']:5.2f} {a['utility']:6.2f} | {b['accuracy']:6.2f} "
              f"{b['false_action_null']:5.2f} {b['utility']:6.2f} | {r['leave_one_out']['B_INT']['utility']:6.2f}")
    print("selected:", best["config_id"])
    if cmd == "freeze":
        cid = best["config_id"]
        _, kind, C, bov = next(c for c in CONFIGS if c[0] == cid)
        ab = fit_abstainer(items, C) if kind == "live" else LA.load_abstainer()
        if kind == "live":
            json.dump({"abstainer": ab.to_json(), "fit_on": "live_dev", "C": C, "n": len(items)}, open(LA.LIVE_ABSTAINER, "w"), indent=1)
        bcfg = dict(BASE_B, **bov)
        sys.path.insert(0, HERE)
        import v4_live_matrix as M
        frozen = {"selected_config": cid, "abstainer": kind, "abstainer_file": "artifacts/v4/live/live_abstainer.json" if kind == "live" else None,
                  "abstainer_threshold": ab.threshold, "abstainer_degenerate": ab.degenerate, "B_cfg": bcfg,
                  "dev_in_sample": best["in_sample"], "dev_leave_one_out": best["leave_one_out"],
                  "probe_latency_ms": LA.PROBE_LATENCY_MS, "K_probe": LA.K_PROBE, "arms_timing": M.ARMS_TIMING,
                  "fault_params": M.FAULT_PARAMS, "priomap_fix": "prio bands 4, priomap all 3 (unmatched egress -> undelayed default band)",
                  "confirmatory_matrix": {"seed": 4, "reps": 4, "null_frac": 0.125, "n_treated": 128, "n_null": 16,
                                          "config_hash": M.config_hash(4, 4, 0.125, {**M.TIMING, **M.ARMS_TIMING})},
                  "frozen_pipeline": LA.FROZEN_ID, "n_configs_tried": len(CONFIGS), "config_log": "artifacts/v4/live/config_log.jsonl"}
        frozen["sha256_live_arms"] = hashlib.sha256(open(os.path.join(ROOT, "src/rift/attribution_v4/live_arms.py"), "rb").read()).hexdigest()
        json.dump(frozen, open(os.path.join(LIVE, "frozen_live_config.json"), "w"), indent=1)
        print("frozen ->", os.path.join(LIVE, "frozen_live_config.json"))


if __name__ == "__main__":
    main()
