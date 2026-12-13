#!/usr/bin/env python3
"""V4 data split (written BEFORE any v4 tuning). See docs/V4_SPLIT.md.

dev   = RCAEval RE1 minus calib   (RE1 is spent/DEV data)
calib = seeded, stratified (system x fault_type) subset of RE1, disjoint from dev
test  = RCAEval RE2 (all 270 cases; fresh campaign, never used)   [test_secondary = RE3 (90), path ids]
Usage: v4_make_split.py <views_root> <extracted_root> <out_json>
"""
import hashlib, json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.rift.external import rcaeval_adapter as A

SEED = 20260401
CALIB_PER_STRATUM = 8          # of 25 RE1 cases per (system, fault_type) stratum -> 120 calib / 255 dev

RATIONALE = ("test = RCAEval RE2 (270 cases, 3 systems x 5 services x 6 fault types x 3 reps): a fresh, never-opened campaign (2024), "
 "loadable by the repo adapter via the simple_metrics.csv service-level view (RE2 shares OB/SS/TT testbeds with RE1 but different injections/runs). "
 "RE3 (code-level faults f1-f5, 90 cases) is kept as test_secondary_re3 (not adapter-loadable as-is: ts-route-service_f3_1 dir quirk). "
 "dev/calib = RE1 only (spent data), calib is a seeded stratified (system x fault_type) disjoint subset of RE1. "
 "Caveat: sibling repetitions of one service-fault pair can land in both dev and calib (case-level split as requested).")
views, extracted, out = sys.argv[1:4]
re1 = A.list_case_ids(f"{views}/RE1")
re2 = A.list_case_ids(f"{views}/RE2")
strata = {}
for cid in re1:
    sysm, _svc, fault, _rep = A._parse_case_id(cid)
    strata.setdefault((sysm, fault), []).append(cid)
rng = np.random.default_rng(SEED)
calib = []
for key in sorted(strata):
    ids = sorted(strata[key])
    pick = rng.choice(len(ids), size=CALIB_PER_STRATUM, replace=False)
    calib += [ids[int(i)] for i in pick]
calib_s = set(calib)
dev = [c for c in re1 if c not in calib_s]
re3 = []
for s in ("OB", "SS", "TT"):
    root = f"{extracted}/RE3-{s}/RE3-{s}"
    for sf in sorted(os.listdir(root)):
        if os.path.isdir(f"{root}/{sf}"):
            for rep in sorted(os.listdir(f"{root}/{sf}")):
                if rep.isdigit():
                    re3.append(f"RE3-{s}/{sf}/{rep}")
def tag(p, ids): return [f"{p}/{i}" for i in sorted(ids)]
m = {
  "version": 1, "seed": SEED, "generator": "scripts/v4_make_split.py",
  "calib_per_stratum": CALIB_PER_STRATUM, "stratify": "system x fault_type",
  "id_format": "<suite>/<adapter case id: {system}_{service}_{fault}_{rep}> for RE1/RE2; RE3 ids are <suite-system>/<dir>/<rep>",
  "roles": {
    "dev": tag("RE1", dev), "calib": tag("RE1", calib),
    "test": tag("RE2", re2), "test_secondary_re3": sorted(re3),
  },
  "counts": {}, "rationale": RATIONALE,
}
m["counts"] = {k: len(v) for k, v in m["roles"].items()}
assert not (set(m["roles"]["dev"]) & set(m["roles"]["calib"]))
assert len(m["roles"]["dev"]) + len(m["roles"]["calib"]) == 375 and len(re2) == 270
os.makedirs(os.path.dirname(out), exist_ok=True)
txt = json.dumps(m, indent=1, sort_keys=True) + "\n"
open(out, "w").write(txt)
open(out + ".sha256", "w").write(hashlib.sha256(txt.encode()).hexdigest() + "  " + os.path.basename(out) + "\n")
print(m["counts"])
