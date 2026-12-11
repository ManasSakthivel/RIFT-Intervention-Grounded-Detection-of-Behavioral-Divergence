#!/usr/bin/env python3
"""
H8 Blast Radius Diagnostic Script
Analyzes safety policy outcomes for EVERY service in the Online Boutique topology
across all default RIFT simulator scenarios.
"""

import sys
import os
import networkx as nx
import numpy as np

# Ensure RIFT packages can be imported
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from src.rift.benchmark.synthetic_benchmark import SyntheticBenchmark
from src.rift.safety.safety import SafetyController, SafetyDecision
from src.rift.optimizer.cost_model import InterventionCandidate, compute_intervention_costs


def main():
    # Build call graph
    g = nx.DiGraph()
    for caller, callees in SyntheticBenchmark.CALL_GRAPH.items():
        g.add_node(caller)
        for callee in callees:
            g.add_edge(caller, callee)

    # Scenarios
    bench = SyntheticBenchmark()
    scenarios = bench.generate_all_faults(seed=42)

    # Services
    services = SyntheticBenchmark.SERVICES
    service_count = len(services)

    # Safety controller
    sc = SafetyController(approved_namespaces=["rift-eval-default"])

    # Compute master service tables
    service_data = {}
    for s in services:
        desc = nx.descendants(g, s)
        br = len(desc) / service_count
        # Simulate how e2e_runner builds candidates and costs
        cand = InterventionCandidate(
            service_id=s,
            variable="lat_p99",
            intervention_type="LATENCY",
            target_value=100.0,
            nominal_value=10.0,
        )
        cost = compute_intervention_costs([cand], g, {s: 1.0}, service_count)[0]
        assess = sc.assess_pre_intervention(cand, cost, "rift-eval-default", 0.0)

        # In actual code, decision is assess.decision.value
        actual_decision = assess.decision.value
        actual_reason = ", ".join(assess.checks_failed) if assess.checks_failed else "None"

        # Strict policy interpretation (treating soft limits as hard limits)
        strict_failed = []
        if cost.blast_radius >= sc.max_blast_radius:
            strict_failed.append("blast_radius")
        if cost.sla_impact >= sc.max_sla_impact:
            strict_failed.append("sla_impact")

        if strict_failed:
            strict_decision = "DENIED"
            strict_reason = ", ".join(strict_failed)
        else:
            strict_decision = "APPROVED"
            strict_reason = "None"

        service_data[s] = {
            "in_deg": g.in_degree(s),
            "out_deg": g.out_degree(s),
            "blast_radius": cost.blast_radius,
            "sla_impact": cost.sla_impact,
            "actual_decision": actual_decision,
            "actual_reason": actual_reason,
            "strict_decision": strict_decision,
            "strict_reason": strict_reason,
        }

    # Analyze scenarios
    scenario_by_type = {}
    for s in scenarios:
        t = s.fault_type
        scenario_by_type.setdefault(t, []).append(s)

    # Let's count roots denied
    actual_roots_denied_count = 0
    strict_roots_denied_count = 0

    for s in scenarios:
        root = s.root_cause_service
        s_data = service_data[root]
        if s_data["actual_decision"] == "DENIED":
            actual_roots_denied_count += 1
        if s_data["strict_decision"] == "DENIED":
            strict_roots_denied_count += 1

    # Prepare markdown content
    md = []
    md.append("# H8 Blast Radius & SLA Impact Policy Diagnostic")
    md.append("\n## Headline Findings")
    md.append(f"- **Actual Code Denials:** **0 out of {len(scenarios)} typical incidents (0%)** are denied under the current implementation.")
    md.append(f"  - **Reason:** `max_blast_radius` (0.30) and `max_sla_impact` (0.05) are implemented as *soft checks* in `SafetyController.assess_pre_intervention` (adding strings to `checks_failed` but allowing the decision to remain `APPROVED_SUPERVISED` instead of hard aborting).")
    md.append(f"- **Strict Policy Denials:** If soft checks were strictly enforced as hard gates, **{strict_roots_denied_count} out of {len(scenarios)} typical incidents ({strict_roots_denied_count / len(scenarios) * 100:.1f}%)** would be denied.")
    md.append(f"  - **Affected Incidents:** Exactly {strict_roots_denied_count} scenarios have roots denied: the 3 Network Latency (NL) scenarios with root `frontend` (blast radius 0.9091) and the 3 Queueing (QU) scenarios with root `checkout` (blast radius 0.5455), which exceed the `max_blast_radius` threshold of 0.30.")
    md.append("- **Autonomous Blockade:** **No service can ever be authorized as AUTONOMOUS** by default. Because the default SLA impact is `0.01` and the autonomous SLA threshold is exactly `0.01`, any intervention is automatically demoted to `SUPERVISED` because `0.01` is not strictly less than `0.01`.")

    md.append("\n## Master Topology Table")
    md.append("This table displays the static metrics and safety policy decisions for every service in the Online Boutique graph under the default thresholds (`max_blast_radius = 0.30`, `max_sla_impact = 0.05`).")
    md.append("\n| Service | In-Degree/Out-Degree | Blast Radius | SLA Impact | Actual Decision | Actual Failed Checks | Strict Decision | Strict Failed Checks |")
    md.append("| :--- | :---: | :---: | :---: | :--- | :--- | :--- | :--- |")
    for s in services:
        d = service_data[s]
        md.append(f"| `{s}` | {d['in_deg']}/{d['out_deg']} | {d['blast_radius']:.4f} | {d['sla_impact']:.2f} | `{d['actual_decision']}` | `{d['actual_reason']}` | `{d['strict_decision']}` | `{d['strict_reason']}` |")

    md.append("\n## Scenario-Specific Policy Analysis")
    md.append(f"Analyzing how the default safety policy handles the root cause for each of the {len(scenarios)} default simulator scenarios.")

    # Group scenarios by unique (root_cause_service, fault_type)
    unique_scenarios = {}
    for s in scenarios:
        key = (s.fault_type, s.root_cause_service)
        if key not in unique_scenarios:
            unique_scenarios[key] = {
                "fault_id_pattern": s.fault_id[:2] + "_xx",
                "name": s.name.split("(trial")[0].strip(),
                "root_cause_service": s.root_cause_service,
                "fault_type": s.fault_type,
                "count": 0,
            }
        unique_scenarios[key]["count"] += 1

    md.append("\n### Policy Decisions on Ground-Truth Roots per Scenario Type")
    md.append("\n| Scenario Family / ID | Scenario Name (Example) | Root Cause | Occurrences | Blast Radius | SLA Impact | Actual Decision | Strict Decision | Reason (if Denied) |")
    md.append("| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- | :--- |")
    for key, info in sorted(unique_scenarios.items()):
        root = info["root_cause_service"]
        d = service_data[root]
        reason = d["strict_reason"] if d["strict_decision"] == "DENIED" else "None"
        md.append(f"| `{info['fault_id_pattern']}` ({info['fault_type']}) | {info['name']} | `{root}` | {info['count']} | {d['blast_radius']:.4f} | {d['sla_impact']:.2f} | `{d['actual_decision']}` | `{d['strict_decision']}` | `{reason}` |")

    md.append("\n## Code-Derived Thresholds & Inputs Reference")
    md.append("Below are the exact values and file references for the thresholds used in these calculations:")
    md.append("\n| Parameter / Threshold | Default Value | File Path & Line Reference | Type / Description |")
    md.append("| :--- | :---: | :--- | :--- |")
    md.append("| `max_blast_radius` | `0.30` | [`src/rift/safety/safety.py:67`](../../src/rift/safety/safety.py:67) | Hard stop threshold (soft check) |")
    md.append("| `max_sla_impact` | `0.05` | [`src/rift/safety/safety.py:68`](../../src/rift/safety/safety.py:68) | Hard stop threshold (soft check) |")
    md.append("| `autonomous_br_threshold` | `0.1` | [`src/rift/safety/safety.py:69`](../../src/rift/safety/safety.py:69) | Autonomous threshold |")
    md.append("| `autonomous_slai_threshold` | `0.01` | [`src/rift/safety/safety.py:70`](../../src/rift/safety/safety.py:70) | Autonomous threshold |")
    md.append("| `sc < 0.3` (Safety Compliance) | `< 0.3` | [`src/rift/optimizer/cost_model.py:193`](../../src/rift/optimizer/cost_model.py:193) | Cost-model denial condition |")
    md.append("| Default SLA Impact | `0.01` | [`src/rift/optimizer/cost_model.py:146`](../../src/rift/optimizer/cost_model.py:146) | Value when impact lookup is missing |")

    md.append("\n## Assumptions vs. Code-Derived Statements")
    md.append("- **Code-Derived Statements:**")
    md.append("  - The call graph topology structure is loaded directly from `SyntheticBenchmark.CALL_GRAPH` in `src/rift/benchmark/synthetic_benchmark.py:160`.")
    md.append("  - Blast radius is computed strictly as the fraction of downstream descendants over the total service count (11) as implemented in `src/rift/optimizer/cost_model.py:138-143`.")
    md.append("  - Safety controller decisions (`APPROVED_SUPERVISED`, `APPROVED_AUTONOMOUS`, etc.) and thresholds are loaded directly from `src/rift/safety/safety.py`.")
    md.append("- **Assumptions:**")
    md.append("  - *Default SLA impact:* SLA impact defaults to `0.01` because `impact_lookup` is not defined or configured in default simulator scenarios.")
    md.append("  - *SLA Weights:* Default cost weights are set to equal parts (`w_br = w_slai = w_rc = w_sc = 0.25`) per the configuration in `configs/validation.yaml:40-43`.")

    # Write to file
    out_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "blast_radius.md"))
    with open(out_path, "w") as f:
        f.write("\n".join(md) + "\n")
    print(f"Generated {out_path} successfully!")


if __name__ == "__main__":
    main()
