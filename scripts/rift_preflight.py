#!/usr/bin/env python3
"""CLI: rift-preflight (exit 0 ok/clean, 1 dirty/failed). See src/rift/intervention/reaper.py."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from src.rift.intervention.reaper import preflight_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(preflight_main())
