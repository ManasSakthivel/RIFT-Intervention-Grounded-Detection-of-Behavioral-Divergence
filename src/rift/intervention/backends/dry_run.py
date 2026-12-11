"""DryRun Network Intervention Backend — Phase 3.6 §27 (rev. recovery P1).

Implements the backend interface for macOS / CI environments.
All tc commands are logged but NOT executed.

Label: DRY_RUN

DRY_RUN is useful for:
- Testing orchestration logic (lifecycle phases)
- CI pipeline validation
- Development on macOS where tc is unavailable

DRY_RUN is NOT evidence that real tc/netem works.  It follows the same
contract as the live backend (``apply`` requires an AuthorizationToken, the
command plan comes from ``tc_plan``), but "state" is only an in-memory flag, so
``rollback_verified`` merely reflects the simulation and ``verify`` performs no
measurement (``precision_check_pass`` stays None).

Authority: Phase 3.6 §27, docs/PHASE_3_SPEC_FREEZE.md §11.
"""
from __future__ import annotations

import time
from typing import List, Optional

from src.rift.intervention import tc_plan
from src.rift.intervention.authorization import AuthorizationToken, verify_and_consume
from src.rift.intervention.network_intervention import (
    NetworkInterventionRecord,
    NetworkInterventionStatus,
)


class DryRunBackend:
    """Dry-run backend for development and CI. Logs commands; executes nothing."""

    name: str = "DRY_RUN"
    is_live: bool = False

    def __init__(self, namespace_label: Optional[str] = None):
        self._log: List[str] = []
        self._applied: dict = {}
        self.namespace_label = namespace_label

    def netns_identifier(self) -> str:
        """Dry-run has no kernel namespace; a stable label stands in for the inode."""
        return f"dry-run:{self.namespace_label or ''}"

    def apply(
        self,
        record: NetworkInterventionRecord,
        token: Optional[AuthorizationToken] = None,
    ) -> NetworkInterventionRecord:
        """Log apply commands. Requires a valid AuthorizationToken like the live backend."""
        verify_and_consume(
            token, record, self.namespace_label or getattr(token, "namespace", ""),
            netns_id=self.netns_identifier(),
        )
        for cmd in self._build_apply_commands(record):
            self._log.append(f"[DRY_RUN APPLY] {' '.join(cmd)}")

        record.t_applied = time.time()
        record.status = NetworkInterventionStatus.APPLIED
        record.notes = (
            "DRY_RUN: tc commands logged but not executed. "
            "NOT evidence that real tc/netem works. "
            "Label: DRY_RUN"
        )
        self._applied[record.record_id] = record
        return record

    def verify(
        self,
        record: NetworkInterventionRecord,
        measured_latency_ms: Optional[float] = None,
    ) -> NetworkInterventionRecord:
        """Dry-run verify: nothing is measured; results are left as None (unknown)."""
        self._log.append(f"[DRY_RUN VERIFY] record_id={record.record_id} — NOT MEASURED")
        record.precision_achieved = None
        record.precision_check_pass = None
        record.isolation_verified = False
        record.status = NetworkInterventionStatus.VERIFIED
        record.notes = (
            (record.notes + " | " if record.notes else "") +
            "DRY_RUN: verification skipped — no independent measurement performed. "
            "NOT evidence of correct tc behavior."
        )
        return record

    def rollback(self, record: NetworkInterventionRecord) -> NetworkInterventionRecord:
        """Log rollback commands (simulated; no kernel state is read)."""
        if record.record_id not in self._applied:
            return record
        for cmd in self._build_rollback_commands(record):
            self._log.append(f"[DRY_RUN ROLLBACK] {' '.join(cmd)}")

        record.rollback_attempts += 1
        record.t_rolled_back = time.time()
        record.status = NetworkInterventionStatus.ROLLED_BACK
        record.rollback_verified = True  # simulation only; see module docstring
        self._applied.pop(record.record_id, None)
        return record

    def rollback_all(self) -> List[NetworkInterventionRecord]:
        """Roll back all active records."""
        rolled = []
        for record_id in list(self._applied.keys()):
            record = self._applied[record_id]
            record = self.rollback(record)
            rolled.append(record)
        return rolled

    def get_log(self) -> List[str]:
        """Return all logged commands (for test verification)."""
        return list(self._log)

    # ── Command builders (shared plan with the live backend) ──

    def _steps(self, record: NetworkInterventionRecord):
        return tc_plan.build_apply_steps(
            record.interface, record.destination_ip, record.latency_ms,
            record.jitter_ms, record.packet_loss_pct, record.tc_handle,
        )

    def _build_apply_commands(self, record: NetworkInterventionRecord) -> List[List[str]]:
        return [list(s.argv) for s in self._steps(record)]

    def _build_rollback_commands(self, record: NetworkInterventionRecord) -> List[List[str]]:
        return [list(c) for c in tc_plan.build_rollback_cmds(self._steps(record))]
