#!/usr/bin/env python3
"""Derive frozen-v4 per-case records for the fresh run from the v4.1 runner output.
The v4.1 runner executes the frozen v4 pipeline (extract_features -> rank) and records the underlying frozen v4 abstainer decision
(v4_answered, v4_score).  v4 records = same ranking, answered=v4_answered, score=v4_score (identical computation, no second run)."""
import json, sys
from pathlib import Path
root = Path(sys.argv[1]); src = root / "v4_1"; dst = root / "v4"; dst.mkdir(exist_ok=True)
n = 0
for f in sorted(src.glob("*.json")):
    if f.name.endswith("summary.json"): continue
    r = json.load(open(f)); ans = bool(r.get("v4_answered")) and not r.get("error") and bool(r.get("ranking"))
    pred = r["ranking"][0] if ans else None
    o = dict(r); o.update(method="V4", answered=ans, predicted_root=pred, score=r.get("v4_score"),
                          correct=bool(ans and pred == r["true_root"]), unsafe=bool(ans and pred != r["true_root"]))
    (dst / f.name).write_text(json.dumps(o, indent=1, sort_keys=True)); n += 1
print("derived", n)
