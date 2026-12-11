# Ground-Truth Harness Fault Injection

The modules in `harness/faults/` belong strictly to the **sealed ground-truth harness** used for generating benchmark datasets and controlling fault scenarios during testbed preparation.

## Isolation Invariant
- **Sealed Ground-Truth Only**: These fault injection drivers (including `kubectl` and `stress-ng` process launchers) are part of the external testbed harness.
- **Runtime Isolation**: These modules must **NEVER** be imported by the RIFT runtime or executor packages (`src/rift/**`, `scripts/stage4_intervention_orchestrator.py`).
- **Runtime Interventions**: The RIFT runtime performs interventions exclusively through `ProbeExecutor` and `LinuxTcNetemBackend` (via single-use HMAC token authorization), never through harness-side fault injectors.
