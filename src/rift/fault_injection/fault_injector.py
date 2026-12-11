"""RIFT Fault Injection Definitions and Runtime Stub — Phase 3.5D / Recovery P1b.

Runtime interface and stub for fault injection data structures.
Actual cluster fault execution is isolated in the sealed ground-truth test
harness (`harness/faults/`).

Live interventions in the RIFT runtime execute exclusively through
`ProbeExecutor` and verified network backends.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

from src.rift.intervention.network_intervention import LivePathDisabledError

# ---------------------------------------------------------------------------
# Manifest constants (must match datasets/rift_faults/manifest.json exactly)
# ---------------------------------------------------------------------------
MANIFEST_SEED: int = 42
MANIFEST_SPLIT_DEVELOPMENT: int = 50
MANIFEST_SPLIT_VALIDATION: int = 18
MANIFEST_SPLIT_HELD_OUT_TEST: int = 15
_MANIFEST_PATH = (
    Path(__file__).resolve().parents[3] / "datasets" / "rift_faults" / "manifest.json"
)


def _verify_manifest_split() -> None:
    """Verify manifest split counts match the frozen constants."""
    if not _MANIFEST_PATH.exists():
        return
    with _MANIFEST_PATH.open() as fh:
        manifest = json.load(fh)
    split_counts = manifest.get("split_counts", {})
    errors: List[str] = []
    if manifest.get("seed") != MANIFEST_SEED:
        errors.append(
            f"manifest seed {manifest.get('seed')} != expected {MANIFEST_SEED}"
        )
    if split_counts.get("DEVELOPMENT") != MANIFEST_SPLIT_DEVELOPMENT:
        errors.append(
            f"DEVELOPMENT count {split_counts.get('DEVELOPMENT')} != {MANIFEST_SPLIT_DEVELOPMENT}"
        )
    if split_counts.get("VALIDATION") != MANIFEST_SPLIT_VALIDATION:
        errors.append(
            f"VALIDATION count {split_counts.get('VALIDATION')} != {MANIFEST_SPLIT_VALIDATION}"
        )
    if split_counts.get("HELD_OUT_TEST") != MANIFEST_SPLIT_HELD_OUT_TEST:
        errors.append(
            f"HELD_OUT_TEST count {split_counts.get('HELD_OUT_TEST')} != {MANIFEST_SPLIT_HELD_OUT_TEST}"
        )
    if errors:
        raise RuntimeError(
            "RIFT manifest split mismatch — the dataset has changed or constants "
            "are incorrect. Fix before proceeding:\n" + "\n".join(errors)
        )


_verify_manifest_split()


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class FaultType(str, Enum):
    NETWORK_LATENCY = "NETWORK_LATENCY"
    PACKET_LOSS = "PACKET_LOSS"
    SERVICE_DEGRADATION = "SERVICE_DEGRADATION"
    RESOURCE_CONTENTION = "RESOURCE_CONTENTION"
    QUEUEING = "QUEUEING"
    DEPENDENCY_FAILURE = "DEPENDENCY_FAILURE"
    MULTI_CAUSE = "MULTI_CAUSE"
    CONFOUNDED = "CONFOUNDED"


class FaultInjectionStatus(str, Enum):
    PENDING = "PENDING"
    INJECTED = "INJECTED"
    VERIFIED = "VERIFIED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    ROLLED_BACK = "ROLLED_BACK"
    ABORTED = "ABORTED"
    DRY_RUN = "DRY_RUN"


class SplitLabel(str, Enum):
    DEVELOPMENT = "DEVELOPMENT"
    VALIDATION = "VALIDATION"
    HELD_OUT_TEST = "HELD_OUT_TEST"


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class FaultScenario:
    """Parsed representation of a single fault scenario from the benchmark."""
    fault_id: str
    scenario_id: str
    fault_type: FaultType
    target_service: str
    injection_time_s: float
    duration_s: float
    expected_causal_mechanism: str
    expected_affected_services: List[str]
    ground_truth_root_cause: str
    whether_confounded: bool
    whether_multi_cause: bool
    expected_identifiability_state: str
    split: SplitLabel
    target_ip: Optional[str] = None
    interface: Optional[str] = None
    latency_ms: Optional[float] = None
    jitter_ms: Optional[float] = None
    packet_loss_pct: Optional[float] = None


@dataclass
class FaultInjectionRecord:
    """Audit record for one fault injection attempt."""
    fault_id: str
    scenario_id: str
    injected_at: Optional[float]
    verified_at: Optional[float]
    injection_verified: bool
    verification_method: str
    measured_delta: Optional[float]
    expected_delta: Optional[float]
    rollback_at: Optional[float]
    status: FaultInjectionStatus
    record_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    notes: str = ""
    network_record_id: Optional[str] = None


# ---------------------------------------------------------------------------
# FaultInjector Stub
# ---------------------------------------------------------------------------

class FaultInjector:
    """Runtime stub for FaultInjector.

    In the runtime, live fault injection is disabled. Live interventions
    must be executed via ProbeExecutor. Ground-truth benchmark faults
    are isolated in `harness.faults`.
    """

    def __init__(
        self,
        dry_run: bool = True,
        allow_held_out: bool = False,
    ) -> None:
        self.dry_run = dry_run
        self.allow_held_out = allow_held_out
        self._active_records: Dict[str, FaultInjectionRecord] = {}

    def inject(
        self,
        scenario: FaultScenario,
        namespace: str,
    ) -> FaultInjectionRecord:
        """Process scenario in dry-run mode or raise LivePathDisabledError."""
        if (
            scenario.split == SplitLabel.HELD_OUT_TEST
            and not self.allow_held_out
        ):
            raise ValueError(
                f"Refusing to inject fault '{scenario.fault_id}': scenario is in "
                "HELD_OUT_TEST split. Test-set scenarios MUST NOT be used during "
                "tuning. Set allow_held_out=True only for final evaluation."
            )

        if not self.dry_run:
            raise LivePathDisabledError(
                "FaultInjector in runtime cannot apply live faults; live interventions "
                "must use ProbeExecutor with LinuxTcNetemBackend. Benchmark harness faults "
                "belong to harness.faults."
            )

        record = FaultInjectionRecord(
            fault_id=scenario.fault_id,
            scenario_id=scenario.scenario_id,
            injected_at=time.time(),
            verified_at=None,
            injection_verified=False,
            verification_method="DRY_RUN",
            measured_delta=None,
            expected_delta=scenario.latency_ms or scenario.packet_loss_pct or 0.0,
            rollback_at=None,
            status=FaultInjectionStatus.DRY_RUN,
            network_record_id=str(uuid.uuid4()),
            notes=f"{scenario.fault_type.value} DRY_RUN (no execution in runtime)",
        )
        self._active_records[record.record_id] = record
        return record

    def verify_injection(self, record: FaultInjectionRecord) -> bool:
        """Stub verification."""
        record.injection_verified = False
        record.notes += " [verify_injection: dry_run or runtime stub — NOT verified]"
        return False

    def rollback(self, record: FaultInjectionRecord) -> bool:
        """Stub rollback."""
        record.rollback_at = time.time()
        record.status = FaultInjectionStatus.ROLLED_BACK
        self._active_records.pop(record.record_id, None)
        return True
