"""Controller process used by the SIGKILL watchdog test (macOS: fake kernel via state file).

    python controller_script.py STATE.json WD_DIR TTL_S MARGIN_S

Applies one probe with the real LinuxTcNetemBackend + real ttl_watchdog helper
(the helper's tc commands go through tests/support/fake_tc_cli.py), prints
``APPLIED <watchdog_pid>`` and then sleeps until it is killed.
TEST DOUBLE for the kernel only; the watchdog helper and backend are real code.
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src.rift.intervention import ttl_watchdog  # noqa: E402
from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend  # noqa: E402
from tests.support.fake_tc import FakeKernel  # noqa: E402
from tests.support.tokens import make_record, token_for  # noqa: E402

NS = "rift-eval-unit"


def main() -> int:
    state, wd_dir, ttl, margin = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
    cli = os.path.join(os.path.dirname(__file__), "fake_tc_cli.py")
    shim = [sys.executable, cli, "--state", state, "--"]
    kernel = FakeKernel(state_path=state)
    handles = []

    def arm(**kw):
        kw = dict(kw)
        kw["wrap"] = shim              # the helper talks to the same fake kernel state
        h = ttl_watchdog.arm(**kw)
        handles.append(h)
        return h

    backend = LinuxTcNetemBackend(
        sandbox_namespace=NS, namespace_label=NS, runner=kernel, allowed_subnets=["10.200.0.0/24"],
        arm_watchdog=arm, watchdog_state_dir=wd_dir, tcp_port=8080, watchdog_margin_s=margin,
    )
    rec = make_record()
    backend.apply(rec, token_for(rec, NS, max_lifetime_s=ttl))
    print(f"APPLIED {rec.status.value} {handles[0].pid} {handles[0].log_path}", flush=True)
    while True:
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main())
