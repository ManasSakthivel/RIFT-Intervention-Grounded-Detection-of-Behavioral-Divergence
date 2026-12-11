#!/usr/bin/env python3
"""
RIFT Stage 4 live network intervention orchestrator (recovery P1 rewrite).

This script no longer contains ANY tc / nsenter / rollback / watchdog code of its
own.  The probe is executed exclusively through
``src.rift.intervention.probe_executor.ProbeExecutor`` driving
``LinuxTcNetemBackend`` (per-destination netem, snapshot/verified rollback,
detached TTL watchdog, measured target-vs-control verification, SLO guard,
kill switch, per-incident budget).

It is NOT run as part of the recovery P1 phase.  Running it requires Linux,
root/CAP_NET_ADMIN, podman containers named ``rift-<service>`` and an explicit
test namespace label ``rift-eval-*``.  Nothing is hard-coded about addresses:
destination and control IPs come from ``podman|docker inspect``.

Example (not executed in P1)::

    python3 scripts/stage4_intervention_orchestrator.py \\
        --namespace-label rift-eval-stage4 \\
        --source-service frontend --target-service cartservice \\
        --control-service currencyservice \\
        --allowed-subnet 10.89.0.0/24 \\
        --blast-radius 0.05 --sla-impact 0.005 \\
        --slo-config slo.json --kill-switch-file /run/rift/KILL \\
        --budget-file /run/rift/budget.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.rift.intervention.errors import RollbackFailedError  # noqa: E402
from src.rift.intervention.budget import BudgetLedger, ProbeBudget  # noqa: E402
from src.rift.intervention.command_runner import SubprocessRunner  # noqa: E402
from src.rift.intervention.destination import ContainerRuntimeResolver  # noqa: E402
from src.rift.intervention.probe_executor import (  # noqa: E402
    ProbeExecutor,
    ProbeRequest,
    ProbeStatus,
)
from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost  # noqa: E402
from src.rift.safety.safety import SafetyController  # noqa: E402
from src.rift.safety.slo_guard import SLOGuard  # noqa: E402

SERVICES = [
    "frontend", "cartservice", "productcatalogservice", "currencyservice",
    "paymentservice", "shippingservice", "emailservice", "checkoutservice",
    "recommendationservice", "adservice",
]


# ---------------------------------------------------------------------------
# telemetry helpers (read-only Prometheus queries)
# ---------------------------------------------------------------------------

def _latency_query(service: str) -> str:
    return (
        'histogram_quantile(0.99, sum by (le) (rate(rift_duration_milliseconds_bucket'
        f'{{span_name=~"(?i).*{service}.*"}}[1m]))) / 1000'
    )


def query_latency(prom_url: str, service: str) -> Optional[float]:
    url = f"{prom_url.rstrip('/')}/api/v1/query?" + urllib.parse.urlencode({"query": _latency_query(service)})
    try:
        with urllib.request.urlopen(url, timeout=4) as resp:
            res = json.loads(resp.read().decode("utf-8")).get("data", {}).get("result", [])
        return float(res[0]["value"][1]) if res else None
    except Exception:  # noqa: BLE001 - missing sample is simply absent
        return None


def make_collect_fn(prom_url: str):
    """collect_fn(services, window_s) -> {service: [{t, val}, ...]} via query_range (5 s step)."""

    def collect(services: List[str], window_s: float) -> Dict[str, List[Dict[str, float]]]:
        t_end = time.time()
        out: Dict[str, List[Dict[str, float]]] = {}
        for s in services:
            params = urllib.parse.urlencode({
                "query": _latency_query(s), "start": t_end - window_s, "end": t_end, "step": "5s",
            })
            url = f"{prom_url.rstrip('/')}/api/v1/query_range?{params}"
            try:
                with urllib.request.urlopen(url, timeout=8) as resp:
                    res = json.loads(resp.read().decode("utf-8")).get("data", {}).get("result", [])
                vals = [
                    {"t": float(t), "val": float(v)}
                    for t, v in (res[0]["values"] if res else [])
                    if v not in ("NaN", "+Inf", "-Inf")
                ]
            except Exception:  # noqa: BLE001
                vals = []
            out[s] = vals
        return out

    return collect


def sample_phase(prom_url: str, duration_s: int, every_s: int = 5) -> Dict[str, List[Dict[str, float]]]:
    samples: Dict[str, List[Dict[str, float]]] = {s: [] for s in SERVICES}
    for _ in range(max(1, duration_s // every_s)):
        t = time.time()
        for s in SERVICES:
            v = query_latency(prom_url, s)
            if v is not None:
                samples[s].append({"t": t, "val": v})
        time.sleep(every_s)
    return samples


def summarise(pre, act, post) -> List[Dict[str, Any]]:
    rows = []
    for s in SERVICES:
        pv = [x["val"] for x in pre.get(s, [])]
        av = [x["val"] for x in act.get(s, [])]
        qv = [x["val"] for x in post.get(s, [])]
        pre_mean = sum(pv) / len(pv) if pv else 0.0
        pre_std = (sum((x - pre_mean) ** 2 for x in pv) / max(len(pv) - 1, 1)) ** 0.5 if len(pv) > 1 else 0.001
        pre_std = pre_std or 0.001
        act_mean = sum(av) / len(av) if av else 0.0
        post_mean = sum(qv) / len(qv) if qv else 0.0
        rows.append({
            "service": s,
            "pre_mean_ms": round(pre_mean * 1000.0, 2),
            "act_mean_ms": round(act_mean * 1000.0, 2),
            "post_mean_ms": round(post_mean * 1000.0, 2),
            "shift_ms": round((act_mean - pre_mean) * 1000.0, 2),
            "z_score": round((act_mean - pre_mean) / pre_std, 2),
        })
    return rows


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--namespace-label", required=True, help="explicit test namespace label, must match rift-eval-*")
    p.add_argument("--source-service", required=True, help="vantage container whose netns carries the rule")
    p.add_argument("--target-service", required=True)
    p.add_argument("--control-service", required=True)
    p.add_argument("--allowed-subnet", action="append", required=True, help="allow-listed testbed IPv4 subnet (repeatable)")
    p.add_argument("--slo-config", required=True, help="JSON file: SLOGuard.from_dict() schema (queries + thresholds)")
    p.add_argument("--kill-switch-file", required=True)
    p.add_argument("--budget-file", required=True)
    p.add_argument("--blast-radius", type=float, required=True, help="operator-declared blast radius in [0,1] (gated by SafetyController)")
    p.add_argument("--sla-impact", type=float, required=True, help="operator-declared SLA impact in [0,1] (gated by SafetyController)")
    p.add_argument("--max-probes", type=int, default=1)
    p.add_argument("--max-duration-s", type=float, default=120.0)
    p.add_argument("--latency-ms", type=float, default=50.0)
    p.add_argument("--observation-s", type=float, default=30.0)
    p.add_argument("--poll-interval-s", type=float, default=5.0)
    p.add_argument("--tcp-port", type=int, required=True,
                   help="TCP port that accepts connections on the target AND control service (TCP-connect verification; "
                        "ICMP and TCP-connect must agree or the probe aborts)")
    p.add_argument("--interface", default="eth0")
    p.add_argument("--incident-id", default=f"stage4-{int(time.time())}")
    p.add_argument("--container-tool", choices=("podman", "docker"), default="podman")
    p.add_argument("--prometheus-url", default="http://127.0.0.1:19090")
    p.add_argument("--results-file", default="/root/stage4_intervention_results.json")
    p.add_argument("--pre-baseline-s", type=int, default=90)
    p.add_argument("--post-recovery-s", type=int, default=90)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    runner = SubprocessRunner()

    pid_res = runner([args.container_tool, "inspect", f"rift-{args.source_service}", "--format", "{{.State.Pid}}"], 10.0)
    if pid_res.returncode != 0 or not pid_res.stdout.strip().isdigit():
        print(f"[!] cannot resolve source container pid: {pid_res.stderr.strip()}")
        return 2
    pid = int(pid_res.stdout.strip())

    with open(args.slo_config) as f:
        slo_guard = SLOGuard.from_dict(json.load(f))

    safety = SafetyController(
        approved_namespaces=[args.namespace_label],
        t_budget=args.max_duration_s,
        kill_switch_file=args.kill_switch_file,
    )
    executor = ProbeExecutor.live_linux(
        safety=safety,
        resolver=ContainerRuntimeResolver(runner, tool=args.container_tool),
        allowed_subnets=args.allowed_subnet,
        budget=BudgetLedger(ProbeBudget(args.max_probes, args.max_duration_s), path=args.budget_file),
        slo_guard=slo_guard,
        namespace_label=args.namespace_label,
        container_pid=pid,
        runner=runner,
        backend_kwargs={"tcp_port": args.tcp_port},
        supervisor_approval=None,  # SUPERVISED probes are denied unless an operator hook is wired in
    )

    candidate = InterventionCandidate(
        service_id=args.target_service, variable="lat_p99", intervention_type="LATENCY",
        target_value=args.latency_ms, nominal_value=0.0,
        description=f"Stage 4: +{args.latency_ms}ms to {args.target_service} from {args.source_service}",
    )
    cost = InterventionCost(
        candidate=candidate, blast_radius=args.blast_radius, sla_impact=args.sla_impact,
        execution_duration_s=args.observation_s, rollback_cost=0.0, eig=0.0, eig_normalized=0.0,
        safety_compliance=1.0, cost_composite=0.0, utility=0.0, authorized=True,
        authorization_level="AUTONOMOUS",
    )
    request = ProbeRequest(
        incident_id=args.incident_id, candidate=candidate, cost=cost,
        namespace=args.namespace_label, source_service=args.source_service,
        destination_service=args.target_service, control_service=args.control_service,
        interface=args.interface, observation_s=args.observation_s,
        poll_interval_s=args.poll_interval_s, observe_services=SERVICES,
    )

    record: Dict[str, Any] = {
        "timestamp_start": datetime.utcnow().isoformat() + "Z",
        "request": {k: str(v) for k, v in vars(args).items()},
    }
    print(f"[+] Pre-intervention baseline ({args.pre_baseline_s}s)")
    pre = sample_phase(args.prometheus_url, args.pre_baseline_s)

    exit_code = 0
    outcome = None
    try:
        outcome = executor.run(request, collect_fn=make_collect_fn(args.prometheus_url))
    except RollbackFailedError as exc:
        outcome = getattr(exc, "outcome", None)
        record["rollback_failed"] = str(exc)
        exit_code = 3
    record["outcome"] = outcome.summary() if outcome else None
    if outcome:
        record["slo_trace"] = outcome.slo_trace
        if outcome.network_record:
            record["measurement"] = outcome.network_record.measurement
            record["tc_transcript"] = outcome.network_record.tc_transcript
    act = (outcome.observations if outcome and outcome.status == ProbeStatus.COMPLETED else {})
    print(f"[+] Post-recovery observation ({args.post_recovery_s}s)")
    post = sample_phase(args.prometheus_url, args.post_recovery_s) if exit_code == 0 else {}
    record["summary_table"] = summarise(pre, act, post)
    record["timestamp_end"] = datetime.utcnow().isoformat() + "Z"
    record["verdict"] = (
        "COMPLETED_WITH_VERIFIED_ROLLBACK"
        if outcome and outcome.usable_for_attribution
        else f"NOT_USABLE:{outcome.status.value if outcome else 'NO_OUTCOME'}"
    )
    with open(args.results_file, "w") as f:
        json.dump(record, f, indent=2, default=str)
    print(f"[*] record written to {args.results_file}; verdict={record['verdict']}")
    if exit_code == 0 and not (outcome and outcome.usable_for_attribution):
        exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
