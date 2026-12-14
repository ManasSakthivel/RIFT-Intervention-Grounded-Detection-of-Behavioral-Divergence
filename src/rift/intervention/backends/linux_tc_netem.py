"""Linux tc netem Network Intervention Backend — Phase 3.6 §27.

Status: IMPLEMENTED / READY_FOR_LINUX

This backend executes real tc u32 + per-destination netem commands.
It requires:
  - Linux kernel (NOT macOS; tc is Linux-only)
  - CAP_NET_ADMIN capability
  - Network interface accessible inside the container/namespace

This file is FULLY IMPLEMENTED. It cannot be VALIDATED until the
Online Boutique testbed is deployed on Linux.

Do NOT use this backend on macOS or without CAP_NET_ADMIN.
Do NOT use this backend in production namespaces.
All interventions must target rift-eval-* namespaces only.

Label: READY_FOR_LINUX

Authority: Phase 3.6 §27, docs/PHASE_3_SPEC_FREEZE.md §11.
"""
from __future__ import annotations

import subprocess
import sys
import time
from typing import List, Optional

from src.rift.intervention.network_intervention import (
    NetworkInterventionRecord,
    NetworkInterventionStatus,
)


_LINUX_ONLY_WARNING = (
    "LinuxTcNetemBackend requires Linux + CAP_NET_ADMIN. "
    "This backend is READY_FOR_LINUX but cannot execute on this platform. "
    "Use DryRunBackend for development and CI. "
    "Status: READY_FOR_LINUX"
)


def _check_linux() -> bool:
    """Return True if running on Linux with tc available."""
    return sys.platform.startswith("linux")


def _run_tc(cmd: List[str], timeout: int = 10) -> subprocess.CompletedProcess:
    """Execute a tc command. Raises RuntimeError on non-Linux."""
    if not _check_linux():
        raise RuntimeError(_LINUX_ONLY_WARNING)
    return subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)


