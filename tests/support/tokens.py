"""Test helper: obtain an AuthorizationToken the same way ProbeExecutor does.

``mint_token`` is only called from ``probe_executor.py`` inside ``src/`` and
``scripts/`` (enforced by tests/unit/test_probe_path_static.py).  Tests may call
it directly to exercise backends in isolation; the token still has to be bound
to an *approved* SafetyAssessment.
"""
from __future__ import annotations

import time
import uuid

from src.rift.intervention.authorization import AuthorizationToken, mint_token
from src.rift.intervention.network_intervention import NetworkInterventionRecord
from src.rift.safety.safety import HardStopReason, SafetyAssessment, SafetyDecision


def approved_assessment(decision: SafetyDecision = SafetyDecision.APPROVED_AUTONOMOUS) -> SafetyAssessment:
    return SafetyAssessment(
        decision=decision, hard_stop_reason=None,
        authorization_level="AUTONOMOUS" if decision == SafetyDecision.APPROVED_AUTONOMOUS else "SUPERVISED",
    )


def denied_assessment() -> SafetyAssessment:
    return SafetyAssessment(
        decision=SafetyDecision.DENIED, hard_stop_reason=HardStopReason.UNAUTHORIZED_TARGET,
        authorization_level="DENIED",
    )


def make_record(
    dest: str = "10.200.0.2", control: str = "10.200.0.3", iface: str = "eth0",
    latency_ms: float = 100.0, jitter_ms: float = 5.0, loss: float = 0.0, handle: str = "1:",
) -> NetworkInterventionRecord:
    return NetworkInterventionRecord(
        record_id=str(uuid.uuid4()), source_service="svc-src", destination_service="svc-dst",
        destination_ip=dest, interface=iface, latency_ms=latency_ms, jitter_ms=jitter_ms,
        packet_loss_pct=loss, tc_handle=handle, tc_parent="1:", control_ip=control,
    )


def fake_netns_id(namespace: str) -> str:
    """What FakeKernel reports for ``stat -L -c %i /var/run/netns/<namespace>``."""
    path = f"/var/run/netns/{namespace}"
    return str(4026532000 + (sum(map(ord, path)) % 900))


def token_for(record: NetworkInterventionRecord, namespace: str, max_lifetime_s: float = 60.0,
              validity_s: float = 60.0, now: float = None, backend=None,
              budget_id: str = "inc-test") -> AuthorizationToken:
    """Mint like ProbeExecutor does; ``backend`` supplies the namespace id (default: FakeKernel's)."""
    record.budget_id = budget_id
    record.ttl_s = max_lifetime_s
    netns_id = backend.netns_identifier() if backend is not None else fake_netns_id(namespace)
    return mint_token(
        approved_assessment(), record, "lc-test", namespace,
        max_lifetime_s=max_lifetime_s, validity_s=validity_s, now=now,
        netns_id=netns_id, budget_id=budget_id,
    )
