"""Intervention validity checks (docs/intervention_semantics.md §E.6), computed for real.

Replaces the literal ``True`` values the end-to-end runner used for
``clean_window``, ``concurrent_event_free`` and ``recovery_confirmed``.

Every check returns a ``CheckResult`` with status

* ``PASS``             — computed from data and satisfied
* ``FAIL``             — computed from data and violated
* ``NOT_COMPUTABLE``   — the inputs needed to compute it are missing

``ValidityReport.valid`` is True only if every check is ``PASS``.  A
``NOT_COMPUTABLE`` check therefore fails closed: the probe is excluded from
CID/attribution and the pipeline ABSTAINs with the reason recorded.

What each check does (and does not) establish
---------------------------------------------
clean_window
    Every observed service outside ``{X} ∪ Desc(X)`` (X = intervened service,
    descendants in the supplied graph) must show a post-window mean within
    ``theta`` baseline standard deviations of its baseline mean
    (``|mean_post - mean_base| / std_base <= theta``).  Needs >= ``min_points``
    baseline and post samples and a non-degenerate baseline std for each such
    service.  This is a side-effect detector in the sense of E.6; it is not a
    statistical test with a controlled error rate.
concurrent_event_free
    Requires an *event source* (``concurrent_events(t_start, t_end, margin_s)``).
    ``SyntheticEventSource`` (always empty) is only for synthetic/dry-run
    telemetry and is reported with ``evidence=False``.  For live telemetry
    without a configured event source the check is NOT_COMPUTABLE.
recovery_confirmed
    Network-level only: the backend verified that the device's tc state equals
    the pre-apply snapshot after rollback.  The metric-level "X returns to
    baseline within 120 s" criterion of E.6 is NOT implemented.  For a dry-run
    backend this is a simulation and is reported with ``evidence=False``.
"""
from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence, Tuple

import networkx as nx
import numpy as np

PASS = "PASS"
FAIL = "FAIL"
NOT_COMPUTABLE = "NOT_COMPUTABLE"


@dataclass
class CheckResult:
    name: str
    status: str
    detail: str = ""
    evidence: bool = True   # False => value is not backed by real measurement

    @property
    def passed(self) -> bool:
        return self.status == PASS


@dataclass
class ValidityReport:
    checks: Dict[str, CheckResult] = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks.values())

    @property
    def failing(self) -> List[CheckResult]:
        return [c for c in self.checks.values() if not c.passed]

    def reason(self) -> str:
        return "; ".join(f"{c.name}={c.status}: {c.detail}" for c in self.failing)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "checks": {
                k: {"status": c.status, "detail": c.detail, "evidence": c.evidence}
                for k, c in self.checks.items()
            },
        }


# ---------------------------------------------------------------------------
# clean_window
# ---------------------------------------------------------------------------

