"""Exceptions shared by the probe execution path (kept import-light on purpose)."""
from __future__ import annotations


class RollbackFailedError(RuntimeError):
    """Rollback could not be verified. The kill switch has been tripped.

    ``ProbeExecutor`` attaches the failed ``ProbeOutcome`` as ``exc.outcome``.
    """
