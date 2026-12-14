#!/usr/bin/env python3
"""Freeze RIFT v4: SHA-256 of code, topology JSONs, chosen config, calibration artifact, split manifest + pinned environment.

  python scripts/v4_freeze.py --config artifacts/v4/frozen_config.json [--dry-run]
Writes artifacts/v4/freeze_hashes.json and artifacts/v4/environment.json (dry-run: writes to $TMPDIR/v4_freeze_dryrun/ instead and
never touches artifacts/v4/).  ``verify(freeze_hashes.json)`` is used by scripts/v4_run_split.py to guard split=test.
The chosen-config JSON must contain "config_id"; calibration is artifacts/v4/calibration/<config_id>/calibration.json.
"""
from __future__ import annotations

import argparse, hashlib, json, os, platform, subprocess, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ART = REPO / "artifacts" / "v4"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tracked_files(config: Path) -> list:
    cfg = json.load(open(config))
    cal = ART / "calibration" / cfg["config_id"] / "calibration.json"
    files = sorted((REPO / "src/rift/attribution_v4").glob("*.py")) + sorted((REPO / "src/rift/attribution_v4/topology").glob("*.json"))
    files += [config, cal, ART / "splits" / "split_manifest.json", REPO / "scripts/v4_run_split.py", REPO / "scripts/v4_freeze.py"]
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        raise SystemExit(f"missing files to freeze: {missing}")
    return files


def compute(config: Path) -> dict:
    return {str(f.resolve().relative_to(REPO)): sha256(f) for f in tracked_files(config)}


def verify(freeze_json: Path) -> list:
    """Return list of mismatches (empty = frozen files match the current tree)."""
    fz = json.load(open(freeze_json))
    cur = compute(REPO / fz["config"])
    bad = [f"{k}: frozen={fz['files'].get(k)} now={cur.get(k)}" for k in sorted(set(cur) | set(fz["files"])) if cur.get(k) != fz["files"].get(k)]
    return bad


def environment() -> dict:
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True).stdout.splitlines()
    try:
        import causallearn  # noqa
        from importlib.metadata import version
        cl = version("causal-learn")
    except Exception as exc:  # noqa: BLE001
        cl = f"unavailable:{exc}"
    git = lambda *a: subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True).stdout.strip()
    return {"python": sys.version, "platform": platform.platform(), "causal_learn": cl, "pip_freeze": freeze,
            "git_commit": git("rev-parse", "HEAD"), "git_dirty_files": git("status", "--porcelain").splitlines(),
            "env": {k: os.environ.get(k, "") for k in ("OMP_NUM_THREADS", "PYTHONHASHSEED")}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    cfgp = Path(a.config).resolve()
    out = Path(tempfile.gettempdir()) / "v4_freeze_dryrun" if a.dry_run else ART
    out.mkdir(parents=True, exist_ok=True)
    fz = {"config": str(cfgp.relative_to(REPO)), "files": compute(cfgp), "dry_run": a.dry_run}
    (out / "freeze_hashes.json").write_text(json.dumps(fz, indent=1, sort_keys=True))
    (out / "environment.json").write_text(json.dumps(environment(), indent=1))
    print(f"wrote {out}/freeze_hashes.json ({len(fz['files'])} files) and environment.json")
    if verify(out / "freeze_hashes.json"):
        raise SystemExit("self-verify failed")
    print("self-verify OK")


if __name__ == "__main__":
    main()
