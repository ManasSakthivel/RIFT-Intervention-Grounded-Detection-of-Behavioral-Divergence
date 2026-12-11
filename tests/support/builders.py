"""Shared builders for backend unit tests (fake kernel, fake watchdog)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend
from tests.support.fake_tc import FakeKernel

NS = "rift-eval-unit"
SRC_IP = "10.200.0.1"
TARGET_IP = "10.200.0.2"
CONTROL_IP = "10.200.0.3"
SUBNET = "10.200.0.0/24"


class FakeWatchdog:
    def __init__(self, **kw: Any):
        self.kw = kw
        self.disarmed = False

    def disarm(self) -> bool:
        self.disarmed = True
        return True


class WatchdogFactory:
    def __init__(self) -> None:
        self.created: List[FakeWatchdog] = []

    def __call__(self, **kw: Any) -> FakeWatchdog:
        w = FakeWatchdog(**kw)
        self.created.append(w)
        return w


def new_kernel(**kw: Any) -> FakeKernel:
    base = {TARGET_IP: 1.0, CONTROL_IP: 1.0}
    return FakeKernel(source_ip=SRC_IP, base_rtt_ms=kw.pop("base_rtt_ms", base), **kw)


def new_backend(kernel: FakeKernel, wd: Optional[WatchdogFactory] = None, **kw: Any) -> LinuxTcNetemBackend:
    sleeps: List[float] = []
    params: Dict[str, Any] = dict(
        sandbox_namespace=NS, namespace_label=NS, runner=kernel, allowed_subnets=[SUBNET],
        arm_watchdog=wd or WatchdogFactory(), sleep=sleeps.append, tcp_port=8080,
    )
    params.update(kw)
    b = LinuxTcNetemBackend(**params)
    b._test_sleeps = sleeps  # type: ignore[attr-defined]
    return b
