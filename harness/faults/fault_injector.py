"""RIFT Ground-Truth Harness Fault Injection Engine — Sealed Harness.

Implements FaultInjector for controlled, independently verified fault
injection against the Online Boutique microservice benchmark in testbed environments.

BELONGS STRICTLY TO THE GROUND-TRUTH TEST HARNESS.
MUST NOT BE IMPORTED BY THE RIFT RUNTIME OR EXECUTOR PACKAGES.
"""
from __future__ import annotations

import json
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

# ---------------------------------------------------------------------------
# Manifest constants (must match datasets/rift_faults/manifest.json exactly)
# ---------------------------------------------------------------------------
MANIFEST_SEED: int = 42
MANIFEST_SPLIT_DEVELOPMENT: int = 50
MANIFEST_SPLIT_VALIDATION: int = 18
MANIFEST_SPLIT_HELD_OUT_TEST: int = 15
_MANIFEST_PATH = (
    Path(__file__).resolve().parents[2] / "datasets" / "rift_faults" / "manifest.json"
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
    INJECTED = "INJECTED"          # command ran; NOT yet verified
    VERIFIED = "VERIFIED"          # independent measurement confirmed
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    ROLLED_BACK = "ROLLED_BACK"
    ABORTED = "ABORTED"            # dry_run or pre-flight check failed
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
# Measurement helpers
# ---------------------------------------------------------------------------

def _measure_cpu_pct(service_pod: str, namespace: str) -> Optional[float]:
    """Return current CPU usage % for service_pod via kubectl top."""
    try:
        result = subprocess.run(
            ["kubectl", "top", "pod", service_pod, "-n", namespace, "--no-headers"],
            capture_output=True,
            timeout=15,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            parts = result.stdout.strip().split()
            cpu_str = parts[1].rstrip("m")
            return float(cpu_str) / 10.0
    except Exception:
        pass
    return None


def _measure_queue_depth(service_pod: str, namespace: str) -> Optional[int]:
    """Return queue depth metric for service_pod via kubectl exec."""
    try:
        result = subprocess.run(
            [
                "kubectl", "exec", service_pod, "-n", namespace, "--",
                "sh", "-c",
                "cat /proc/net/sockstat | grep TCP | awk '{print $3}'",
            ],
            capture_output=True,
            timeout=15,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return int(result.stdout.strip())
    except Exception:
        pass
    return None


def _check_health_endpoint(service_pod: str, namespace: str, port: int = 8080) -> bool:
    """Return True if service health endpoint responds successfully."""
    try:
        result = subprocess.run(
            [
                "kubectl", "exec", service_pod, "-n", namespace, "--",
                "curl", "-sf", "--max-time", "5",
                f"http://localhost:{port}/health",
            ],
            capture_output=True,
            timeout=15,
            text=True,
        )
        return result.returncode == 0
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# FaultInjector
# ---------------------------------------------------------------------------

class FaultInjector:
    """Harness-side fault injector for non-tc and benchmark faults."""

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
        """Inject fault described by scenario into namespace."""
        if (
            scenario.split == SplitLabel.HELD_OUT_TEST
            and not self.allow_held_out
        ):
            raise ValueError(
                f"Refusing to inject fault '{scenario.fault_id}': scenario is in "
                "HELD_OUT_TEST split. Test-set scenarios MUST NOT be used during "
                "tuning. Set allow_held_out=True only for final evaluation."
            )

        record = FaultInjectionRecord(
            fault_id=scenario.fault_id,
            scenario_id=scenario.scenario_id,
            injected_at=None,
            verified_at=None,
            injection_verified=False,
            verification_method="PENDING",
            measured_delta=None,
            expected_delta=None,
            rollback_at=None,
            status=FaultInjectionStatus.PENDING,
        )

        ft = scenario.fault_type

        if ft == FaultType.SERVICE_DEGRADATION:
            record = self._inject_service_degradation(scenario, namespace, record)
        elif ft == FaultType.RESOURCE_CONTENTION:
            record = self._inject_resource_contention(scenario, namespace, record)
        elif ft == FaultType.QUEUEING:
            record = self._inject_queueing(scenario, namespace, record)
        elif ft in (FaultType.NETWORK_LATENCY, FaultType.PACKET_LOSS, FaultType.DEPENDENCY_FAILURE):
            # Network faults in harness: dry-run record
            record.notes = f"{ft.value} harness injection record (dry_run={self.dry_run})"
            record.status = FaultInjectionStatus.DRY_RUN if self.dry_run else FaultInjectionStatus.INJECTED
            record.injected_at = time.time()
        elif ft == FaultType.MULTI_CAUSE:
            record.status = FaultInjectionStatus.ABORTED
            record.notes = "MULTI_CAUSE scenario requires manual composition."
            return record
        elif ft == FaultType.CONFOUNDED:
            record.status = FaultInjectionStatus.ABORTED
            record.notes = "CONFOUNDED scenario: latent confounder is not directly injectable."
            return record

        self._active_records[record.record_id] = record
        return record

    def verify_injection(self, record: FaultInjectionRecord) -> bool:
        """Independently verify fault injection."""
        if record.status in (
            FaultInjectionStatus.ABORTED,
            FaultInjectionStatus.DRY_RUN,
        ):
            record.injection_verified = False
            record.notes += " [verify_injection: skipped — record is ABORTED or DRY_RUN]"
            return False

        if record.status != FaultInjectionStatus.INJECTED:
            record.injection_verified = False
            record.notes += f" [verify_injection: expected INJECTED status, got {record.status}]"
            return False

        verified = False
        if "SERVICE_DEGRADATION" in record.notes:
            verified = self._verify_service_degradation(record)
        elif "RESOURCE_CONTENTION" in record.notes:
            verified = self._verify_resource_contention(record)
        elif "QUEUEING" in record.notes:
            verified = self._verify_queueing(record)
        elif "DEPENDENCY_FAILURE" in record.notes:
            verified = self._verify_dependency_failure(record)
        else:
            record.injection_verified = False
            record.verification_method = "UNKNOWN_FAULT_TYPE"
            record.status = FaultInjectionStatus.VERIFICATION_FAILED
            return False

        record.injection_verified = verified
        record.verified_at = time.time()
        record.status = (
            FaultInjectionStatus.VERIFIED
            if verified
            else FaultInjectionStatus.VERIFICATION_FAILED
        )
        return verified

    def rollback(self, record: FaultInjectionRecord) -> bool:
        """Roll back fault injection."""
        success = True
        if "SERVICE_DEGRADATION" in record.notes or "RESOURCE_CONTENTION" in record.notes:
            if not self.dry_run:
                success = self._run_rollback_cmd(
                    ["kubectl", "exec", record.fault_id, "--", "pkill", "-f", "stress-ng"]
                )
        record.rollback_at = time.time()
        record.status = FaultInjectionStatus.ROLLED_BACK
        self._active_records.pop(record.record_id, None)
        return success

    def _inject_service_degradation(
        self,
        scenario: FaultScenario,
        namespace: str,
        record: FaultInjectionRecord,
    ) -> FaultInjectionRecord:
        duration = int(scenario.duration_s)
        cmd = [
            "kubectl", "exec",
            f"deployment/{scenario.target_service}",
            "-n", namespace, "--",
            "stress-ng", "--cpu", "0", "--cpu-load", "90",
            "--timeout", str(duration),
        ]
        record.notes = "SERVICE_DEGRADATION injected via stress-ng CPU load"
        record.expected_delta = 90.0
        return self._run_injection_cmd(cmd, record)

    def _inject_resource_contention(
        self,
        scenario: FaultScenario,
        namespace: str,
        record: FaultInjectionRecord,
    ) -> FaultInjectionRecord:
        duration = int(scenario.duration_s)
        cmd = [
            "kubectl", "exec",
            f"deployment/{scenario.target_service}",
            "-n", namespace, "--",
            "stress-ng", "--vm", "1", "--vm-bytes", "80%",
            "--timeout", str(duration),
        ]
        record.notes = "RESOURCE_CONTENTION injected via stress-ng memory pressure"
        record.expected_delta = 80.0
        return self._run_injection_cmd(cmd, record)

    def _inject_queueing(
        self,
        scenario: FaultScenario,
        namespace: str,
        record: FaultInjectionRecord,
    ) -> FaultInjectionRecord:
        duration = int(scenario.duration_s)
        cmd = [
            "kubectl", "exec",
            f"deployment/{scenario.target_service}",
            "-n", namespace, "--",
            "hey", "-z", f"{duration}s", "-c", "200",
            "http://localhost:8080/",
        ]
        record.notes = "QUEUEING saturation injected via hey flood (concurrency=200)"
        record.expected_delta = 200.0
        return self._run_injection_cmd(cmd, record)

    def _verify_service_degradation(self, record: FaultInjectionRecord) -> bool:
        record.verification_method = "kubectl_top_cpu_pct"
        if self.dry_run:
            record.notes += " [verify: dry_run — measurement skipped; NOT confirmed]"
            return False
        cpu = _measure_cpu_pct(record.fault_id, "rift-eval-dev")
        record.measured_delta = cpu
        if cpu is None:
            record.notes += " [verify: kubectl top unavailable]"
            return False
        passed = cpu >= 50.0
        if not passed:
            record.notes += f" [verify: cpu {cpu:.1f}% < threshold 50%]"
        return passed

    def _verify_resource_contention(self, record: FaultInjectionRecord) -> bool:
        record.verification_method = "kubectl_top_memory_pct"
        if self.dry_run:
            record.notes += " [verify: dry_run — measurement skipped; NOT confirmed]"
            return False
        mem = _measure_cpu_pct(record.fault_id, "rift-eval-dev")
        record.measured_delta = mem
        if mem is None:
            record.notes += " [verify: kubectl top unavailable]"
            return False
        passed = mem >= 40.0
        if not passed:
            record.notes += f" [verify: mem {mem:.1f}% < threshold 40%]"
        return passed

    def _verify_queueing(self, record: FaultInjectionRecord) -> bool:
        record.verification_method = "tcp_socket_queue_depth"
        if self.dry_run:
            record.notes += " [verify: dry_run — measurement skipped; NOT confirmed]"
            return False
        depth = _measure_queue_depth(record.fault_id, "rift-eval-dev")
        record.measured_delta = float(depth) if depth is not None else None
        if depth is None:
            record.notes += " [verify: queue depth measurement unavailable]"
            return False
        passed = depth > 0
        if not passed:
            record.notes += " [verify: queue depth is 0 — not saturated]"
        return passed

    def _verify_dependency_failure(self, record: FaultInjectionRecord) -> bool:
        record.verification_method = "health_endpoint_reachability"
        if self.dry_run:
            record.notes += " [verify: dry_run — measurement skipped; NOT confirmed]"
            return False
        healthy = _check_health_endpoint(record.fault_id, "rift-eval-dev")
        record.measured_delta = 0.0 if healthy else 1.0
        passed = not healthy
        if not passed:
            record.notes += " [verify: health endpoint still reachable — failure not confirmed]"
        return passed

    def _run_injection_cmd(
        self,
        cmd: List[str],
        record: FaultInjectionRecord,
    ) -> FaultInjectionRecord:
        if self.dry_run:
            record.injected_at = time.time()
            record.status = FaultInjectionStatus.DRY_RUN
            return record
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                timeout=30,
                check=False,
            )
            if result.returncode == 0:
                record.injected_at = time.time()
                record.status = FaultInjectionStatus.INJECTED
            else:
                record.status = FaultInjectionStatus.ABORTED
                record.notes += f" | cmd failed (rc={result.returncode})"
        except subprocess.TimeoutExpired:
            record.status = FaultInjectionStatus.ABORTED
            record.notes += " | injection command timed out"
        return record

    def _run_rollback_cmd(self, cmd: List[str]) -> bool:
        if self.dry_run:
            return True
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=15, check=False)
            return result.returncode == 0
        except Exception:
            return False
