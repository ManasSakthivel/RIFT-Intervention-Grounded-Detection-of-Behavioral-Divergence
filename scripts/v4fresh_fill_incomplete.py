#!/usr/bin/env python3
"""After the fresh-run time cut-off: for every (method, case) with no per-case record write an ABSTENTION record with
error='NOT_COMPLETED_TIME_LIMIT' (counted as abstention; shown in the completion counts).  Metadata only from the case manifest.
usage: v4fresh_fill_incomplete.py <per_case_dir> <method> [<method> ...]   (writes <method> and <method>_cal)"""
import json, sys
from pathlib import Path
pc = Path(sys.argv[1]); man = json.load(open(Path(__file__).resolve().parents[1] / "artifacts/v4_fresh/case_manifest.json"))
meta = {c["id"]: c for c in man["cases"]}
for m in sys.argv[2:]:
    for lab in (m, m + "_cal"):
        d = pc / lab; d.mkdir(exist_ok=True); n = 0
        for cid in man["usable"]:
            f = d / f"{cid}.json"
            if f.exists(): continue
            c = meta[cid]
            f.write_text(json.dumps({"case_id": cid, "system": c["system"], "fault_type": c["fault_type"], "true_root": c["root"], "ranking": [],
                "predicted_root": None, "answered": False, "score": None, "runtime_s": None, "correct": False, "unsafe": False, "n_do": 0,
                "error": "NOT_COMPLETED_TIME_LIMIT", "method": lab, "crash": True}, indent=1, sort_keys=True)); n += 1
        print(lab, "filled", n)
