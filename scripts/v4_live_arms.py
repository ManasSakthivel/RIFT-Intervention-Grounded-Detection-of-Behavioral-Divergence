#!/usr/bin/env python3
"""Diagnosis arms on live runs (H-C).  Subcommands:

  costs     build artifacts/v4/costs/measured_costs.json from run manifests (pilot / memcheck / smoke / confirmatory dirs):
            per-run cost artifacts -> costs.build_cost_table (type, service) means.
              fault runs  : intervention_type LATENCY/PACKET_LOSS/RESOURCE as gate() uses them; slo delta = median end-to-end
                            probe latency (fault - pre); duration = t_fault_off - t_fault_on; rollback_s = first post row - t_fault_off;
                            unsafe_events = safety-aborted run.   (NOTE: the pilot faults are 200 ms / 20 % loss, i.e. a
                            conservative upper bound of the cost of a 50 ms probe.)
              arms probes : LATENCY at the probed service from the probe log: slo delta = median probe latency (on - base),
                            duration = t_off - t_on, rollback_s as measured, unsafe = SLO breach / abort.
  diagnose  run all arms on every run of a run directory (label-free), write arms_raw.jsonl (diagnoses only) and
            arms_scored.jsonl (labels from the manifest join in only here).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
from src.rift.attribution_v4 import costs as COSTS  # noqa: E402
from src.rift.attribution_v4 import live_arms as LA  # noqa: E402

GATE_TYPE = {"latency": "LATENCY", "loss": "PACKET_LOSS", "cpu": "RESOURCE", "memory": "RESOURCE"}
PROBE_KEYS = ("service", "control", "ran", "aborted", "rollback_failed")      # whitelist: nothing about the fault leaks


def _med(df, phase_sel):
    p = df[(df["service"] == "_probe") & phase_sel(df["phase"])]["probe_ms"].astype(float)
    return float(np.median(p)) if len(p) else 0.0


def cost_runs(run_dir: str):
    man = json.load(open(os.path.join(run_dir, "manifest.json")))
    out = []
    for r in man["runs"]:
        if not r.get("metrics_csv") or r["status"] not in ("done", "safety_aborted"):
            continue
        df = LA.load_run(os.path.join(run_dir, r["metrics_csv"]))
        if r["arm"] == "treated" and "t_fault_off" in r and "t_fault_on" in r:
            post = df[df["phase"] == "post"]["t"]
            rb = max(0.0, float(post.min()) - r["t_fault_off"]) if len(post) else 0.0
            out.append({"intervention_type": GATE_TYPE[r["fault"]], "service": r["target"],
                        "slo_latency_delta_ms": _med(df, lambda p: p == "fault") - _med(df, lambda p: p == "pre"),
                        "duration_s": r["t_fault_off"] - r["t_fault_on"] if not r.get("probes") else r["fault_s"],
                        "rollback_s": rb, "unsafe_events": int(r["status"] == "safety_aborted"), "run": f"{run_dir}:{r['run_id']}"})
        thr = LA.slo_threshold(df) if r.get("probes") else None
        for p in r.get("probes", []):
            if not p.get("ran"):
                continue
            x = p["service"]
            br = LA.probe_breaches(df, x, thr)
            out.append({"intervention_type": "LATENCY", "service": x,
                        "slo_latency_delta_ms": _med(df, lambda ph, x=x: ph == f"probe:{x}:on") - _med(df, lambda ph, x=x: ph == f"probe:{x}:base"),
                        "duration_s": p["t_off"] - p["t_on"] - p["rollback_s"], "rollback_s": p["rollback_s"],
                        "unsafe_events": int(br["unsafe"] or p.get("aborted", False)), "run": f"{run_dir}:{r['run_id']}:probe"})
    return out


def cmd_costs(a):
    allr = []
    for d in a.runs:
        allr += cost_runs(d)
    tmp = a.out + ".runs.json"
    json.dump(allr, open(tmp, "w"), indent=1)
    t = COSTS.build_cost_table([tmp])
    t["source_runs"] = a.runs
    t["note"] = ("fault-run entries (200 ms / 20 % loss / cpu / memory) are upper-bound proxies for the cost of the 50 ms probe; "
                 "LATENCY entries from arms probes are the direct measurements")
    json.dump(t, open(a.out, "w"), indent=1)
    os.remove(tmp)
    print(f"{len(allr)} measurements -> {len(t['entries'])} entries -> {a.out}")


def probe_log(r):
    return [{k: p.get(k) for k in PROBE_KEYS} for p in r.get("probes", [])]


def cmd_diagnose(a):
    man = json.load(open(os.path.join(a.dir, "manifest.json")))
    fz = os.path.join(ROOT, "artifacts", "v4", "live", "frozen_live_config.json")
    if os.path.exists(fz) and not a.rcaeval_abstainer:      # frozen live config: live abstainer + tuned arm-B evidence config
        cfg = json.load(open(fz))
        LA.B_CFG.update(cfg["B_cfg"])
        ab = LA.load_abstainer(live=cfg["abstainer"] == "live")
    else:
        ab = LA.load_abstainer()
    raw, scored = [], []
    for r in man["runs"]:
        if not r.get("metrics_csv") or r["status"] not in ("done", "safety_aborted"):
            scored.append({"run_id": r["run_id"], "excluded": r["status"], "fault": r["fault"], "target": r["target"]})
            continue
        arms = LA.diagnose(os.path.join(a.dir, r["metrics_csv"]), probe_log(r), ab, with_baro=not a.no_baro)
        raw.append({"run_id": r["run_id"], "arms": arms})
        is_null = r["arm"] == "null"
        row = {"run_id": r["run_id"], "fault": r["fault"], "target": None if is_null else r["target"], "null": is_null,
               "smoke": bool(r.get("smoke") or man["meta"].get("smoke")), "status": r["status"], "cell": f"{r['fault']}:{r['target']}",
               "arms": {k: LA.score_arm(v, None if is_null else r["target"], is_null) for k, v in arms.items()},
               "probes": r.get("probes", []), "t_run_s": r.get("t_end", 0) - r.get("t_start", 0)}
        scored.append(row)
    with open(os.path.join(a.dir, "arms_raw.jsonl"), "w") as f:
        for x in raw:
            f.write(json.dumps(x, default=str) + "\n")
    with open(os.path.join(a.dir, "arms_scored.jsonl"), "w") as f:
        for x in scored:
            f.write(json.dumps(x, default=str) + "\n")
    print(f"{len(raw)} runs diagnosed -> {a.dir}/arms_raw.jsonl, arms_scored.jsonl")


def main(argv=None):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("costs")
    c.add_argument("runs", nargs="+")
    c.add_argument("--out", default=os.path.join(ROOT, "artifacts", "v4", "costs", "measured_costs.json"))
    c.set_defaults(fn=cmd_costs)
    d = sp.add_parser("diagnose")
    d.add_argument("dir")
    d.add_argument("--no-baro", action="store_true")
    d.add_argument("--rcaeval-abstainer", action="store_true", help="ignore frozen_live_config.json (use the RCAEval-calibrated abstainer)")
    d.set_defaults(fn=cmd_diagnose)
    a = ap.parse_args(argv)
    a.fn(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