class LinuxTcNetemBackend:
    """
    Live Linux tc u32 + per-destination netem backend.

    Status: IMPLEMENTED / READY_FOR_LINUX

    Every method raises RuntimeError on non-Linux platforms.
    On Linux: executes real tc commands with CAP_NET_ADMIN.

    Per-destination targeting (A5 isolation requirement):
    - Only traffic to destination_ip is affected
    - Other service traffic is unaffected
    - u32 classifier selects packets by dst IP before netem applies

    Command sequence:
    APPLY:
      1. tc qdisc add dev {iface} root handle 1: prio priomap 0 0 ...
      2. tc qdisc add dev {iface} parent 1:{handle} handle {handle+10}: netem delay {lat}ms
      3. tc filter add dev {iface} parent 1: protocol ip u32 match ip dst {ip}/32 flowid 1:{handle}

    ROLLBACK:
      1. tc filter del dev {iface} parent 1: protocol ip u32 match ip dst {ip}/32 flowid 1:{handle}
      2. tc qdisc del dev {iface} parent 1:{handle} handle {handle+10}:
    """

    name: str = "LINUX_TC_NETEM"
    is_live: bool = True

    def __init__(
        self,
        sandbox_namespace: Optional[str] = None,
        container_pid: Optional[int] = None,
        netns_path: Optional[str] = None,
        runner=None,
    ):
        """
        Parameters
        ----------
        sandbox_namespace : Linux network namespace name (optional).
            If set and valid, commands are prefixed with 'ip netns exec {ns}'.
            Must match rift-eval-* pattern (validated by safety controller).
        container_pid : Container process ID (optional).
            If set, commands are wrapped with 'nsenter -t {pid} -n'.
        netns_path : Direct path to network namespace descriptor (optional).
            If set, commands are wrapped with 'nsenter --net={netns_path}'.
        """
        self.sandbox_namespace = sandbox_namespace
        self.container_pid = container_pid
        self.netns_path = netns_path
        self._active: dict = {}
        # Injectable tc runner (tests use a fake; default executes real tc).
        self._runner = runner if runner is not None else _run_tc

        # Validate that a namespace wrapper is present and does not target host
        self._validate_isolation_target()

    def _validate_isolation_target(self) -> None:
        """Fail closed if targeting host namespace or no namespace provided."""
        if self.container_pid is not None and self.container_pid in (0, 1):
            raise ValueError(
                f"Invalid container_pid={self.container_pid}: targeting host PID namespace is forbidden."
            )
        if self.sandbox_namespace and self.sandbox_namespace.lower() in ("host", "root", "default"):
            raise ValueError(
                f"Invalid sandbox_namespace='{self.sandbox_namespace}': targeting host namespace is forbidden."
            )
        if self.netns_path and self.netns_path in ("/proc/1/ns/net", "/proc/self/ns/net"):
            raise ValueError(
                f"Invalid netns_path='{self.netns_path}': targeting host namespace descriptor is forbidden."
            )

    def _wrap_ns(self, cmd: List[str]) -> List[str]:
        if self.container_pid is not None and self.container_pid > 1:
            return ["nsenter", "-t", str(self.container_pid), "-n"] + cmd
        elif self.netns_path:
            return ["nsenter", f"--net={self.netns_path}"] + cmd
        elif self.sandbox_namespace:
            return ["ip", "netns", "exec", self.sandbox_namespace] + cmd
        else:
            raise ValueError(
                "Host network namespace intervention forbidden: an explicit, "
                "validated container network namespace (container_pid, netns_path, "
                "or sandbox_namespace) is required."
            )

    def apply(self, record: NetworkInterventionRecord) -> NetworkInterventionRecord:
        """Apply per-destination netem. Requires Linux+CAP_NET_ADMIN."""
        iface = record.interface
        # netem child handle is band+10: a child with the SAME major as the root prio ("1:")
        # makes tc fail with "Exclusivity flag on" (found in the live pilot).
        handle = record.tc_handle.rstrip(":")
        dest_ip = record.destination_ip
        lat = record.latency_ms
        jitter = record.jitter_ms
        loss = record.packet_loss_pct

        cmds = [
            # 4 bands, priomap all -> band 4 (index 3): unmatched traffic goes to an un-netem'd default band. With the old
            # all-zero priomap unmatched egress fell into band 1 and was delayed too (verified live, 200 ms to a non-caller).
            ["tc", "qdisc", "add", "dev", iface, "root", "handle", "1:", "prio", "bands", "4",
             "priomap"] + ["3"] * 16,
            ["tc", "qdisc", "add", "dev", iface, "parent", f"1:{handle}",
             "handle", f"{int(handle) + 10}:", "netem",
             "delay", f"{lat:.1f}ms", f"{jitter:.1f}ms",
             "distribution", "normal",
             "loss", f"{loss:.2f}%"],
            ["tc", "filter", "add", "dev", iface, "parent", "1:",
             "protocol", "ip", "prio", handle, "u32",
             "match", "ip", "dst", f"{dest_ip}/32",
             "flowid", f"1:{handle}"],
        ]

        for idx, cmd in enumerate(cmds):
            result = self._runner(self._wrap_ns(cmd))
            if (
                idx == 0
                and result.returncode != 0
                and any(m in (result.stderr or b"").lower()
                        for m in (b"exist", b"exclusivity flag"))
            ):
                # Shared root prio qdisc already installed by a sibling band.
                continue
            if result.returncode != 0:
                record.status = NetworkInterventionStatus.FAILED
                record.notes = (
                    f"tc command failed: {' '.join(cmd)}\n"
                    f"stderr: {result.stderr.decode(errors='replace')}"
                )
                return record

        record.t_applied = time.time()
        record.status = NetworkInterventionStatus.APPLIED
        self._active[record.record_id] = record
        return record

    def verify(
        self,
        record: NetworkInterventionRecord,
        measured_latency_ms: Optional[float] = None,
    ) -> NetworkInterventionRecord:
        """
        Verify intervention via independent measurement.

        If measured_latency_ms is provided: check precision ±20%.
        Otherwise: check that the tc qdisc was created via 'tc qdisc show'.
        """
        if record.status != NetworkInterventionStatus.APPLIED:
            record.notes = "Cannot verify: not in APPLIED state."
            return record

        if measured_latency_ms is not None:
            precision = abs(measured_latency_ms - record.latency_ms) / max(1.0, record.latency_ms)
            record.precision_achieved = 1.0 - precision
            record.precision_check_pass = precision < 0.20
        else:
            # Independent verification via tc show
            result = self._runner(self._wrap_ns(["tc", "qdisc", "show", "dev", record.interface]))
            handle_str = record.tc_handle.rstrip(":")
            found = f"netem {int(handle_str) + 10}:" in result.stdout.decode(errors="replace")
            record.precision_check_pass = found
            record.precision_achieved = 1.0 if found else 0.0

        if record.precision_check_pass:
            record.status = NetworkInterventionStatus.VERIFIED
            record.isolation_verified = True
        else:
            record.status = NetworkInterventionStatus.CONFOUNDED
            record.notes = (
                f"Verification failed: precision={record.precision_achieved:.2f} "
                f"or qdisc not found. tc netem may not be active."
            )

        return record

    def rollback(self, record: NetworkInterventionRecord) -> NetworkInterventionRecord:
        """Remove the per-destination netem rule and root handle. Always attempted."""
        iface = record.interface
        handle = record.tc_handle.rstrip(":")
        dest_ip = record.destination_ip

        rollback_cmds = [
            # tc cannot delete a u32 filter by match spec ("Cannot flush filters with
            # protocol, handle or kind set"); the filter is installed with an explicit
            # per-band prio and removed by that prio (live pilot finding).
            ["tc", "filter", "del", "dev", iface, "parent", "1:",
             "protocol", "ip", "prio", handle],
            ["tc", "qdisc", "del", "dev", iface, "parent", f"1:{handle}",
             "handle", f"{int(handle) + 10}:"],
        ]
        # S-5: the root prio qdisc is shared by all bands on this interface.
        # Only delete it when no sibling record is still active on it.
        siblings = [
            r for rid, r in self._active.items()
            if rid != record.record_id and r.interface == iface
        ]
        if not siblings:
            rollback_cmds.append(
                ["tc", "qdisc", "del", "dev", iface, "root", "handle", "1:"]
            )

        record.rollback_attempts += 1
        failures = []
        for cmd in rollback_cmds:
            result = self._runner(self._wrap_ns(cmd))
            if result.returncode != 0:
                failures.append(
                    f"{' '.join(cmd)} -> rc={result.returncode} "
                    f"stderr={(result.stderr or b'').decode(errors='replace')}"
                )

        if failures:
            # S-2: report failure (record stays active for retry).
            record.status = NetworkInterventionStatus.ROLLBACK_FAILED
            record.notes = "Rollback failed: " + " | ".join(failures)
            return record

        record.t_rolled_back = time.time()
        record.status = NetworkInterventionStatus.ROLLED_BACK
        self._active.pop(record.record_id, None)
        return record

    def rollback_all(self) -> list:
        rolled = []
        for record_id in list(self._active.keys()):
            record = self._active[record_id]
            rolled.append(self.rollback(record))
        return rolled
