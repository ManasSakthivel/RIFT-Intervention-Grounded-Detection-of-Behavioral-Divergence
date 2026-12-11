"""Unit tests for sealed ground-truth harness fault injector (harness.faults)."""
from __future__ import annotations

import pytest

from harness.faults import (
    FaultInjectionRecord,
    FaultInjectionStatus,
    FaultInjector,
    FaultScenario,
    FaultType,
    SplitLabel,
)


def _sample_scenario(
    fault_type: FaultType = FaultType.SERVICE_DEGRADATION,
    split: SplitLabel = SplitLabel.DEVELOPMENT,
    target_service: str = "cart",
) -> FaultScenario:
    return FaultScenario(
        fault_id="harness-test-01",
        scenario_id="scenario-dev-01",
        fault_type=fault_type,
        target_service=target_service,
        injection_time_s=10.0,
        duration_s=30.0,
        expected_causal_mechanism="CPU saturation causes response slowdown",
        expected_affected_services=["frontend", "checkout"],
        ground_truth_root_cause=target_service,
        whether_confounded=False,
        whether_multi_cause=False,
        expected_identifiability_state="IDENTIFIABLE",
        split=split,
    )


def test_harness_held_out_guard():
    """Harness fault injector refuses HELD_OUT_TEST scenarios unless allowed."""
    injector = FaultInjector(dry_run=True, allow_held_out=False)
    scen = _sample_scenario(split=SplitLabel.HELD_OUT_TEST)
    with pytest.raises(ValueError, match="HELD_OUT_TEST"):
        injector.inject(scen, namespace="rift-eval-test")

    # Allowed when explicitly enabled
    injector_eval = FaultInjector(dry_run=True, allow_held_out=True)
    rec = injector_eval.inject(scen, namespace="rift-eval-test")
    assert rec.status == FaultInjectionStatus.DRY_RUN


def test_harness_service_degradation_dry_run():
    """Service degradation builds dry-run record and rollback cleans up."""
    injector = FaultInjector(dry_run=True)
    scen = _sample_scenario(fault_type=FaultType.SERVICE_DEGRADATION)
    rec = injector.inject(scen, namespace="rift-eval-dev")

    assert rec.status == FaultInjectionStatus.DRY_RUN
    assert "stress-ng" in rec.notes
    assert rec.injection_verified is False

    # Verification on dry_run returns False
    assert injector.verify_injection(rec) is False

    # Rollback succeeds
    assert injector.rollback(rec) is True
    assert rec.status == FaultInjectionStatus.ROLLED_BACK


def test_harness_resource_contention_dry_run():
    """Resource contention memory pressure injection."""
    injector = FaultInjector(dry_run=True)
    scen = _sample_scenario(fault_type=FaultType.RESOURCE_CONTENTION)
    rec = injector.inject(scen, namespace="rift-eval-dev")

    assert rec.status == FaultInjectionStatus.DRY_RUN
    assert "memory pressure" in rec.notes
    assert injector.rollback(rec) is True


def test_harness_queueing_dry_run():
    """Queueing saturation injection."""
    injector = FaultInjector(dry_run=True)
    scen = _sample_scenario(fault_type=FaultType.QUEUEING)
    rec = injector.inject(scen, namespace="rift-eval-dev")

    assert rec.status == FaultInjectionStatus.DRY_RUN
    assert "QUEUEING" in rec.notes
    assert injector.rollback(rec) is True


def test_harness_multi_cause_and_confounded_aborted():
    """Multi-cause and confounded scenarios are marked aborted with explanation."""
    injector = FaultInjector(dry_run=True)
    scen_multi = _sample_scenario(fault_type=FaultType.MULTI_CAUSE)
    rec_multi = injector.inject(scen_multi, namespace="rift-eval-dev")
    assert rec_multi.status == FaultInjectionStatus.ABORTED

    scen_conf = _sample_scenario(fault_type=FaultType.CONFOUNDED)
    rec_conf = injector.inject(scen_conf, namespace="rift-eval-dev")
    assert rec_conf.status == FaultInjectionStatus.ABORTED
