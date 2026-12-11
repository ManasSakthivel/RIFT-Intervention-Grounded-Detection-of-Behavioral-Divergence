"""RIFT Network Intervention records and dry-run engine — Phase 3H (rev. recovery P1).

DO NOT run against production systems.
All interventions require rift-eval-* namespace.

EXECUTION POLICY (recovery P1)
  The ONLY code path that may execute a tc intervention is
  ``ProbeExecutor`` (src/rift/intervention/probe_executor.py) driving a backend
  from ``src/rift/intervention/backends`` with an ``AuthorizationToken``.
  ``NetworkInterventionEngine`` is a dry-run simulator: with ``dry_run=False``
  its ``apply``/``rollback``/``_run_cmd`` raise ``LivePathDisabledError``.

tc design (see ``tc_plan.py`` for the authoritative commands)::

  tc qdisc add dev D root handle 1: prio bands 3 priomap 2 2 2 2 2 2 2 2 2 2 2 2 2 2 2 2
  tc qdisc add dev D parent 1:1 handle 10: netem delay <lat>ms <jit>ms distribution normal loss <p>%
  tc filter add dev D parent 1: protocol ip prio 1 u32 match ip dst <ip>/32 flowid 1:1

  Unclassified traffic -> 1:3 (plain band, no netem).  Only the u32-matched
  destination reaches netem under 1:1.  Netem handle ``10:`` is unique and not
  the root handle.  ``record.tc_handle`` selects the netem band ("1:" or "2:");
  band 3 is the default plain band and is rejected when commands are built.

Authority: docs/PHASE_3_SPEC_FREEZE.md §11
"""
from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from src.rift.intervention import tc_plan

# Valid values of the tc_handle band field (record-level validation). Band 3
# is representable but is rejected by tc_plan.netem_band() at command-build time.
_VALID_PRIO_BANDS = frozenset({1, 2, 3})


class LivePathDisabledError(RuntimeError):
    """A live (non-dry-run) tc execution was attempted outside ProbeExecutor."""


class NetworkInterventionStatus(str, Enum):
    PENDING = "PENDING"
    APPLIED = "APPLIED"
    VERIFIED = "VERIFIED"
    ROLLED_BACK = "ROLLED_BACK"
    FAILED = "FAILED"
    CONFOUNDED = "CONFOUNDED"
    ROLLBACK_FAILED = "ROLLBACK_FAILED"


@dataclass
class NetworkInterventionSpec:
    """
    Declarative specification for a single network intervention.

    prio_band selects the netem band (1 or 2 are executable; 3 is the plain
    default band and is rejected when commands are built).

    Authority: docs/PHASE_3_SPEC_FREEZE.md §11
    """
    source_service: str
    destination_service: str
    destination_ip: str
    interface: str
    latency_ms: float
    jitter_ms: float = 5.0
    packet_loss_pct: float = 0.0
    prio_band: int = 1          # valid: 1, 2, or 3 only

    def __post_init__(self) -> None:
        if self.prio_band not in _VALID_PRIO_BANDS:
            raise ValueError(
                f"prio_band must be one of {sorted(_VALID_PRIO_BANDS)}, "
                f"got {self.prio_band}. "
                "A prio qdisc has only 3 bands (1:1, 1:2, 1:3). "
                "See tc-prio(8)."
            )

    @property
    def tc_band_str(self) -> str:
        """The tc handle string for this band, e.g. '1:' for band 1."""
        return f"{self.prio_band}:"

    @property
    def tc_flowid(self) -> str:
        """The tc flowid for the u32 filter, e.g. '1:1' for band 1."""
        return f"1:{self.prio_band}"


