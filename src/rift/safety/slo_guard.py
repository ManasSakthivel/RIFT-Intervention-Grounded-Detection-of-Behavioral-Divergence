"""SLO guard: polls protected SLIs via Prometheus instant queries during a probe.

Configuration (queries and thresholds) is data, not code::

    SLOGuard.from_dict({
        "prometheus_url": "http://127.0.0.1:19090",
        "max_consecutive_unavailable": 0,
        "slis": [
            {"name": "frontend_p99_s", "query": "histogram_quantile(...)",
             "threshold": 1.5, "comparator": "gt"},
        ],
    })

Semantics of one ``poll()``:

* an SLI *breaches* when its value is ``> threshold`` (comparator "gt") or
  ``< threshold`` (comparator "lt"); with several series the worst one is used;
* an SLI is *unavailable* when the query errors, returns no series or NaN;
* the guard is fail-closed: more than ``max_consecutive_unavailable``
  consecutive polls with an unavailable SLI count as an abort condition.
"""
from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

Fetch = Callable[[str], List[float]]  # promql -> list of sample values (one per series)


@dataclass(frozen=True)
class SLISpec:
    name: str
    query: str
    threshold: float
    comparator: str = "gt"

    def __post_init__(self) -> None:
        if self.comparator not in ("gt", "lt"):
            raise ValueError(f"comparator must be 'gt' or 'lt', got {self.comparator!r}")


@dataclass
class SLIReading:
    name: str
    value: Optional[float]
    threshold: float
    comparator: str
    breached: bool
    unavailable: bool
    error: str = ""


@dataclass
class SLOPoll:
    readings: List[SLIReading] = field(default_factory=list)
    consecutive_unavailable: int = 0
    abort_unavailable: bool = False

    @property
    def breaches(self) -> List[SLIReading]:
        return [r for r in self.readings if r.breached]

    @property
    def unavailable(self) -> List[SLIReading]:
        return [r for r in self.readings if r.unavailable]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "readings": [r.__dict__ for r in self.readings],
            "consecutive_unavailable": self.consecutive_unavailable,
            "abort_unavailable": self.abort_unavailable,
        }


def prometheus_instant_fetch(base_url: str, timeout_s: float = 4.0) -> Fetch:
    """Fetch implementation for the Prometheus HTTP API (/api/v1/query)."""
    base = base_url.rstrip("/")

    def fetch(promql: str) -> List[float]:
        url = f"{base}/api/v1/query?" + urllib.parse.urlencode({"query": promql})
        with urllib.request.urlopen(url, timeout=timeout_s) as resp:  # noqa: S310
            body = json.loads(resp.read().decode("utf-8"))
        if body.get("status") != "success":
            raise ValueError(f"prometheus status={body.get('status')} error={body.get('error')}")
        return [float(r["value"][1]) for r in body.get("data", {}).get("result", [])]

    return fetch


class SLOGuard:
    def __init__(
        self,
        slis: Sequence[SLISpec],
        fetch: Fetch,
        max_consecutive_unavailable: int = 0,
    ):
        if not slis:
            raise ValueError("SLOGuard requires at least one SLI (fail closed)")
        self.slis = list(slis)
        self._fetch = fetch
        self.max_consecutive_unavailable = max_consecutive_unavailable
        self._consecutive_unavailable = 0

    @classmethod
    def from_dict(cls, cfg: Dict[str, Any], fetch: Optional[Fetch] = None) -> "SLOGuard":
        slis = [SLISpec(**s) for s in cfg["slis"]]
        f = fetch or prometheus_instant_fetch(cfg["prometheus_url"], cfg.get("timeout_s", 4.0))
        return cls(slis, f, int(cfg.get("max_consecutive_unavailable", 0)))

    def poll(self) -> SLOPoll:
        readings: List[SLIReading] = []
        any_unavail = False
        for s in self.slis:
            try:
                vals = [v for v in self._fetch(s.query) if v == v and not math.isinf(v)]
            except Exception as exc:  # network, JSON, prometheus error
                readings.append(SLIReading(s.name, None, s.threshold, s.comparator, False, True, str(exc)))
                any_unavail = True
                continue
            if not vals:
                readings.append(SLIReading(s.name, None, s.threshold, s.comparator, False, True, "no data"))
                any_unavail = True
                continue
            v = max(vals) if s.comparator == "gt" else min(vals)
            breached = v > s.threshold if s.comparator == "gt" else v < s.threshold
            readings.append(SLIReading(s.name, v, s.threshold, s.comparator, breached, False))
        self._consecutive_unavailable = self._consecutive_unavailable + 1 if any_unavail else 0
        return SLOPoll(
            readings=readings,
            consecutive_unavailable=self._consecutive_unavailable,
            abort_unavailable=self._consecutive_unavailable > self.max_consecutive_unavailable,
        )
