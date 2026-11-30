#!/usr/bin/env python3
"""External-evaluation freeze: SHA-256 of frozen V3 code, V3 configuration, and the modules V3 depends on.

    python3 scripts/external_freeze_hashes.py --write   # Phase 0 only: writes artifacts/external_rcaeval/freeze_hashes.json
    python3 scripts/external_freeze_hashes.py --check   # any later phase / verifier: exits 1 if anything differs

Directory hash = sha256 over the sorted lines "<relpath>\t<sha256(file bytes)>\n" (``__pycache__`` / ``*.pyc`` excluded).
The V3 *configuration* hash is the sha256 of the canonical JSON of every ``V3_CONFIGS`` entry plus the numeric constants V3
inherits from ``rift_v2`` and the EBD thresholds hard-coded in ``run_v3``.  Nothing here reads any dataset.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for _p in (str(REPO), str(REPO / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

OUT = REPO / "artifacts" / "external_rcaeval" / "freeze_hashes.json"
V3_DIR = "src/rift/attribution_v3"
DEPENDENCIES = [  # code V3 imports / calls (inheritance chain); frozen together with V3
    "src/rift/evaluation/rift_v2.py",
    "src/rift/ebd",
    "src/rift/fci",
    "src/rift/identifiability",
    "src/rift/cid",
    "src/rift/baselines/__init__.py",
    "requirements.txt",
]
# Thresholds that run_v3 passes as literals (theta_detect=3.0, theta_persist=2, max_gap_windows=1); recorded for the config hash.
RUN_V3_LITERALS = {"theta_detect": 3.0, "theta_persist": 2, "max_gap_windows": 1, "baseline_min_points": 8,
                   "baseline_min_services": 2, "baseline_cut_time": 100.0, "fci_max_variables": 15}


def sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sha_path(rel: str) -> str:
    p = REPO / rel
    if p.is_file():
        return sha_file(p)
    lines = []
    for f in sorted(p.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
            lines.append(f"{f.relative_to(p).as_posix()}\t{sha_file(f)}\n")
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def v3_config_hash() -> tuple:
    from src.rift.attribution_v3.rift_v3 import V3_CONFIGS
    from src.rift.evaluation import rift_v2 as v2
    payload = {
        "V3_CONFIGS": {k: dataclasses.asdict(v) for k, v in sorted(V3_CONFIGS.items())},
        "rift_v2_constants": {k: getattr(v2, k) for k in ("INCIDENT_START", "DELTA_T", "ED_PER_DO_S", "MAX_DO",
                                                          "CID_PERMUTATIONS", "CID_BOOTSTRAP", "ALPHA")},
        "run_v3_literals": RUN_V3_LITERALS,
    }
    blob = json.dumps(payload, sort_keys=True, default=list)
    return hashlib.sha256(blob.encode()).hexdigest(), payload


def compute() -> dict:
    cfg_hash, payload = v3_config_hash()
    return {"v3_dir": {V3_DIR: sha_path(V3_DIR)},
            "v3_config_sha256": cfg_hash, "v3_config_payload": payload,
            "dependencies": {d: sha_path(d) for d in DEPENDENCIES}}


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    a = ap.parse_args()
    cur = compute()
    if a.write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(cur, indent=2, sort_keys=True) + "\n")
        print(json.dumps({"v3_dir": cur["v3_dir"], "v3_config_sha256": cur["v3_config_sha256"]}, indent=2))
        return 0
    ref = json.loads(OUT.read_text())
    bad = []
    if cur["v3_dir"] != ref["v3_dir"]:
        bad.append("v3_dir")
    if cur["v3_config_sha256"] != ref["v3_config_sha256"]:
        bad.append("v3_config")
    for k, v in ref["dependencies"].items():
        if cur["dependencies"].get(k) != v:
            bad.append(k)
    print("FREEZE CHECK:", "PASS" if not bad else f"FAIL {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
