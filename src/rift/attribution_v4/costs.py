"""Cost-aware intervention selection from MEASURED costs (v4).

Cost table JSON (artifacts/v4/costs/measured_costs.json), schema_version 1:
  {"schema_version": 1,
   "source_runs": ["<run artifact path>", ...],
   "entries": [{"intervention_type": str, "service": str, "n_runs": int,
                "latency_slo_impact_ms": float,   # mean SLO-latency delta caused
                "duration_s": float,              # mean intervention duration
                "rollback_s": float,              # mean time to restore
                "unsafe_events": int,             # total observed unsafe events
                "unsafe_event_rate": float}]}     # unsafe_events / n_runs
Per-run live artifact (input to build_cost_table), one JSON object per run:
  {"intervention_type","service","slo_latency_delta_ms","duration_s",
   "rollback_s","unsafe_events"}  (list or single object per file).

An empty/missing table never silently uses constants: select_by_eig_per_cost
falls back to EIG-only ranking and sets flags ["costs_unmeasured"].
Wraps rift.optimizer.cost_model.InterventionCost (reuses its `eig` and
`authorized` fields); does not reimplement EIG.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from rift.optimizer.cost_model import InterventionCost

SCHEMA_VERSION = 1
_FIELDS = ("latency_slo_impact_ms", "duration_s", "rollback_s")


def build_cost_table(run_files: Iterable[str]) -> Dict[str, Any]:
    """Aggregate per-run live artifacts into a cost table (means per (type, service))."""
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    used: List[str] = []
    for f in sorted(str(x) for x in run_files):
        obj = json.loads(Path(f).read_text())
        runs = obj if isinstance(obj, list) else [obj]
        for r in runs:
            groups.setdefault((r["intervention_type"], r["service"]), []).append(r)
        used.append(f)
    entries = []
    for (itype, svc), rs in sorted(groups.items()):
        n = len(rs)
        unsafe = int(sum(int(r.get("unsafe_events", 0)) for r in rs))
        entries.append({
            "intervention_type": itype, "service": svc, "n_runs": n,
            "latency_slo_impact_ms": sum(float(r["slo_latency_delta_ms"]) for r in rs) / n,
            "duration_s": sum(float(r["duration_s"]) for r in rs) / n,
            "rollback_s": sum(float(r["rollback_s"]) for r in rs) / n,
            "unsafe_events": unsafe, "unsafe_event_rate": unsafe / n,
        })
    return {"schema_version": SCHEMA_VERSION, "source_runs": used, "entries": entries}


def load_cost_table(path: str) -> Dict[str, Any]:
    """Load table; missing file -> empty table (selector will flag costs_unmeasured)."""
    p = Path(path)
    if not p.exists():
        return {"schema_version": SCHEMA_VERSION, "source_runs": [], "entries": []}
    t = json.loads(p.read_text())
    if t.get('schema_version') != SCHEMA_VERSION:
        raise ValueError(f"unsupported cost table schema {t.get('schema_version')}")
    t.setdefault("entries", [])
    return t


@dataclass
class CostWeights:
    """Scalarisation of measured components.  Scales convert units to a common
    dimensionless magnitude; they are weights, not substitutes for measurements."""
    latency_scale_ms: float = 100.0
    duration_scale_s: float = 60.0
    rollback_scale_s: float = 60.0
    unsafe_weight: float = 10.0
    epsilon: float = 1e-6


def measured_cost(entry: Dict[str, Any], w: CostWeights = CostWeights()) -> float:
    return (max(0.0, entry["latency_slo_impact_ms"]) / w.latency_scale_ms
            + entry["duration_s"] / w.duration_scale_s
            + entry["rollback_s"] / w.rollback_scale_s
            + w.unsafe_weight * entry["unsafe_event_rate"] + w.epsilon)


def lookup_entry(table: Dict[str, Any], itype: str, service: str):
    """Exact (type, service) entry, else None."""
    for e in table.get("entries", []):
        if e["intervention_type"] == itype and e["service"] == service:
            return e
    return None


@dataclass
class RankedIntervention:
    cost_item: InterventionCost
    eig: float
    measured_cost: Optional[float]
    score: float
    cost_source: str  # "measured" | "unmeasured"


@dataclass
class SelectionResult:
    ranked: List[RankedIntervention]
    selected: Optional[RankedIntervention]
    flags: List[str] = field(default_factory=list)
    mode: str = "eig_per_cost"   # or "eig_only_fallback"


def select_by_eig_per_cost(
    costs: Sequence[InterventionCost],
    table: Optional[Dict[str, Any]],
    weights: CostWeights = CostWeights(),
    require_authorized: bool = True,
) -> SelectionResult:
    """Rank candidates by EIG / measured cost.  Candidates lacking a measured
    entry are flagged and ranked after measured ones.  If NO candidate has a
    measured cost (empty/stub table), fall back explicitly to EIG-only ranking
    with flag costs_unmeasured."""
    pool = [c for c in costs if (c.authorized or not require_authorized)]
    table = table or {"entries": []}
    rows: List[RankedIntervention] = []
    for c in pool:
        e = lookup_entry(table, c.candidate.intervention_type, c.candidate.service_id)
        if e is None:
            rows.append(RankedIntervention(c, c.eig, None, c.eig, "unmeasured"))
        else:
            mc = measured_cost(e, weights)
            rows.append(RankedIntervention(c, c.eig, mc, c.eig / mc, "measured"))
    key = lambda r: (-r.score, r.cost_item.candidate.service_id,
                     r.cost_item.candidate.intervention_type)
    measured = sorted([r for r in rows if r.cost_source == "measured"], key=key)
    unmeasured = sorted([r for r in rows if r.cost_source == "unmeasured"], key=key)
    flags: List[str] = []
    if not measured:
        flags.append("costs_unmeasured")
        ranked, mode = unmeasured, "eig_only_fallback"
    else:
        ranked, mode = measured + unmeasured, "eig_per_cost"
        if unmeasured:
            flags.append("partial_costs_unmeasured")
    return SelectionResult(ranked, ranked[0] if ranked else None, flags, mode)
