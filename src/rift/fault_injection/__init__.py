"""RIFT Fault Injection module — Phase 3.5D / Recovery P1b.

Provides FaultInjector and FaultInjectionRecord stub and data structures.
Sealed ground-truth benchmark execution is isolated in `harness.faults`.
"""

from src.rift.fault_injection.fault_injector import (
    FaultInjectionRecord,
    FaultInjectionStatus,
    FaultInjector,
    FaultScenario,
    FaultType,
    SplitLabel,
    MANIFEST_SEED,
    MANIFEST_SPLIT_DEVELOPMENT,
    MANIFEST_SPLIT_VALIDATION,
    MANIFEST_SPLIT_HELD_OUT_TEST,
)

__all__ = [
    "FaultInjector",
    "FaultInjectionRecord",
    "FaultInjectionStatus",
    "FaultScenario",
    "FaultType",
    "SplitLabel",
    "MANIFEST_SEED",
    "MANIFEST_SPLIT_DEVELOPMENT",
    "MANIFEST_SPLIT_VALIDATION",
    "MANIFEST_SPLIT_HELD_OUT_TEST",
]
