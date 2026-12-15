#!/usr/bin/env python3
"""Freeze RIFT v4.1: SHA-256 of the v4.1 code, runner, feature extractor, selection script, frozen config, calibration and every baseline config.

  python scripts/v4_1_freeze.py --write [--out PATH]   # writes artifacts/v4_1/freeze_hashes.json (lead only, after baseline configs are final)
  python scripts/v4_1_freeze.py --check [--file PATH]  # exit 1 and list mismatches if the tree differs from the frozen hashes
``compute()`` hashes src/rift/attribution_v4_1/*.py, scripts/v4_1_{run,extract_features,select}.py, artifacts/v4_1/{frozen_config,calibration}.json
and every file under artifacts/v4_1/baselines/**/*.json (globbed at call time).  ``verify(path)`` returns the list of mismatches.
The v4 files stay guarded by scripts/v4_freeze.py (artifacts/v4/freeze_hashes.json).
"""
from __future__ import annotations

import argparse, hashlib, json, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ART = REPO / "artifacts" / "v4_1"
FREEZE = ART / "freeze_hashes.json"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tracked_files() -> list:
    files = sorted((REPO / "src/rift/attribution_v4_1").glob("*.py"))
    files += [REPO / "scripts" / f for f in ("v4_1_run.py", "v4_1_extract_features.py", "v4_1_select.py")]
    files += [ART / "frozen_config.json", ART / "calibration.json"]
    files += sorted((ART / "baselines").glob("**/*.json"))
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        raise SystemExit(f"missing files to freeze: {missing}")
    return files


def compute() -> dict:
    return {str(f.resolve().relative_to(REPO)): sha256(f) for f in tracked_files()}


def verify(path=FREEZE) -> list:
    """Return list of mismatches (empty = the tree matches the frozen hashes)."""
    fz = json.load(open(path))["files"]
    cur = compute()
    return [f"{k}: frozen={fz.get(k)} now={cur.get(k)}" for k in sorted(set(cur) | set(fz)) if cur.get(k) != fz.get(k)]


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    ap.add_argument("--out", help="--write: output path (default artifacts/v4_1/freeze_hashes.json)")
    ap.add_argument("--file", help="--check: freeze file (default artifacts/v4_1/freeze_hashes.json)")
    a = ap.parse_args()
    if a.write:
        out = Path(a.out) if a.out else FREEZE
        fz = {"version": "v4.1", "files": compute()}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(fz, indent=1, sort_keys=True))
        print(f"wrote {out} ({len(fz['files'])} files)")
        bad = verify(out)
        if bad:
            raise SystemExit("self-verify failed:\n" + "\n".join(bad))
        print("self-verify OK")
    else:
        p = Path(a.file) if a.file else FREEZE
        if not p.exists():
            raise SystemExit(f"{p} does not exist (not frozen yet)")
        bad = verify(p)
        if bad:
            print("MISMATCH:\n" + "\n".join(bad))
            sys.exit(1)
        print("frozen files match")


if __name__ == "__main__":
    main()