@dataclass
class NetworkInterventionRecord:
    """
    Record of a single tc netem network intervention.
    Implements per-destination latency injection (NOT global eth0 netem).

    tc_handle stores the band selector ("1:" or "2:" for an executable netem
    band; "3:" is the default plain band).

    control_ip: a second destination, reachable from the same source
    namespace, that must NOT be delayed (used by measured verification).

    Authority: docs/PHASE_3_SPEC_FREEZE.md §11
    """
    record_id: str
    source_service: str
    destination_service: str
    destination_ip: str
    interface: str            # e.g., "eth0"
    latency_ms: float
    jitter_ms: float
    packet_loss_pct: float
    tc_handle: str            # band selector, e.g. "1:"
    tc_parent: str            # always "1:" (root prio)
    t_applied: Optional[float] = None
    t_rolled_back: Optional[float] = None
    status: NetworkInterventionStatus = NetworkInterventionStatus.PENDING
    precision_achieved: Optional[float] = None  # 1 - |added-requested|/requested
    precision_check_pass: Optional[bool] = None
    isolation_verified: bool = False
    rollback_attempts: int = 0
    budget_id: str = ""          # probe-budget reservation key the token is bound to
    ttl_s: float = 0.0            # authorised rule lifetime (token max_lifetime_s)
    notes: str = ""
    control_ip: Optional[str] = None
    rollback_verified: Optional[bool] = None   # True only if post-rollback state == snapshot
    measurement: Dict[str, Any] = field(default_factory=dict)
    tc_transcript: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Validate that tc_handle maps to a valid prio band
        handle_num = self.tc_handle.rstrip(":")
        try:
            band = int(handle_num)
        except (ValueError, AttributeError):
            raise ValueError(
                f"tc_handle '{self.tc_handle}' is not a valid prio band handle. "
                "Valid handles: '1:', '2:', '3:'. "
                "A prio qdisc has only 3 bands. See tc-prio(8)."
            )
        if band not in _VALID_PRIO_BANDS:
            raise ValueError(
                f"tc_handle '{self.tc_handle}' maps to band {band}, which is "
                f"outside the valid range {sorted(_VALID_PRIO_BANDS)}. "
                "A prio qdisc has only bands 1:1, 1:2, 1:3. See tc-prio(8)."
            )


