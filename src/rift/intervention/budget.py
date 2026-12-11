"""Per-incident probe budget (count + cumulative duration), enforced by ProbeExecutor.

The ledger belongs to the executor, not to the method that requests probes, so a
caller cannot obtain more probes by re-planning.  An optional ``path`` persists
the ledger as JSON so that a restarted process (or a second executor built over
the same file) continues the same incident's account.

* ``reserve`` is called after authorisation and before apply.  It consumes one
  probe slot immediately (attempts count, not only successes) and refuses if the
  planned duration does not fit in the remaining duration budget.
* ``commit`` charges the *actual* elapsed wall time of the probe.
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from typing import Dict, Optional


class BudgetExhausted(RuntimeError):
    pass


@dataclass(frozen=True)
class ProbeBudget:
    max_probes: int
    max_duration_s: float

    def __post_init__(self) -> None:
        if self.max_probes < 0 or self.max_duration_s < 0:
            raise ValueError("budget values must be >= 0")


class BudgetLedger:
    def __init__(self, budget: ProbeBudget, path: Optional[str] = None):
        self.budget = budget
        self.path = path
        self._lock = threading.Lock()
        self._acct: Dict[str, Dict[str, float]] = {}
        if path and os.path.exists(path):
            with open(path) as f:
                self._acct = json.load(f)

    def _a(self, incident_id: str) -> Dict[str, float]:
        return self._acct.setdefault(incident_id, {"probes": 0, "duration_s": 0.0})

    def _save(self) -> None:
        if not self.path:
            return
        tmp = f"{self.path}.tmp"
        with open(tmp, "w") as f:
            json.dump(self._acct, f, sort_keys=True)
        os.replace(tmp, self.path)

    def used(self, incident_id: str) -> Dict[str, float]:
        with self._lock:
            return dict(self._a(incident_id))

    def reserve(self, incident_id: str, planned_duration_s: float) -> None:
        if planned_duration_s < 0:
            raise ValueError("planned_duration_s must be >= 0")
        with self._lock:
            a = self._a(incident_id)
            if a["probes"] + 1 > self.budget.max_probes:
                raise BudgetExhausted(
                    f"incident {incident_id!r}: probe count budget "
                    f"{self.budget.max_probes} exhausted"
                )
            if a["duration_s"] + planned_duration_s > self.budget.max_duration_s:
                raise BudgetExhausted(
                    f"incident {incident_id!r}: duration budget "
                    f"{self.budget.max_duration_s:.1f}s would be exceeded "
                    f"(used {a['duration_s']:.1f}s + planned {planned_duration_s:.1f}s)"
                )
            a["probes"] += 1
            self._save()

    def commit(self, incident_id: str, actual_duration_s: float) -> None:
        with self._lock:
            self._a(incident_id)["duration_s"] += max(0.0, actual_duration_s)
            self._save()