def baseline_stats_from(
    baseline_metrics: Optional[Mapping[str, Any]],
    incident_metrics: Mapping[str, Any],
) -> Dict[str, Tuple[float, float, int]]:
    """(mean, std, n) per service: caller-supplied baseline, else first half of the
    incident window (the same convention as the runner's default baselines)."""
    out: Dict[str, Tuple[float, float, int]] = {}
    for svc, df in incident_metrics.items():
        if baseline_metrics and svc in baseline_metrics:
            vals = np.asarray(baseline_metrics[svc]["value"].values, dtype=float)
        else:
            v = np.asarray(df["value"].values, dtype=float)
            vals = v[: max(1, len(v) // 2)]
        vals = vals[np.isfinite(vals)]
        std = float(np.std(vals, ddof=1)) if len(vals) > 1 else float("nan")
        out[svc] = (float(np.mean(vals)) if len(vals) else float("nan"), std, int(len(vals)))
    return out


def clean_window(
    intervened: str,
    post_metrics: Mapping[str, Any],
    baseline_stats: Mapping[str, Tuple[float, float, int]],
    graph: nx.DiGraph,
    theta: float = 3.0,
    min_points: int = 3,
) -> CheckResult:
    desc = nx.descendants(graph, intervened) if intervened in graph else set()
    exempt = {intervened} | set(desc)
    checked: List[str] = []
    for svc in sorted(post_metrics):
        if svc in exempt:
            continue
        mean_b, std_b, n_b = baseline_stats.get(svc, (float("nan"), float("nan"), 0))
        post = np.asarray(post_metrics[svc]["value"].values, dtype=float)
        post = post[np.isfinite(post)]
        if n_b < min_points or len(post) < min_points or not math.isfinite(std_b) or std_b <= 1e-12:
            return CheckResult(
                "clean_window", NOT_COMPUTABLE,
                f"service {svc!r}: need >= {min_points} baseline and post samples and "
                f"non-degenerate baseline std (n_base={n_b}, n_post={len(post)}, std={std_b})",
            )
        z = abs(float(np.mean(post)) - mean_b) / std_b
        checked.append(svc)
        if z > theta:
            return CheckResult(
                "clean_window", FAIL,
                f"non-descendant {svc!r} shifted by {z:.2f} sigma (> {theta}) during probe of "
                f"{intervened!r}",
            )
    return CheckResult(
        "clean_window", PASS,
        f"{len(checked)} non-descendant service(s) within {theta} sigma of baseline: {checked}",
    )


# ---------------------------------------------------------------------------
# concurrent events
# ---------------------------------------------------------------------------

class EventSource(Protocol):
    is_evidence: bool

    def concurrent_events(self, t_start: float, t_end: float, margin_s: float) -> List[Dict[str, Any]]: ...


class SyntheticEventSource:
    """Always reports no events. NOT evidence; only for synthetic/dry-run telemetry."""

    is_evidence = False

    def concurrent_events(self, t_start, t_end, margin_s):  # noqa: D401
        return []


class PrometheusEventSource:
    """Counts events via configured PromQL queries.

    ``queries`` maps an event name to a PromQL template containing ``{window}``
    (e.g. ``"sum(changes(kube_pod_container_status_restarts_total[{window}]))"``,
    ``"sum(changes(kube_deployment_status_observed_generation[{window}]))"``).
    The query is an instant query evaluated at ``t_end + margin_s``; a result > 0
    counts as a concurrent event; an unreadable query makes the check
    NOT_COMPUTABLE (the exception propagates to ``concurrent_event_free``).
    """

    is_evidence = True

    def __init__(self, endpoint: str, queries: Mapping[str, str], timeout_s: float = 5.0):
        if not queries:
            raise ValueError("PrometheusEventSource requires at least one event query")
        self.endpoint = endpoint.rstrip("/")
        self.queries = dict(queries)
        self.timeout_s = timeout_s

    def concurrent_events(self, t_start, t_end, margin_s):
        window = f"{int(max(1.0, (t_end - t_start) + 2 * margin_s))}s"
        events: List[Dict[str, Any]] = []
        for name, tmpl in self.queries.items():
            q = tmpl.replace("{window}", window)
            url = f"{self.endpoint}/api/v1/query?" + urllib.parse.urlencode(
                {"query": q, "time": f"{t_end + margin_s:.3f}"}
            )
            with urllib.request.urlopen(url, timeout=self.timeout_s) as resp:  # noqa: S310
                body = json.loads(resp.read().decode("utf-8"))
            if body.get("status") != "success":
                raise ValueError(f"event query {name!r} failed: {body.get('error')}")
            vals = [float(r["value"][1]) for r in body["data"]["result"]]
            if not vals:
                raise ValueError(f"event query {name!r} returned no series")
            if max(vals) > 0:
                events.append({"name": name, "value": max(vals)})
        return events


def concurrent_event_free(
    event_source: Optional[EventSource],
    t_start: float,
    t_end: float,
    margin_s: float = 30.0,
) -> CheckResult:
    if event_source is None:
        return CheckResult(
            "concurrent_event_free", NOT_COMPUTABLE,
            "no event source configured for this telemetry source",
        )
    try:
        events = event_source.concurrent_events(t_start, t_end, margin_s)
    except Exception as exc:  # noqa: BLE001
        return CheckResult("concurrent_event_free", NOT_COMPUTABLE, f"event query failed: {exc}")
    evidence = bool(getattr(event_source, "is_evidence", True))
    if events:
        return CheckResult(
            "concurrent_event_free", FAIL,
            f"{len(events)} concurrent event(s) within +/-{margin_s}s: {events}", evidence,
        )
    return CheckResult(
        "concurrent_event_free", PASS,
        "no concurrent events" + ("" if evidence else " (SYNTHETIC source: not evidence)"),
        evidence,
    )


# ---------------------------------------------------------------------------
# recovery
# ---------------------------------------------------------------------------

def recovery_confirmed(rollback_verified: Optional[bool], simulated: bool) -> CheckResult:
    if rollback_verified is None:
        return CheckResult("recovery_confirmed", NOT_COMPUTABLE, "rollback result unknown")
    if not rollback_verified:
        return CheckResult("recovery_confirmed", FAIL, "post-rollback tc state != pre-apply snapshot")
    return CheckResult(
        "recovery_confirmed", PASS,
        "network-level: tc state equals snapshot after rollback"
        + (" (SIMULATED by dry-run backend: not evidence)" if simulated else "")
        + "; metric-level recovery (E.6) not implemented",
        evidence=not simulated,
    )
