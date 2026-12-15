"""Shared helpers for the one-shot FRESH-data (RE3) run (stdlib only).

guard_fresh(): the ONLY gate in front of the fresh data.  Requires
  * RIFT_V4_FRESH_UNLOCK=1,
  * git tag `prereg-v4-fresh` present and an ancestor of HEAD (preregistration committed first),
  * frozen v4 files unchanged (scripts/v4_freeze.py::verify; the single known post-freeze analysis script
    scripts/v4_live_arm_breakdown.py - added after the v4 freeze, never hashed, see OPEN_FLAWS 50 - is tolerated),
  * frozen v4.1 + baseline-config hashes unchanged (scripts/v4_1_freeze.py::verify, artifacts/v4_1/freeze_hashes.json),
  * the fresh case manifest matches its sha256 file.
fresh_ids(): sorted usable case ids of artifacts/v4_fresh/case_manifest.json.
"""
from __future__ import annotations

import hashlib, json, os, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FRESH_VIEW = "/root/testproj/data/views/RE3"
MANIFEST = REPO / "artifacts" / "v4_fresh" / "case_manifest.json"
KNOWN_POST_FREEZE = ("scripts/v4_live_arm_breakdown.py",)
sys.path.insert(0, str(REPO / "scripts"))


def _git(*a):
    return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True)


def guard_fresh(env=None):
    env = os.environ if env is None else env
    if env.get("RIFT_V4_FRESH_UNLOCK") != "1":
        raise SystemExit("REFUSED: fresh run requires RIFT_V4_FRESH_UNLOCK=1")
    if _git("rev-parse", "-q", "--verify", "refs/tags/prereg-v4-fresh").returncode != 0:
        raise SystemExit("REFUSED: tag prereg-v4-fresh missing (preregistration must be committed and tagged first)")
    if _git("merge-base", "--is-ancestor", "prereg-v4-fresh", "HEAD").returncode != 0:
        raise SystemExit("REFUSED: prereg-v4-fresh is not an ancestor of HEAD")
    from v4_freeze import verify
    bad = [b for b in verify(REPO / "artifacts" / "v4" / "freeze_hashes.json") if not b.startswith(KNOWN_POST_FREEZE)]
    if bad:
        raise SystemExit("REFUSED: frozen v4 hashes do not match:\n" + "\n".join(bad))
    fz41 = REPO / "artifacts" / "v4_1" / "freeze_hashes.json"
    if not fz41.exists():
        raise SystemExit("REFUSED: artifacts/v4_1/freeze_hashes.json missing")
    from v4_1_freeze import verify as verify41
    bad = verify41(fz41)
    if bad:
        raise SystemExit("REFUSED: frozen v4.1/baseline hashes do not match:\n" + "\n".join(map(str, bad)))
    want = (MANIFEST.parent / "case_manifest.json.sha256").read_text().split()[0]
    if hashlib.sha256(MANIFEST.read_bytes()).hexdigest() != want:
        raise SystemExit("REFUSED: case manifest hash mismatch")


def fresh_ids():
    m = json.load(open(MANIFEST))
    return sorted(m["usable"])
