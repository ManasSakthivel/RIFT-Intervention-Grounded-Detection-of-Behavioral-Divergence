"""Controller process for the real-kernel SIGKILL test (Linux, root).

    python linux_controller.py NS DEST CONTROL TTL_S MARGIN_S WD_DIR

Applies one probe through the REAL LinuxTcNetemBackend + REAL ttl_watchdog in the
named ``rift-eval-*`` namespace, prints ``APPLIED <status> <watchdog_pid> <log>``
and sleeps until killed.
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend  # noqa: E402
from src.rift.intervention.delay_measurement import PingRttMeasurer, TcpConnectRttMeasurer  # noqa: E402
from tests.support.tokens import make_record, token_for  # noqa: E402


TCP_PORT = 18080


def main() -> int:
    ns, dest, ctl, ttl, margin, wd_dir = sys.argv[1:7]
    from src.rift.intervention import ttl_watchdog
    handles = []

    def arm(**kw):
        h = ttl_watchdog.arm(**kw)
        handles.append(h)
        return h

    backend = LinuxTcNetemBackend(
        sandbox_namespace=ns, namespace_label=ns, allowed_subnets=["10.200.0.0/24"],
        measurer_factory=lambda r, w: PingRttMeasurer(r, w, count=5, interval_s=0.05),
        arm_watchdog=arm, watchdog_state_dir=wd_dir, tcp_port=TCP_PORT,
        tcp_measurer_factory=lambda r, w, port: TcpConnectRttMeasurer(r, w, port=port, count=5, interval_s=0.05), watchdog_margin_s=float(margin),
    )
    rec = make_record(dest=dest, control=ctl, latency_ms=100.0)
    backend.apply(rec, token_for(rec, ns, max_lifetime_s=float(ttl), backend=backend))
    pid = handles[0].pid if handles else -1
    log = handles[0].log_path if handles else ""
    print(f"APPLIED {rec.status.value} {pid} {log}", flush=True)
    while True:
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main())
