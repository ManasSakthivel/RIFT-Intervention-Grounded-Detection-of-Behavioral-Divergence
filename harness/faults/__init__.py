"""RIFT Ground-Truth Harness Fault Injection Module.

Sealed ground-truth harness for benchmark fault injection (stress-ng, kubectl, etc.).
Must NOT be imported by RIFT runtime or executor packages.
"""
from harness.faults.fault_injector import (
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
