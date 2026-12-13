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
GROUPS_PER_SYSTEM = 8          # of 25 groups per system -> 24 groups = 120 calib cases / 255 dev

RATIONALE = ("test = RCAEval RE2 (270 cases, 3 systems x 5 services x 6 fault types x 3 reps): a fresh, never-opened campaign (2024), "
 "loadable by the repo adapter via the simple_metrics.csv service-level view (RE2 shares OB/SS/TT testbeds with RE1 but different injections/runs). "
 "RE3 (code-level faults f1-f5, 90 cases) is kept as test_secondary_re3 (not adapter-loadable as-is: ts-route-service_f3_1 dir quirk). "
 "dev/calib = RE1 only (spent data), calib is a GROUP-level seeded subset of RE1 (8 of 25 groups per system; group = system+service+fault, all reps together), disjoint from dev. "
 "No group straddles dev/calib.")
views, extracted, out = sys.argv[1:4]
re1 = A.list_case_ids(f"{views}/RE1")
re2 = A.list_case_ids(f"{views}/RE2")
groups = {}   # group = system + root_service + fault_type (all repetitions together)
for cid in re1:
    sysm, svc, fault, _rep = A._parse_case_id(cid)
    groups.setdefault((sysm, svc, fault), []).append(cid)
by_sys = {}
for g in sorted(groups):
    by_sys.setdefault(g[0], []).append(g)
rng = np.random.default_rng(SEED)
calib = []
for sysm in sorted(by_sys):
    gs = by_sys[sysm]
    for i in rng.choice(len(gs), size=GROUPS_PER_SYSTEM, replace=False):
        calib += groups[gs[int(i)]]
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
  "calib_groups_per_system": GROUPS_PER_SYSTEM, "group": "system+root_service+fault_type", "stratify": "system",
  "id_format": "<suite>/<adapter case id: {system}_{service}_{fault}_{rep}> for RE1/RE2; RE3 ids are <suite-system>/<dir>/<rep>",
  "roles": {
    "dev": tag("RE1", dev), "calib": tag("RE1", calib),
    "test": tag("RE2", re2), "test_secondary_re3": sorted(re3),
  },
  "counts": {}, "rationale": RATIONALE,
}
m["counts"] = {k: len(v) for k, v in m["roles"].items()}
R = m["roles"]
assert not (set(R["dev"]) & set(R["calib"])) and not ((set(R["dev"]) | set(R["calib"])) & (set(R["test"]) | set(R["test_secondary_re3"])))
assert not (set(R["test"]) & set(R["test_secondary_re3"]))
grp = lambda i: A._parse_case_id(i.split("/",1)[1])[:3]
assert not ({grp(i) for i in R["dev"]} & {grp(i) for i in R["calib"]}), "group straddles dev/calib"
assert len(R["calib"]) == 120
assert len(m["roles"]["dev"]) + len(m["roles"]["calib"]) == 375 and len(re2) == 270
os.makedirs(os.path.dirname(out), exist_ok=True)
txt = json.dumps(m, indent=1, sort_keys=True) + "\n"
open(out, "w").write(txt)
open(out + ".sha256", "w").write(hashlib.sha256(txt.encode()).hexdigest() + "  " + os.path.basename(out) + "\n")
print(m["counts"])
