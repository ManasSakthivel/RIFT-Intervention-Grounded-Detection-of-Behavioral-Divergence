#!/usr/bin/env python3
"""A3: distinct configurations tried per method, from the append-only logs artifacts/v4/config_log.jsonl (v4), baseline_config_log.jsonl
(baselines) and live/config_log.jsonl (live-dev v4 tuning), plus artifacts/v4/baselines_frozen_config.json (n_configs_tried for methods whose
grid is not in the jsonl).  Dedupe: two rows are the same record when they are identical after dropping `ts` and `commit` (re-runs / duplicate
watcher jobs).  Distinct config = distinct config_id (v4) or (method, config_id) (baselines).  Reads logs only; nothing is re-run.
Writes artifacts/v4/analysis/test_extra/config_counts.csv (or $V4_OUT/analysis/test_extra/).   python scripts/v4_config_counts.py"""
import csv, json, os, sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from v4_common import ART
OUT = (Path(os.environ["V4_OUT"]) if os.environ.get("V4_OUT") else ART) / "analysis" / "test_extra"
OUT.mkdir(parents=True, exist_ok=True)


def rjl(p):
    return [json.loads(x) for x in open(p) if x.strip()]


def canon(r):
    return json.dumps({k: v for k, v in r.items() if k not in ("ts", "commit")}, sort_keys=True)


v4 = [r for r in rjl(ART / "config_log.jsonl") if "config_id" in r]
bl = [r for r in rjl(ART / "baseline_config_log.jsonl") if r.get("method")]
live = [r for r in rjl(ART / "live" / "config_log.jsonl") if "config_id" in r]
fz = json.load(open(ART / "baselines_frozen_config.json"))["methods"]
rows = []


def add(method, recs, key, src, note=""):
    rows.append({"method": method, "log_rows": len(recs), "distinct_records": len({canon(r) for r in recs}), "distinct_configs": len({key(r) for r in recs}), "source": src, "note": note})


add("v4 (dev/calib grid + ablation variants)", v4, lambda r: r["config_id"], "config_log.jsonl", "records include ablation variants (topology, prefilter, drift, robust FCI, abstain mode, weights, C, k)")
for m in ("baro", "microrca", "e_diagnosis", "rcd", "circa"):
    add(m, [r for r in bl if r["method"] == m], lambda r: (r["method"], r["config_id"]), "baseline_config_log.jsonl", "each config also got its own calib-fitted abstainer (C fixed at 1)")
for m, note in (("B0-EARLIEST-ABSTAIN", "C grid {3 values} for the abstainer on calib; not in the jsonl"), ("B0-EARLIEST", "no tuned parameter (theta fixed)"), ("B0-EARLIEST-TOPO", "no tuned parameter"),
                ("V3-OBS", "frozen V3 (tag v3-frozen), run at its defaults; V3 design history is outside this log")):
    n = fz[m].get("n_configs_tried", 0)
    rows.append({"method": m, "log_rows": 0, "distinct_records": n, "distinct_configs": n, "source": "baselines_frozen_config.json", "note": note})
add("v4 live-dev tuning (separate, live-dev only)", live, lambda r: r["config_id"], "live/config_log.jsonl", "tuned on 20 live-dev runs; not RE1/RE2")
with open(OUT / "config_counts.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
for r in rows:
    print(r)
