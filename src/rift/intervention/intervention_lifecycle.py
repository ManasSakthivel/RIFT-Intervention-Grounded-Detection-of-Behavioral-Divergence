"""RIFT Intervention Lifecycle — Phase 3.6 §5.

Provides the canonical 7-phase intervention lifecycle record:
    prepare() → authorize() → apply → verify → observe() → rollback → finalize()

Recovery P1: the lifecycle is pure bookkeeping + the safety gate.  It holds NO
reference to any backend/engine and cannot execute tc.  Execution is done only
by ``ProbeExecutor`` (probe_executor.py), which drives the phases and records
their outcomes through ``begin_apply / record_apply_result /
record_verify_result / record_rollback_result``.

Authority: Phase 3.6 specification §5, docs/PHASE_3_SPEC_FREEZE.md §11, §14.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

import numpy as np

from src.rift.intervention.network_intervention import (
    NetworkInterventionRecord,
    NetworkInterventionStatus,
)
from src.rift.safety.safety import SafetyAssessment, SafetyController, SafetyDecision
from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost
from src.rift.models.failure_codes import FailureCode, FailureRecord


# ---------------------------------------------------------------------------
# Lifecycle states
# ---------------------------------------------------------------------------

class LifecyclePhase(str, Enum):
    """Ordered phases of a single intervention lifecycle."""
    INITIALIZED = "INITIALIZED"
    PREPARED     = "PREPARED"
    AUTHORIZED   = "AUTHORIZED"
    APPLIED      = "APPLIED"
    VERIFIED     = "VERIFIED"
    OBSERVING    = "OBSERVING"
    ROLLED_BACK  = "ROLLED_BACK"
    FINALIZED    = "FINALIZED"
    ABORTED      = "ABORTED"


# ---------------------------------------------------------------------------
# Lifecycle record
# ---------------------------------------------------------------------------

@dataclass
class InterventionLifecycleRecord:
    """
    Full audit record for one intervention across all 7 lifecycle phases.

    Attaches to RIFTRunRecord.intervention_records for complete provenance.
    """
    lifecycle_id: str
    candidate: InterventionCandidate
    phase: LifecyclePhase = LifecyclePhase.INITIALIZED
    authorized: bool = False
    authorization_level: str = "PENDING"
    applied: bool = False
    verified: bool = False
    rolled_back: bool = False
    finalized: bool = False
    failure_codes: List[FailureCode] = field(default_factory=list)
    # Timestamps per phase
    t_prepare: Optional[float] = None
    t_authorize: Optional[float] = None
    t_apply: Optional[float] = None
    t_verify: Optional[float] = None
    t_observe_start: Optional[float] = None
    t_observe_end: Optional[float] = None
    t_rollback: Optional[float] = None
    t_finalize: Optional[float] = None
    # Underlying network record reference
    network_record_id: Optional[str] = None
    # Observation data collected during OBSERVING phase
    post_observation_summary: Dict[str, Any] = field(default_factory=dict)
    notes: str = ""

    def add_failure(self, code: FailureCode, detail: str = "") -> None:
        if code not in self.failure_codes:
            self.failure_codes.append(code)
        if detail:
            sep = "; " if self.notes else ""
            self.notes = self.notes + sep + detail

    def to_dict(self) -> dict:
        return {
            "lifecycle_id": self.lifecycle_id,
            "candidate_service": self.candidate.service_id,
            "candidate_variable": self.candidate.variable,
            "intervention_type": self.candidate.intervention_type,
            "phase": self.phase.value,
            "authorized": self.authorized,
            "authorization_level": self.authorization_level,
            "applied": self.applied,
            "verified": self.verified,
            "rolled_back": self.rolled_back,
            "finalized": self.finalized,
            "failure_codes": [c.value for c in self.failure_codes],
            "network_record_id": self.network_record_id,
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Lifecycle manager
# ---------------------------------------------------------------------------

class InterventionLifecycle:
    """
    Manages a single intervention through all 7 lifecycle phases.

    Used only by ProbeExecutor:
        lc = InterventionLifecycle(candidate, cost, safety, namespace)
        if lc.prepare() and lc.authorize(cumulative_ed):
            net = lc.begin_apply(...)          # executor then mints token + backend.apply
            lc.record_apply_result(net)
            lc.record_verify_result(net)
            lc.observe(collect_fn, duration_s=30.0)
        lc.record_rollback_result(verified)
        lc.finalize()

    The lifecycle is strictly sequential.
    """

    def __init__(
        self,
        candidate: InterventionCandidate,
        cost: InterventionCost,
        safety: SafetyController,
        namespace: str,
        cumulative_ed_s: float = 0.0,
        dry_run: bool = True,
    ):
        self.candidate = candidate
        self.cost = cost
        self.safety = safety
        self.namespace = namespace
        self.cumulative_ed_s = cumulative_ed_s
        self.dry_run = dry_run

        self.record = InterventionLifecycleRecord(
            lifecycle_id=str(uuid.uuid4()),
            candidate=candidate,
        )
        self._net_record: Optional[NetworkInterventionRecord] = None
        self.assessment: Optional[SafetyAssessment] = None

    # ------------------------------------------------------------------
    # Phase 1: prepare
    # ------------------------------------------------------------------

    def prepare(self) -> bool:
        """
        PREPARE: Validate intervention parameters before any system modification.

        Checks:
        - Target service is non-empty
        - Intervention type is supported
        - Nominal and target values are finite

        Returns True if preparation succeeded.
        """
        self.record.t_prepare = time.time()

        issues = []
        if not self.candidate.service_id.strip():
            issues.append("service_id is empty")
        if not self.candidate.intervention_type.strip():
            issues.append("intervention_type is empty")
        if not np.isfinite(self.candidate.target_value):
            issues.append(f"target_value {self.candidate.target_value} is not finite")
        if not np.isfinite(self.candidate.nominal_value):
            issues.append(f"nominal_value {self.candidate.nominal_value} is not finite")

        if issues:
            self.record.phase = LifecyclePhase.ABORTED
            self.record.add_failure(
                FailureCode.INTERVENTION_FAILURE,
                f"prepare() failed: {'; '.join(issues)}"
            )
            return False

        self.record.phase = LifecyclePhase.PREPARED
        return True

    # ------------------------------------------------------------------
    # Phase 2: authorize
    # ------------------------------------------------------------------

    def authorize(self, cumulative_ed: Optional[float] = None) -> bool:
        """
        AUTHORIZE: Run the safety pre-intervention gate.

        Returns True if APPROVED_AUTONOMOUS or APPROVED_SUPERVISED.
        Returns False (and sets phase=ABORTED) for DENIED or SAFE_ABORT.

        Hard stops are enforced regardless of human_override.
        """
        if self.record.phase not in (LifecyclePhase.PREPARED,):
            return False

        self.record.t_authorize = time.time()
        ed = cumulative_ed if cumulative_ed is not None else self.cumulative_ed_s

        assessment = self.safety.assess_pre_intervention(
            candidate=self.candidate,
            cost=self.cost,
            namespace=self.namespace,
            cumulative_ed=ed,
        )

        self.assessment = assessment
        self.record.authorization_level = assessment.authorization_level

        if assessment.decision in (SafetyDecision.APPROVED_AUTONOMOUS,
                                   SafetyDecision.APPROVED_SUPERVISED):
            self.record.authorized = True
            self.record.phase = LifecyclePhase.AUTHORIZED
            return True

        # DENIED or SAFE_ABORT
        self.record.authorized = False
        self.record.phase = LifecyclePhase.ABORTED
        self.record.add_failure(
            FailureCode.SAFETY_ABORT,
            f"authorize() hard-stop: {assessment.hard_stop_reason} "
            f"({assessment.notes})"
        )
        return False

    # ------------------------------------------------------------------
    # Phase 3: apply (bookkeeping only -- ProbeExecutor owns execution)
    # ------------------------------------------------------------------

    def begin_apply(
        self,
        *,
        source_service: str,
        destination_ip: str,
        control_ip: str,
        interface: str,
        jitter_fraction: float = 0.1,
    ) -> NetworkInterventionRecord:
        """
        Build the NetworkInterventionRecord for an AUTHORIZED lifecycle.

        This method never touches a backend.  The destination and control
        addresses are supplied by the caller (ProbeExecutor resolves and
        validates them); nothing is hard-coded here.  Only LATENCY
        interventions are executable: the live path verifies a measured added
        delay, which is undefined for other types.
        """
        if self.record.phase != LifecyclePhase.AUTHORIZED:
            raise RuntimeError(
                f"begin_apply() requires phase AUTHORIZED, got {self.record.phase.value}"
            )
        if self.candidate.intervention_type != "LATENCY":
            raise ValueError(
                f"intervention_type {self.candidate.intervention_type!r} is not executable; "
                "only LATENCY probes can be verified"
            )
        lat_ms = float(self.candidate.target_value)
        self.record.t_apply = time.time()
        self._net_record = NetworkInterventionRecord(
            record_id=str(uuid.uuid4()),
            source_service=source_service,
            destination_service=self.candidate.service_id,
            destination_ip=destination_ip,
            interface=interface,
            latency_ms=lat_ms,
            jitter_ms=lat_ms * jitter_fraction,
            packet_loss_pct=0.0,
            tc_handle="1:",
            tc_parent="1:",
            control_ip=control_ip,
        )
        self.record.network_record_id = self._net_record.record_id
        return self._net_record

    def record_apply_result(self, net_record: NetworkInterventionRecord) -> bool:
        """Record the backend's apply outcome. True iff the rule is active."""
        if net_record.status == NetworkInterventionStatus.APPLIED:
            self.record.applied = True
            self.record.phase = LifecyclePhase.APPLIED
            return True
        self.record.phase = LifecyclePhase.ABORTED
        self.record.add_failure(
            FailureCode.INTERVENTION_FAILURE,
            f"apply failed (status={net_record.status.value}): {net_record.notes}",
        )
        return False

    # ------------------------------------------------------------------
    # Phase 4: verify (bookkeeping only)
    # ------------------------------------------------------------------

    def record_verify_result(self, net_record: NetworkInterventionRecord) -> bool:
        """
        Record the backend's verification outcome.

        ``verified`` is True only when the backend actually measured the added
        delay (``precision_check_pass is True``).  A dry-run backend measures
        nothing: the phase advances (so the pipeline can be exercised) but
        ``verified`` stays False and the note says so.
        """
        if self.record.phase != LifecyclePhase.APPLIED:
            return False
        self.record.t_verify = time.time()
        if net_record.status == NetworkInterventionStatus.VERIFIED:
            measured = net_record.precision_check_pass is True
            self.record.verified = measured
            self.record.phase = LifecyclePhase.VERIFIED
            if not measured:
                note = "verification NOT MEASURED"
                if not self.dry_run:
                    self.record.add_failure(FailureCode.INTERVENTION_NOT_VERIFIED, note)
                else:
                    self.record.notes = (
                        (self.record.notes + "; " if self.record.notes else "")
                        + "DRY_RUN: " + note + "."
                    )
            return measured or self.dry_run
        self.record.phase = LifecyclePhase.ABORTED
        self.record.add_failure(
            FailureCode.INTERVENTION_NOT_VERIFIED,
            f"measured verification failed (status={net_record.status.value}): "
            f"{net_record.notes}",
        )
        return False

    # ------------------------------------------------------------------
    # Phase 5: observe
    # ------------------------------------------------------------------

    def observe(
        self,
        collect_fn,
        duration_s: float = 30.0,
        services: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        OBSERVE: Collect post-intervention metrics for duration_s seconds.

        collect_fn: callable(services: List[str], window_s: float) → dict
            Expected to return {service_id: DataFrame(time, value)} or equivalent.

        Returns the collected observation summary.
        Records timestamps for CID computation.
        """
        if self.record.phase not in (LifecyclePhase.VERIFIED,):
            return {}

        self.record.t_observe_start = time.time()

        try:
            services = list(services) if services else [self.candidate.service_id]
            observations = collect_fn(services=services, window_s=duration_s)
        except Exception as exc:
            self.record.add_failure(
                FailureCode.TELEMETRY_FAILURE,
                f"observe() collection failed: {exc}"
            )
            observations = {}

        self.record.t_observe_end = time.time()
        self.record.post_observation_summary = {
            "duration_s": duration_s,
            "services_observed": list(observations.keys()),
            "n_series": len(observations),
        }
        self.record.phase = LifecyclePhase.OBSERVING
        return observations

    # ------------------------------------------------------------------
    # Phase 6: rollback (bookkeeping only)
    # ------------------------------------------------------------------

    def record_rollback_result(self, rolled_back_verified: bool) -> bool:
        """
        Record the outcome of the executor's rollback.

        ``rolled_back`` becomes True only if the backend verified the device
        state equals the pre-apply snapshot (or nothing was ever applied).
        """
        self.record.t_rollback = time.time()
        if rolled_back_verified:
            self.record.rolled_back = True
            if self.record.phase != LifecyclePhase.ABORTED:
                self.record.phase = LifecyclePhase.ROLLED_BACK
            return True
        self.record.rolled_back = False
        self.record.add_failure(
            FailureCode.SAFETY_ABORT,
            "rollback NOT verified. tc rule may still be active. "
            "Kill switch tripped; operator action required.",
        )
        self.record.phase = LifecyclePhase.ABORTED
        return False

    # ------------------------------------------------------------------
    # Phase 7: finalize
    # ------------------------------------------------------------------

    def finalize(self) -> InterventionLifecycleRecord:
        """
        FINALIZE: Mark the lifecycle complete and return the full record.

        Validates that rollback was performed before finalizing.
        Returns the InterventionLifecycleRecord for attachment to RIFTRunRecord.
        """
        self.record.t_finalize = time.time()

        if not self.record.rolled_back:
            self.record.add_failure(
                FailureCode.INTERVENTION_FAILURE,
                "finalize() called before rollback(). "
                "Rollback must always be performed before finalizing."
            )

        if self.record.phase not in (LifecyclePhase.ABORTED,):
            self.record.phase = LifecyclePhase.FINALIZED
        self.record.finalized = True
        return self.record
