"""Shared helpers for the v4 one-shot test run (stdlib only, so it also imports under the py311 baseline venv).

guard_test(): the ONLY gate in front of the RE2 test split.  Requires RIFT_V4_TEST_UNLOCK=1, artifacts/v4/freeze_hashes.json,
and every frozen file hash (scripts/v4_freeze.py::verify) to match the current tree.
test_ids(): the 270 RE2 case ids of manifest role "test" as (suite, case_id).
"""
from __future__ import annotations

import json, os, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ART = REPO / "artifacts" / "v4"
TEST_VIEWS = {"RE2": "/root/testproj/data/views/RE2", "RE1": "/root/testproj/data/views/RE1"}
sys.path.insert(0, str(REPO / "scripts"))

# method label -> (runner, key).  Output dir of the one-shot test run: artifacts/v4/test/<label>/<case_id>.json
V4_LABEL = "v4"
BASELINES_A = ("baro", "circa", "e_diagnosis", "rcd", "microrca")
BASELINES_B = ("B0-EARLIEST", "B0-EARLIEST-TOPO", "B0-EARLIEST-ABSTAIN", "ALWAYS-ABSTAIN", "ORACLE-ROOT", "V3-OBS")
ALL_LABELS = (V4_LABEL,) + tuple(m for b in BASELINES_A for m in (b, b + "_cal")) + BASELINES_B


def guard_test(art: Path = None, env=None):
    art = Path(art) if art else ART
    env = os.environ if env is None else env
    if env.get("RIFT_V4_TEST_UNLOCK") != "1":
        raise SystemExit("REFUSED: split=test requires RIFT_V4_TEST_UNLOCK=1")
    fz = art / "freeze_hashes.json"
    if not fz.exists():
        raise SystemExit("REFUSED: freeze_hashes.json missing (run scripts/v4_freeze.py first)")
    from v4_freeze import verify
    bad = verify(fz)
    if bad:
        raise SystemExit("REFUSED: frozen hashes do not match the current tree:\n" + "\n".join(bad))


def split_ids(split: str, art: Path = None):
    """[(suite, case_id)] for role dev/calib/test.  dev/calib must be RE1, test must be RE2 (the manifest is the only source)."""
    art = Path(art) if art else ART
    roles = json.load(open(art / "splits" / "split_manifest.json"))["roles"]
    if split not in ("dev", "calib", "test"):
        raise SystemExit(f"unknown split {split}")
    want = "RE2" if split == "test" else "RE1"
    out = []
    for x in roles[split]:
        suite, cid = x.split("/", 1)
        assert suite == want, f"{split} case {x} not in {want}"
        out.append((suite, cid))
    return out


def guarded_ids(split: str):
    if split == "test":
        guard_test()
    return split_ids(split)
