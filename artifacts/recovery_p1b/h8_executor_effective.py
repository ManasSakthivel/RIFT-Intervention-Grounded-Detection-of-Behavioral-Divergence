#!/usr/bin/env python3
"""H8 addendum: what ProbeExecutor (the only executed path) actually decides, per service, with DEFAULT
SafetyController thresholds.  Dry-run backend (executes nothing).  Analysis only; no threshold is changed.

    PYTHONPATH=. python3 artifacts/recovery_p1b/h8_executor_effective.py
"""
import json
import sys

import networkx as nx

from src.rift.benchmark.synthetic_benchmark import SyntheticBenchmark
from src.rift.intervention.budget import ProbeBudget
from src.rift.intervention.destination import StaticMapResolver
from src.rift.intervention.probe_executor import ProbeExecutor, ProbeRequest
from src.rift.optimizer.cost_model import InterventionCandidate, compute_intervention_costs
from src.rift.safety.safety import SafetyController

NS = "rift-eval-default"
g = nx.DiGraph()
for caller, callees in SyntheticBenchmark.CALL_GRAPH.items():
    g.add_node(caller)
    for callee in callees:
        g.add_edge(caller, callee)
services = list(SyntheticBenchmark.SERVICES)
resolver = StaticMapResolver({s: f"10.200.0.{i + 10}" for i, s in enumerate(services)})
rows = []
for supervised_hook in (False, True):
    for s in services:
        cand = InterventionCandidate(s, "lat_p99", "LATENCY", 100.0, 10.0)
        cost = compute_intervention_costs([cand], g, {s: 1.0}, len(services))[0]
        ctl = next(x for x in services if x != s)
        ex = ProbeExecutor.dry_run(
            SafetyController(approved_namespaces=[NS]), resolver, ["10.200.0.0/24"],
            ProbeBudget(5, 1000.0), NS,
            supervisor_approval=(lambda req, a: True) if supervised_hook else None,
            install_signal_handlers=False,
        )
        out = ex.run(ProbeRequest(incident_id=f"h8-{s}", candidate=cand, cost=cost, namespace=NS,
                                  source_service="src", destination_service=s, control_service=ctl,
                                  observation_s=1.0, poll_interval_s=0.5), lambda svcs, w: {x: [1] for x in svcs})
        rows.append({"service": s, "supervisor_hook": supervised_hook, "blast_radius": round(cost.blast_radius, 4),
                     "sla_impact": cost.sla_impact, "executor_status": out.status.value, "reason": out.reason})
json.dump(rows, open(sys.argv[1] if len(sys.argv) > 1 else "artifacts/recovery_p1b/h8_executor_effective.json", "w"), indent=1)
for supervised_hook in (False, True):
    sel = [r for r in rows if r["supervisor_hook"] == supervised_hook]
    print(f"supervisor_hook={supervised_hook}: " + ", ".join(f"{r['service']}={r['executor_status']}" for r in sel))
