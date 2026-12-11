"""CLI shim over FakeKernel so separate processes can share fake kernel state.

    python fake_tc_cli.py --state STATE.json -- tc -j qdisc show dev eth0

Used as the *wrapper prefix* for the TTL watchdog in macOS unit tests (the
watchdog runs ``wrap + [tc, ...]``).  TEST DOUBLE; see fake_tc.py.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from tests.support.fake_tc import FakeKernel  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    res = FakeKernel(state_path=args.state)(cmd, 10.0)
    sys.stdout.write(res.stdout)
    sys.stderr.write(res.stderr)
    return res.returncode


if __name__ == "__main__":
    sys.exit(main())
