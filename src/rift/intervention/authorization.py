"""Authorization tokens for the live probe path.

A backend ``apply`` must be given an ``AuthorizationToken`` that

* was minted by ``mint_token`` from an *approved* ``SafetyAssessment``,
* is bound (HMAC-SHA256 under a per-process random key) to the exact record
  parameters it authorises: record id, network-namespace label AND kernel
  namespace identifier (inode), device, destination IP, latency/jitter/loss,
  rule TTL (max lifetime) and the probe-budget id it was reserved against,
* was minted by THIS process (per-process key + issuer pid),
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
import os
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
    netns_id: str
    interface: str
    destination_ip: str
    latency_ms: float
    jitter_ms: float
    packet_loss_pct: float
    max_lifetime_s: float
    budget_id: str
    authorization_level: str
    issuer_pid: int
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
    *,
    netns_id: str,
    budget_id: str,
) -> AuthorizationToken:
    """Mint a token. Raises AuthorizationError unless the assessment approves.

    ``netns_id`` is the kernel identifier (inode) of the target network namespace as
    reported by the backend that will consume the token; ``budget_id`` is the
    probe-budget reservation key.  The record must already carry the same
    ``budget_id`` and ``ttl_s`` so that later tampering with the record is detected.
    """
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
    if not netns_id or not budget_id:
        raise AuthorizationError("netns_id and budget_id are required")
    if getattr(record, "budget_id", None) != budget_id or float(getattr(record, "ttl_s", 0.0)) != float(max_lifetime_s):
        raise AuthorizationError("record budget_id/ttl_s do not match the values being authorised")
    t = time.time() if now is None else now
    fields = {
        "token_id": secrets.token_hex(16),
        "lifecycle_id": lifecycle_id,
        "record_id": record.record_id,
        "namespace": namespace,
        "netns_id": str(netns_id),
        "interface": record.interface,
        "destination_ip": record.destination_ip,
        "latency_ms": float(record.latency_ms),
        "jitter_ms": float(record.jitter_ms),
        "packet_loss_pct": float(record.packet_loss_pct),
        "max_lifetime_s": float(max_lifetime_s),
        "budget_id": budget_id,
        "authorization_level": assessment.authorization_level,
        "issuer_pid": os.getpid(),
        "issued_at": t,
        "expires_at": t + validity_s,
    }
    return AuthorizationToken(signature=_sign(fields), **fields)


def verify_and_consume(
    token: Optional[AuthorizationToken],
    record,
    namespace: str,
    now: Optional[float] = None,
    *,
    netns_id: str,
) -> AuthorizationToken:
    """Validate ``token`` for ``record``; mark it used. Raises AuthorizationError.

    ``netns_id`` must be the backend's OWN reading of the target namespace identifier,
    never a value taken from the token or the caller.  Nothing is consumed on failure.
    """
    if not isinstance(token, AuthorizationToken):
        raise AuthorizationError("apply requires an AuthorizationToken from ProbeExecutor")
    if not hmac.compare_digest(token.signature, _sign(_unsigned_fields(token))):
        raise AuthorizationError("token signature invalid")
    if token.issuer_pid != os.getpid():
        raise AuthorizationError("token was minted by another process")
    t = time.time() if now is None else now
    if t > token.expires_at:
        raise AuthorizationError("token expired")
    bound = {
        "record_id": record.record_id,
        "namespace": namespace,
        "netns_id": str(netns_id),
        "interface": record.interface,
        "destination_ip": record.destination_ip,
        "latency_ms": float(record.latency_ms),
        "jitter_ms": float(record.jitter_ms),
        "packet_loss_pct": float(record.packet_loss_pct),
        "max_lifetime_s": float(getattr(record, "ttl_s", 0.0)),
        "budget_id": getattr(record, "budget_id", ""),
    }
    for k, v in bound.items():
        if getattr(token, k) != v:
            raise AuthorizationError(f"token not valid for this record ({k} mismatch)")
    with _LOCK:
        if token.token_id in _CONSUMED:
            raise AuthorizationError("token already used")
        _CONSUMED.add(token.token_id)
    return token
