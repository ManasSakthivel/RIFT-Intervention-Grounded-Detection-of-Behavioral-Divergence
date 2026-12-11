"""Authorization tokens for the live probe path.

A backend ``apply`` must be given an ``AuthorizationToken`` that

* was minted by ``mint_token`` from an *approved* ``SafetyAssessment``,
* is bound (HMAC-SHA256 under a per-process random key) to the exact record
  parameters it authorises (record id, namespace, interface, destination,
  latency/jitter/loss, maximum rule lifetime),
* has not expired, and
* has not been used before (single use).

``mint_token`` must only be called from ``probe_executor.py``; this is enforced
statically by ``tests/unit/test_probe_path_static.py``.  The HMAC key lives in
this module only, so a token cannot be forged by constructing the dataclass.
This is a software guard against accidental bypass, not a defence against a
malicious in-process caller.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

from src.rift.safety.safety import SafetyAssessment, SafetyDecision

_KEY = secrets.token_bytes(32)
_LOCK = threading.Lock()
_CONSUMED: set = set()

_APPROVED = (SafetyDecision.APPROVED_AUTONOMOUS, SafetyDecision.APPROVED_SUPERVISED)


class AuthorizationError(PermissionError):
    """Backend apply attempted without a valid authorisation token."""


@dataclass(frozen=True)
class AuthorizationToken:
    token_id: str
    lifecycle_id: str
    record_id: str
    namespace: str
    interface: str
    destination_ip: str
    latency_ms: float
    jitter_ms: float
    packet_loss_pct: float
    max_lifetime_s: float
    authorization_level: str
    issued_at: float
    expires_at: float
    signature: str


def _payload(fields: Dict[str, Any]) -> bytes:
    return json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()


def _sign(fields: Dict[str, Any]) -> str:
    return hmac.new(_KEY, _payload(fields), hashlib.sha256).hexdigest()


def _unsigned_fields(tok: AuthorizationToken) -> Dict[str, Any]:
    d = {k: getattr(tok, k) for k in tok.__dataclass_fields__ if k != "signature"}
    return d


def mint_token(
    assessment: SafetyAssessment,
    record,
    lifecycle_id: str,
    namespace: str,
    max_lifetime_s: float,
    validity_s: float = 60.0,
    now: Optional[float] = None,
) -> AuthorizationToken:
    """Mint a token. Raises AuthorizationError unless the assessment approves."""
    if assessment is None or assessment.decision not in _APPROVED:
        raise AuthorizationError(
            f"cannot mint token: safety decision is "
            f"{getattr(assessment, 'decision', None)!r}"
        )
    if assessment.hard_stop_reason is not None:
        raise AuthorizationError(
            f"cannot mint token: hard stop {assessment.hard_stop_reason}"
        )
    if max_lifetime_s <= 0:
        raise AuthorizationError("max_lifetime_s must be > 0")
    t = time.time() if now is None else now
    fields = {
        "token_id": secrets.token_hex(16),
        "lifecycle_id": lifecycle_id,
        "record_id": record.record_id,
        "namespace": namespace,
        "interface": record.interface,
        "destination_ip": record.destination_ip,
        "latency_ms": float(record.latency_ms),
        "jitter_ms": float(record.jitter_ms),
        "packet_loss_pct": float(record.packet_loss_pct),
        "max_lifetime_s": float(max_lifetime_s),
        "authorization_level": assessment.authorization_level,
        "issued_at": t,
        "expires_at": t + validity_s,
    }
    return AuthorizationToken(signature=_sign(fields), **fields)


def verify_and_consume(
    token: Optional[AuthorizationToken],
    record,
    namespace: str,
    now: Optional[float] = None,
) -> AuthorizationToken:
    """Validate ``token`` for ``record``; mark it used. Raises AuthorizationError."""
    if not isinstance(token, AuthorizationToken):
        raise AuthorizationError("apply requires an AuthorizationToken from ProbeExecutor")
    if not hmac.compare_digest(token.signature, _sign(_unsigned_fields(token))):
        raise AuthorizationError("token signature invalid")
    t = time.time() if now is None else now
    if t > token.expires_at:
        raise AuthorizationError("token expired")
    bound = {
        "record_id": record.record_id,
        "namespace": namespace,
        "interface": record.interface,
        "destination_ip": record.destination_ip,
        "latency_ms": float(record.latency_ms),
        "jitter_ms": float(record.jitter_ms),
        "packet_loss_pct": float(record.packet_loss_pct),
    }
    for k, v in bound.items():
        if getattr(token, k) != v:
            raise AuthorizationError(f"token not valid for this record ({k} mismatch)")
    with _LOCK:
        if token.token_id in _CONSUMED:
            raise AuthorizationError("token already used")
        _CONSUMED.add(token.token_id)
    return token