class NetworkInterventionEngine:
    """
    DRY-RUN-ONLY simulator of the tc intervention commands.

    With ``dry_run=True`` commands are built (via ``tc_plan``) and "executed" as
    a mock success.  With ``dry_run=False`` the constructor still enforces the
    rift-eval-* namespace gate (S-1), but ``apply``, ``rollback`` and
    ``_run_cmd`` raise ``LivePathDisabledError``: live execution is only
    possible through ``ProbeExecutor`` + ``LinuxTcNetemBackend``.

    Authority: docs/PHASE_3_SPEC_FREEZE.md §11
    """

    def __init__(
        self,
        dry_run: bool = True,
        sandbox_namespace: Optional[str] = None,
    ):
        self.dry_run = dry_run
        self.sandbox_namespace = sandbox_namespace
        self._active_records: Dict[str, NetworkInterventionRecord] = {}

        # S-1 live runner safety defect fix: Fail closed if targeting host namespace when running live commands.
        if not dry_run:
            from src.rift.safety.safety import SafetyController
            controller = SafetyController(approved_namespaces=[sandbox_namespace] if sandbox_namespace else [])
            if not sandbox_namespace or controller.is_production_namespace(sandbox_namespace):
                raise ValueError(
                    f"Host network namespace intervention forbidden: an explicit, "
                    f"validated container network namespace (matching rift-eval-*) is required "
                    f"when dry_run=False. Got sandbox_namespace={sandbox_namespace!r}"
                )

    def _run_cmd(self, cmd: List[str]) -> subprocess.CompletedProcess:
        """Mock-execute a command (dry-run). Live execution is disabled."""
        if self.dry_run:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout=b"[DRY_RUN]", stderr=b""
            )
        if not self.sandbox_namespace:
            raise ValueError(
                "Host network namespace intervention forbidden: sandbox_namespace is missing "
                "or invalid while attempting a live intervention."
            )
        raise LivePathDisabledError(
            "NetworkInterventionEngine cannot execute live tc commands; "
            "use ProbeExecutor with LinuxTcNetemBackend."
        )

    def apply(self, record: NetworkInterventionRecord) -> NetworkInterventionRecord:
        """Simulate APPLY (dry-run only): build the tc plan and mock-run it."""
        if not self.dry_run:
            raise LivePathDisabledError(
                "NetworkInterventionEngine.apply is dry-run only; "
                "live probes must go through ProbeExecutor."
            )
        steps = tc_plan.build_apply_steps(
            record.interface, record.destination_ip, record.latency_ms,
            record.jitter_ms, record.packet_loss_pct, record.tc_handle,
        )
        for step in steps:
            self._run_cmd(list(step.argv))

        record.t_applied = time.time()
        record.status = NetworkInterventionStatus.APPLIED
        self._active_records[record.record_id] = record
        return record

    def verify(
        self,
        record: NetworkInterventionRecord,
        measured_latency_ms: Optional[float] = None,
    ) -> NetworkInterventionRecord:
        """
        VERIFY (simulation): with a measurement, check |achieved-requested|/requested < 0.20.

        Without a measurement nothing is assumed: ``precision_check_pass`` stays
        None ("not measured") and the note says so.  Real measurement is done by
        ``LinuxTcNetemBackend.verify`` (target-vs-control RTT).
        """
        if record.status != NetworkInterventionStatus.APPLIED:
            record.notes = "Cannot verify: intervention not in APPLIED state."
            return record

        if measured_latency_ms is not None:
            precision = abs(measured_latency_ms - record.latency_ms) / max(1.0, record.latency_ms)
            record.precision_achieved = 1.0 - precision
            record.precision_check_pass = precision < 0.20
        else:
            record.precision_achieved = None
            record.precision_check_pass = None
            record.notes = (record.notes + " | " if record.notes else "") + (
                "DRY_RUN simulation: verification NOT MEASURED."
            )

        if record.precision_check_pass is False:
            record.status = NetworkInterventionStatus.CONFOUNDED
            record.notes = (
                f"Precision check FAILED: achieved precision "
                f"{record.precision_achieved:.2f} < 0.80 threshold."
            )
        else:
            record.status = NetworkInterventionStatus.VERIFIED

        return record

    def rollback(self, record: NetworkInterventionRecord) -> NetworkInterventionRecord:
        """Simulate ROLLBACK (dry-run only)."""
        if not self.dry_run:
            raise LivePathDisabledError(
                "NetworkInterventionEngine.rollback is dry-run only; "
                "live probes must go through ProbeExecutor."
            )
        steps = tc_plan.build_apply_steps(
            record.interface, record.destination_ip, record.latency_ms,
            record.jitter_ms, record.packet_loss_pct, record.tc_handle,
        )
        record.rollback_attempts += 1
        for cmd in tc_plan.build_rollback_cmds(steps):
            self._run_cmd(list(cmd))

        record.t_rolled_back = time.time()
        record.status = NetworkInterventionStatus.ROLLED_BACK
        self._active_records.pop(record.record_id, None)
        return record

    def rollback_all(self) -> List[NetworkInterventionRecord]:
        """Roll back all active (simulated) interventions."""
        rolled = []
        for record_id in list(self._active_records.keys()):
            record = self._active_records[record_id]
            record = self.rollback(record)
            rolled.append(record)
        return rolled

    def verify_side_effect_isolation(
        self,
        non_target_metrics_before: Dict[str, float],
        non_target_metrics_after: Dict[str, float],
        sigma_threshold: float = 2.0,
    ) -> Tuple[bool, List[str]]:
        """
        Verify non-target services are unaffected by the intervention.

        Returns (isolated, list_of_affected_services).
        A service is 'affected' if its metric changed by more than sigma_threshold
        times its pre-intervention value.
        """
        affected = []
        for svc in non_target_metrics_before:
            before = non_target_metrics_before.get(svc, 0.0)
            after = non_target_metrics_after.get(svc, 0.0)
            if before > 0 and abs(after - before) / before > sigma_threshold * 0.1:
                affected.append(svc)
        return len(affected) == 0, affected
