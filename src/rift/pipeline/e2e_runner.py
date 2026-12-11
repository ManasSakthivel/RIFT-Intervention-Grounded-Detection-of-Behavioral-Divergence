"""
RIFT End-to-End Pipeline Runner — Phase 3.5E

Integrates all 17 pipeline stages into a single executable run() method.
Produces a RIFTRunRecord with full provenance tracing from raw telemetry
to final attribution decision.

CRITICAL INVARIANTS (Gate 3.5E):
  live_telemetry_used   MUST be True  for a valid run
  synthetic_substitution MUST be False for a valid run

A run where synthetic_substitution=True is recorded but NOT VALID for Gate 3.5E.
Live execution is PENDING until Online Boutique is deployed on Linux.

Authority: docs/PHASE_3_SPEC_FREEZE.md (all sections)
           artifacts/phase3/PHASE_3_MANIFEST.json
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING

import networkx as nx
import numpy as np
import pandas as pd
try:
    import requests as _requests
except ImportError:  # pragma: no cover
    _requests = None  # type: ignore[assignment]

# ── Stage 1: Telemetry ──────────────────────────────────────────────────────
# Import graph / discovery stages
from src.rift.graph.time_slice import (
    TimeSliceConfig,
    build_time_sliced_graph,
    collapse_to_service_graph,
)
from src.rift.graph.anomaly_subgraph import build_anomaly_subgraph
from src.rift.cid.evidence import CIDEvidenceStore

# ── Stage 5: FCI ────────────────────────────────────────────────────────────
from src.rift.fci.fci_runner import run_fci, PAGResult, PAGEdgeType

# ── Stage 7: Identifiability ────────────────────────────────────────────────
from src.rift.identifiability.identifiability import (
    identify_query,
    IdentifiabilityStatus,
)

# ── Stages 8–9: Cost model / MSIS ───────────────────────────────────────────
from src.rift.optimizer.cost_model import (
    InterventionCandidate,
    compute_intervention_costs,
    greedy_msis,
)

# ── Stage 10: do(X) intervention (ProbeExecutor is the only execution path) ─
from src.rift.intervention.errors import RollbackFailedError
from src.rift.intervention.budget import ProbeBudget
from src.rift.intervention.destination import StaticMapResolver
from src.rift.intervention.probe_executor import (
    ProbeExecutor,
    ProbeOutcome,
    ProbeRequest,
    ProbeStatus,
)
from src.rift.intervention.validity_checks import (
    FAIL,
    PASS,
    CheckResult,
    SyntheticEventSource,
    ValidityReport,
    baseline_stats_from,
    clean_window,
    concurrent_event_free,
    recovery_confirmed,
)

# ── Stage 13: CID ────────────────────────────────────────────────────────────
from src.rift.cid.cid import compute_cid, CIDGrade

# ── Stage 14: EBD ────────────────────────────────────────────────────────────
from src.rift.ebd.ebd import compute_ebd, EBDResult

# ── Stages 15–16: Closed-loop state machine ─────────────────────────────────
from src.rift.loop.closed_loop import (
    ClosedLoop,
    ClosedLoopState,
    RIFTState,
)

# ── Stage 17: Safety ────────────────────────────────────────────────────────
from src.rift.safety.safety import SafetyController


# ─────────────────────────────────────────────────────────────────────────────
# Telemetry source protocol
# ─────────────────────────────────────────────────────────────────────────────

class PrometheusClient:
    """
    Thin wrapper for live Prometheus / Jaeger telemetry.

    When constructed with a real endpoint, collect() returns genuine metric
    DataFrames scraped from the running Online Boutique cluster.
    Setting this source sets live_telemetry_used=True in RIFTRunRecord.

    Status: IMPLEMENTED / MAC_TESTED / NOT_LIVE_VALIDATED
    Live validation requires a deployed Online Boutique on Linux.
    """

    # OpenTelemetry Spanmetrics queries (Primary RIFT telemetry format)
    # Queries match span_name or service_name and convert duration ms -> seconds.
    _METRIC_QUERIES: Dict[str, str] = {
        "lat_p99": (
            "histogram_quantile(0.99, "
            "sum by (le) (rate(rift_duration_milliseconds_bucket"
            '{{span_name=~"(?i).*{service}.*"}}[2m]))) / 1000'
        ),
        "rps": (
            "sum(rate(rift_calls_total"
            '{{span_name=~"(?i).*{service}.*"}}[2m]))'
        ),
        "err_rate": (
            "sum(rate(rift_calls_total"
            '{{span_name=~"(?i).*{service}.*",status_code=~".*ERROR.*"}}[2m])) / '
            "clamp_min(sum(rate(rift_calls_total"
            '{{span_name=~"(?i).*{service}.*"}}[2m])), 1e-9)'
        ),
    }

    # Direct gRPC exporter queries (Legacy / fallback format)
    _FALLBACK_QUERIES: Dict[str, str] = {
        "lat_p99": (
            "histogram_quantile(0.99, "
            "sum(rate(grpc_server_handling_seconds_bucket"
            '{{job=~"{service}"}}[1m])) by (le))'
        ),
        "rps": (
            "sum(rate(grpc_server_started_total"
            '{{job=~"{service}"}}[1m]))'
        ),
        "err_rate": (
            "sum(rate(grpc_server_handled_total"
            '{{job=~"{service}",grpc_code!="OK"}}[1m])) / '
            "sum(rate(grpc_server_handled_total"
            '{{job=~"{service}"}}[1m]))'
        ),
    }

    def __init__(
        self,
        endpoint: str,
        scrape_interval_s: float = 15.0,
        timeout_s: float = 10.0,
        primary_metric: str = "lat_p99",
        metric_queries: Optional[Dict[str, str]] = None,
    ):
        """
        Args:
            endpoint:          Base URL of the Prometheus HTTP API,
                                e.g. "http://prometheus:9090"
            scrape_interval_s: Expected scrape interval in seconds (default 15).
                                Used to compute the Prometheus `step` parameter
                                so that every scrape window aligns to Δt=10s.
            timeout_s:         HTTP request timeout in seconds (default 10).
            primary_metric:    Which metric query to use when a single aggregated
                                value per service is needed. One of: lat_p99, rps,
                                err_rate. Default: lat_p99.
            metric_queries:    Optional custom metric query dictionary mapping
                                metric names to PromQL template strings.
        """
        self.endpoint = endpoint.rstrip("/")
        self.scrape_interval_s = scrape_interval_s
        self.timeout_s = timeout_s
        self.primary_metric = primary_metric
        self.metric_queries = metric_queries if metric_queries is not None else self._METRIC_QUERIES
        self._is_live = True

    @property
    def is_live(self) -> bool:
        return self._is_live

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _query_range(
        self,
        query: str,
        t_end: float,
        window_s: float,
        step_s: float,
    ) -> List[dict]:
        """
        Call Prometheus /api/v1/query_range and return the 'result' list.

        Returns an empty list on any error (connection, timeout, malformed).
        Errors are surfaced to collect() which decides how to handle them.

        Raises:
            requests.exceptions.Timeout   — if the HTTP request times out
            requests.exceptions.ConnectionError — if Prometheus is unreachable
            ValueError                    — if the response JSON is malformed
                                            or Prometheus returns status != "success"
        """
        if _requests is None:  # pragma: no cover
            raise RuntimeError(
                "The 'requests' package is required for PrometheusClient. "
                "Install with: pip install requests"
            )

        url = f"{self.endpoint}/api/v1/query_range"
        params = {
            "query": query,
            "start": t_end - window_s,
            "end": t_end,
            "step": f"{step_s:.0f}s",
        }
        resp = _requests.get(url, params=params, timeout=self.timeout_s)
        resp.raise_for_status()

        try:
            body = resp.json()
        except Exception as exc:
            raise ValueError(f"Malformed JSON from Prometheus: {exc}") from exc

        if body.get("status") != "success":
            raise ValueError(
                f"Prometheus returned non-success status: {body.get('status')} "
                f"(errorType={body.get('errorType')}, error={body.get('error')})"
            )

        data = body.get("data", {})
        return data.get("result", [])

    @staticmethod
    def _result_to_dataframe(result: List[dict]) -> pd.DataFrame:
        """
        Convert Prometheus query_range 'result' list to a single DataFrame.

        Multiple series are aggregated by averaging their values at each
        aligned timestamp.  The returned DataFrame always has exactly two
        columns: 'time' (float, Unix epoch) and 'value' (float).

        Returns an empty DataFrame if result is empty or contains no numeric
        values.
        """
        rows: Dict[float, List[float]] = {}
        for series in result:
            for ts_str, val_str in series.get("values", []):
                try:
                    ts = float(ts_str)
                    val = float(val_str)
                except (TypeError, ValueError):
                    continue
                if not (val == val):  # NaN check (float('nan') != float('nan'))
                    continue
                rows.setdefault(ts, []).append(val)

        if not rows:
            return pd.DataFrame(columns=["time", "value"])

        times = sorted(rows.keys())
        values = [float(np.mean(rows[t])) for t in times]
        return pd.DataFrame({"time": times, "value": values})

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def collect(
        self,
        services: List[str],
        window_s: float = 300.0,
    ) -> Dict[str, pd.DataFrame]:
        """
        Collect metrics for the requested services over the last window_s seconds.

        Calls the Prometheus HTTP API query_range endpoint for each service
        and returns aligned time-series DataFrames.

        Args:
            services:  List of service identifiers.  Each name is used as the
                       'job' label selector in the Prometheus query.
            window_s:  Observation window length in seconds (default 300).

        Returns:
            Dict mapping service_id → DataFrame with columns ['time', 'value'].
            'time' is Unix epoch (float).  'value' is the primary metric value
            (lat_p99 by default, in seconds from Prometheus histogram).

            Services with no data in Prometheus receive an empty DataFrame
            with the correct schema, rather than raising an exception.

        Raises:
            requests.exceptions.Timeout        — HTTP request timed out
            requests.exceptions.ConnectionError — Prometheus unreachable
            ValueError                          — Malformed response or
                                                  non-success Prometheus status

        Status: IMPLEMENTED / MAC_TESTED / NOT_LIVE_VALIDATED
        """
        t_end = time.time()
        # Align step to scrape interval; minimum 10s (Δt from SPEC_FREEZE §2)
        step_s = max(10.0, self.scrape_interval_s)

        template = self.metric_queries.get(self.primary_metric, self._METRIC_QUERIES.get(self.primary_metric, ""))
        result: Dict[str, pd.DataFrame] = {}

        for svc in services:
            query = template.format(service=svc)
            series = self._query_range(query, t_end=t_end, window_s=window_s, step_s=step_s)
            if not series and self.metric_queries is self._METRIC_QUERIES and self.primary_metric in self._FALLBACK_QUERIES:
                fallback_template = self._FALLBACK_QUERIES[self.primary_metric]
                fallback_query = fallback_template.format(service=svc)
                series = self._query_range(fallback_query, t_end=t_end, window_s=window_s, step_s=step_s)
            df = self._result_to_dataframe(series)
            result[svc] = df

        return result


class MockTelemetry:
    """
    Synthetic metric source for dry-run and specification validation.

    Using MockTelemetry sets synthetic_substitution=True in RIFTRunRecord,
    which marks the run as INVALID for Gate 3.5E but useful for integration
    testing and CI.
    """

    def __init__(self, seed: int = 42):
        self._rng = np.random.default_rng(seed)
        self._is_live = False

    @property
    def is_live(self) -> bool:
        return self._is_live

    def collect(
        self,
        services: List[str],
        window_s: float = 300.0,
        inject_anomaly: Optional[str] = None,
        anomaly_magnitude: float = 5.0,
    ) -> Dict[str, pd.DataFrame]:
        """
        Generate synthetic Gaussian metric traces.

        Args:
            services: list of service names
            window_s: observation window in seconds
            inject_anomaly: if set, this service will have an injected spike
            anomaly_magnitude: z-score magnitude of injected anomaly

        Returns: {service_id: DataFrame(columns=['time', 'value'])}
        """
        n_windows = max(3, int(window_s / 10))
        result: Dict[str, pd.DataFrame] = {}

        for svc in services:
            times = [float(i * 10) for i in range(n_windows)]
            values = list(self._rng.normal(loc=50.0, scale=5.0, size=n_windows))

            if inject_anomaly == svc:
                # Inject persistent anomaly in last 2 windows
                for idx in range(max(0, n_windows - 2), n_windows):
                    values[idx] = 50.0 + anomaly_magnitude * 5.0

            result[svc] = pd.DataFrame({"time": times, "value": values})

        return result


# ─────────────────────────────────────────────────────────────────────────────
# Per-stage record
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class PipelineStageRecord:
    """
    Immutable record of one pipeline stage execution.

    Every stage transition in the 17-stage RIFT pipeline produces one record.
    Timing fields enable Gate 3.5M latency measurement.
    Provenance field links the stage output back to its input source so that
    any variable in the final attribution can be traced to raw telemetry.
    """
    stage: str              # e.g. "OBSERVE", "FCI", "do(X)"
    started_at: float       # unix epoch (time.time())
    completed_at: float     # unix epoch (time.time())
    duration_s: float       # completed_at − started_at
    status: str             # COMPLETE | SKIPPED | FAILED | ABORTED
    output_summary: dict    # stage-specific summary of key outputs
    provenance: str         # what data source / upstream stage fed this stage
    notes: str              # free-form annotation


# ─────────────────────────────────────────────────────────────────────────────
# Full run record
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class RIFTRunRecord:
    """
    Artifact produced by one complete RIFTEndToEndRunner.run() call.

    VALIDITY INVARIANT (Gate 3.5E):
      A run is valid iff live_telemetry_used=True AND synthetic_substitution=False.
      Any run with synthetic_substitution=True must be rejected for Gate 3.5E
      evaluation, though it is still recorded for audit.

    PROVENANCE REQUIREMENT:
      The provenance dict maps every pipeline stage to its input source so that
      any variable in final_state / attribution / ebd_results can be traced back
      to a specific Prometheus scrape, Jaeger span, or tc measurement.
      A researcher must be able to answer: "where did this W1 estimate come from?"
      by traversing provenance[stage_name] → upstream_stage → telemetry_source.
    """
    run_id: str
    started_at: float
    pipeline_stages: List[PipelineStageRecord]
    final_state: str                  # PASS | ABSTAINED | FAILED
    attribution: Optional[str]        # attributed root-cause service name, or None
    attribution_confidence: str       # DEFINITIVE | CANDIDATE | NONE
    live_telemetry_used: bool         # True iff PrometheusClient data was collected
    synthetic_substitution: bool      # True iff any MockTelemetry data was used
    intervention_records: List[dict]  # serialised NetworkInterventionRecord summaries
    ebd_results: List[dict]           # serialised EBDResult summaries
    total_duration_s: float           # wall-clock run time
    provenance: dict                  # stage_name → {source, upstream, telemetry_ref}
    notes: str

    @property
    def is_valid_for_gate(self) -> bool:
        """
        Gate 3.5E validity check.
        A run is valid only when sourced from live telemetry with no synthetic
        substitution. Returns False for any dry-run or mock-data run.
        """
        return self.live_telemetry_used and not self.synthetic_substitution


# ─────────────────────────────────────────────────────────────────────────────
# End-to-End Runner
# ─────────────────────────────────────────────────────────────────────────────

class RIFTEndToEndRunner:
    """
    Executes all 17 RIFT pipeline stages and returns a RIFTRunRecord.

    Stage sequence:
      1  OBSERVE                 — collect Prometheus/Jaeger telemetry
      2  ANOMALY_DETECTION       — z-score detection over Δt=10s windows
      3  TIME_SLICED_GT          — build G_T with Δt=10s
      4  ANOMALY_SUBGRAPH        — Strategy D expansion (k≤15)
      5  FCI                     — produce PAGResult
      6  PAG                     — extract directed/bidirected edges
      7  IDENTIFIABILITY         — backdoor/front-door/ABSTAIN
      8  INTERVENTION_CANDIDATES — build InterventionCandidate list
      9  COST_SELECTION          — greedy MSIS
      10 DO_X                    — tc u32 + per-destination netem (or dry-run)
      11 INTERVENTION_VALIDATION — 5 validity checks
      12 POST_OBSERVE            — collect metrics post-intervention
      13 CID                     — compute W1 Wasserstein divergence
      14 EBD                     — evaluate R1-R4 criteria
      15 GRAPH_UPDATE            — update edge confidences + posterior
      16 ATTRIBUTION_ABSTENTION  — determine DEFINITIVE/CANDIDATE/NONE
      17 STOP                    — evaluate stopping conditions

    Args:
        telemetry_source: PrometheusClient (live) or MockTelemetry (synthetic)
        services: list of service IDs to observe
        call_graph: known service call graph topology
        dry_run: if True, a simulated DryRunBackend is used (nothing is executed);
                 if False a ProbeExecutor with a live backend MUST be supplied
        probe_executor: the ONLY execution path for probes (see probe_executor.py)
        safety_kwargs: SafetyController threshold overrides for the dry-run executor
        t_budget_s: total intervention budget in seconds (default 600)
        delta_t: time window size in seconds (default 10.0)
        theta_detect: anomaly detection threshold in z-score units (default 3.0)
        max_iterations: maximum closed-loop iterations before forced STOP
    """

    def __init__(
        self,
        telemetry_source: "PrometheusClient | MockTelemetry",
        services: List[str],
        call_graph: nx.DiGraph,
        dry_run: bool = True,
        t_budget_s: float = 600.0,
        delta_t: float = 10.0,
        theta_detect: float = 3.0,
        max_iterations: int = 10,
        post_window_s: float = 60.0,
        observe_window_s: float = 300.0,
        probe_executor: Optional[ProbeExecutor] = None,
        probe_source_service: str = "rift-probe-source",
        control_service: str = "rift-control",
        event_source: Any = None,
        max_probes: int = 3,
        probe_poll_interval_s: float = 5.0,
        safety_kwargs: Optional[Dict[str, Any]] = None,
    ):
        self.post_window_s = post_window_s
        self.observe_window_s = observe_window_s
        self.telemetry_source = telemetry_source
        self.services = services
        self.call_graph = call_graph
        self.dry_run = dry_run
        self.t_budget_s = t_budget_s
        self.delta_t = delta_t
        self.theta_detect = theta_detect
        self.max_iterations = max_iterations

        self._live = getattr(telemetry_source, "is_live", False)
        self.probe_source_service = probe_source_service
        self.probe_poll_interval_s = probe_poll_interval_s
        self._control_service = control_service

        # Recovery P1: ProbeExecutor is the only way to run a probe.
        if probe_executor is not None:
            self._probe_executor = probe_executor
            self._namespace = getattr(probe_executor.backend, "namespace_label", None) or "rift-eval-dryrun"
        elif dry_run:
            self._namespace = "rift-eval-dryrun"
            self._probe_executor = self._build_dry_run_executor(max_probes, safety_kwargs or {})
        else:
            raise ValueError(
                "dry_run=False requires an explicit ProbeExecutor (live backend, SLO guard, "
                "resolver, allow-listed subnet). No default live path exists."
            )
        if probe_executor is not None and dry_run and probe_executor.is_live:
            raise ValueError("dry_run=True conflicts with a live ProbeExecutor")

        # Event source for the concurrent-event validity check.
        if event_source is not None:
            self._event_source = event_source
        elif hasattr(telemetry_source, "concurrent_events"):
            self._event_source = telemetry_source
        elif not self._live:
            self._event_source = SyntheticEventSource()  # synthetic telemetry only; flagged evidence=False
        else:
            self._event_source = None  # live telemetry, no event source -> check NOT_COMPUTABLE -> ABSTAIN

    def _build_dry_run_executor(
        self, max_probes: int, safety_kwargs: Dict[str, Any]
    ) -> ProbeExecutor:
        """Dry-run executor: simulated backend, documented auto-approval for SUPERVISED.

        The simulated backend executes nothing; the auto-approval exists only here so the
        dry-run pipeline can be exercised (a live executor must be supplied by the caller
        with a real supervisor callable).
        """
        mapping = {
            svc: f"10.200.{i // 250}.{i % 250 + 1}" for i, svc in enumerate(self.services)
        }
        mapping[self._control_service] = "10.200.255.250"
        kwargs = {"approved_namespaces": [self._namespace], "t_budget": self.t_budget_s}
        kwargs.update(safety_kwargs)  # explicit, visible threshold overrides (dry-run only)
        safety = SafetyController(**kwargs)
        return ProbeExecutor.dry_run(
            safety=safety,
            resolver=StaticMapResolver(mapping),
            allowed_subnets=["10.200.0.0/16"],
            budget=ProbeBudget(max_probes=max_probes, max_duration_s=self.t_budget_s),
            namespace_label=self._namespace,
            supervisor_approval=lambda request, assessment: True,  # DRY-RUN ONLY
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────────────────────────────────

    def _stage(
        self,
        name: str,
        t_start: float,
        status: str,
        summary: dict,
        provenance: str,
        notes: str = "",
    ) -> PipelineStageRecord:
        t_end = time.time()
        return PipelineStageRecord(
            stage=name,
            started_at=t_start,
            completed_at=t_end,
            duration_s=t_end - t_start,
            status=status,
            output_summary=summary,
            provenance=provenance,
            notes=notes,
        )

    def _compute_anomaly_scores(
        self,
        metrics: Dict[str, pd.DataFrame],
        baselines: Dict[str, Dict[str, float]],
    ) -> Dict[str, float]:
        """Return per-service max z-score over all time windows."""
        scores: Dict[str, float] = {}
        for svc, df in metrics.items():
            b = baselines.get(svc, {})
            mean = b.get("mean", float(df["value"].mean()))
            std = b.get("std", float(df["value"].std()) + 1e-9)
            z_max = float((df["value"] - mean).abs().max() / std)
            scores[svc] = z_max
        return scores

    def _default_baselines(
        self,
        metrics: Dict[str, pd.DataFrame],
    ) -> Dict[str, Dict[str, float]]:
        """Derive per-service baseline statistics from first half of window."""
        baselines: Dict[str, Dict[str, float]] = {}
        for svc, df in metrics.items():
            half = df.iloc[: max(1, len(df) // 2)]
            baselines[svc] = {
                "mean": float(half["value"].mean()),
                "std": float(half["value"].std()) + 1e-9,
            }
        return baselines

    # ─────────────────────────────────────────────────────────────────────────
    # Main run() method
    # ─────────────────────────────────────────────────────────────────────────

    def run(
        self,
        incident_window: Optional[Tuple[float, float]] = None,
        baseline_metrics: Optional[Dict[str, pd.DataFrame]] = None,
        extra_notes: str = "",
    ) -> RIFTRunRecord:
        """
        Execute the complete 17-stage RIFT pipeline.

        Fail-Closed Validation Rule:
            ALL executed probes must pass all 5 validity checks (precision,
            clean_window, concurrent_event_free, recovery_confirmed, isolation_verified)
            with usable completed lifecycles. If any probe fails validation (e.g. k/n
            valid probes where k < n, or 0 probes executed), the pipeline fails closed:
            the run ABSTAINs with final_state="ABSTAINED", records a reason
            (e.g. 'VALIDATION_FAILED: k/n probes valid'), and produces no CID evidence
            or attribution. Only when 100% of probes are valid (n/n) may the run proceed
            to CID, EBD, and potentially reach final_state="PASS".

        Args:
            incident_window: (t_start, t_end) of the incident window in seconds.
                             Defaults to the full observation window.
            baseline_metrics: pre-incident baseline DataFrames per service.
                              If None, derived from first half of observation window.
            extra_notes: free-form annotation attached to the run record.

        Returns:
            RIFTRunRecord with full provenance.
            Check .is_valid_for_gate to confirm Gate 3.5E eligibility.
        """
        run_id = str(uuid.uuid4())
        run_start = time.time()

        stage_records: List[PipelineStageRecord] = []
        intervention_records_out: List[dict] = []
        ebd_results_out: List[dict] = []
        provenance_map: Dict[str, Any] = {}

        final_state = "FAILED"
        attribution: Optional[str] = None
        attribution_confidence = "NONE"
        synthetic_sub = not self._live

        # ── STAGE 1: OBSERVE ─────────────────────────────────────────────────
        t0 = time.time()
        try:
            metrics = self.telemetry_source.collect(
                services=self.services,
                window_s=self.observe_window_s,
            )
            observe_status = "COMPLETE"
            observe_notes = (
                f"Collected {len(metrics)} service metric streams. "
                f"Source: {'PrometheusClient (live)' if self._live else 'MockTelemetry (synthetic)'}."
            )
        except NotImplementedError as exc:
            # Live Prometheus not available — record ABORTED, do not substitute
            stage_records.append(self._stage(
                "OBSERVE", t0, "ABORTED",
                {"error": str(exc), "services_requested": self.services},
                "PrometheusClient",
                notes=(
                    "Live Prometheus unavailable. "
                    "Deploy Online Boutique on Linux to enable live execution."
                ),
            ))
            return self._build_record(
                run_id, run_start, stage_records,
                "FAILED", None, "NONE",
                live_telemetry_used=False,
                synthetic_substitution=False,
                intervention_records=[],
                ebd_results=[],
                provenance=provenance_map,
                notes=(
                    "Run aborted at OBSERVE stage. "
                    "Live telemetry source raised NotImplementedError. "
                    + extra_notes
                ),
            )

        telemetry_ref = (
            f"PrometheusClient:{getattr(self.telemetry_source, 'endpoint', 'mock')}"
        )
        provenance_map["OBSERVE"] = {
            "source": telemetry_ref,
            "upstream": None,
            "telemetry_ref": telemetry_ref,
            "services": self.services,
        }
        stage_records.append(self._stage(
            "OBSERVE", t0, observe_status,
            {"n_services": len(metrics), "live": self._live},
            telemetry_ref,
            notes=observe_notes,
        ))

        # ── STAGE 2: ANOMALY DETECTION ───────────────────────────────────────
        t0 = time.time()
        baselines = baseline_metrics or {}
        if not baselines:
            baselines = self._default_baselines(metrics)
        anomaly_scores = self._compute_anomaly_scores(metrics, baselines)
        anomalous = {s: v for s, v in anomaly_scores.items() if v > self.theta_detect}
        provenance_map["ANOMALY_DETECTION"] = {
            "source": "anomaly_scores computed from OBSERVE metrics",
            "upstream": "OBSERVE",
            "telemetry_ref": telemetry_ref,
            "theta_detect": self.theta_detect,
        }
        stage_records.append(self._stage(
            "ANOMALY_DETECTION", t0, "COMPLETE",
            {"anomalous_services": list(anomalous.keys()), "scores": anomaly_scores},
            "OBSERVE",
            notes=f"{len(anomalous)} anomalous services detected (θ={self.theta_detect}).",
        ))

        if not anomalous:
            return self._build_record(
                run_id, run_start, stage_records,
                "PASS", None, "NONE",
                live_telemetry_used=self._live,
                synthetic_substitution=synthetic_sub,
                intervention_records=[],
                ebd_results=[],
                provenance=provenance_map,
                notes="No anomalous services detected. Pipeline stops at ANOMALY_DETECTION. " + extra_notes,
            )

        # ── STAGE 3: TIME-SLICED G_T ─────────────────────────────────────────
        t0 = time.time()
        ts_config = TimeSliceConfig(delta_t=self.delta_t, max_lag=1)
        try:
            tsg = build_time_sliced_graph(metrics, self.call_graph, ts_config)
            service_graph = collapse_to_service_graph(tsg)
            ts_status = "COMPLETE"
            ts_notes = (
                f"G_T built: {tsg.graph.number_of_nodes()} nodes, "
                f"{tsg.graph.number_of_edges()} edges. "
                f"Acyclic: {tsg.is_acyclic()}. Δt={self.delta_t}s."
            )
        except Exception as exc:
            ts_status = "FAILED"
            ts_notes = f"Time-slice construction failed: {exc}"
            service_graph = nx.DiGraph(self.call_graph)

        provenance_map["TIME_SLICED_GT"] = {
            "source": "graph/time_slice.py build_time_sliced_graph()",
            "upstream": "OBSERVE",
            "telemetry_ref": telemetry_ref,
            "delta_t_s": self.delta_t,
        }
        stage_records.append(self._stage(
            "TIME_SLICED_GT", t0, ts_status,
            {"n_nodes": service_graph.number_of_nodes(),
             "n_edges": service_graph.number_of_edges(),
             "acyclic": nx.is_directed_acyclic_graph(service_graph)},
            "OBSERVE",
            notes=ts_notes,
        ))

        # ── STAGE 4: ANOMALY SUBGRAPH ─────────────────────────────────────────
        t0 = time.time()
        subgraph_result = build_anomaly_subgraph(
            anomaly_scores=anomaly_scores,
            causal_graph=service_graph,
            theta_detect=self.theta_detect,
        )
        provenance_map["ANOMALY_SUBGRAPH"] = {
            "source": "graph/anomaly_subgraph.py build_anomaly_subgraph() Strategy D",
            "upstream": "ANOMALY_DETECTION + TIME_SLICED_GT",
            "telemetry_ref": telemetry_ref,
            "boundary_limited": subgraph_result.boundary_limited,
        }
        stage_records.append(self._stage(
            "ANOMALY_SUBGRAPH", t0, "COMPLETE",
            {"k": subgraph_result.k,
             "services": subgraph_result.subgraph_services,
             "boundary_limited": subgraph_result.boundary_limited,
             "pruned": subgraph_result.pruned_services},
            "ANOMALY_DETECTION + TIME_SLICED_GT",
            notes=(
                f"Strategy D: k={subgraph_result.k} services in subgraph. "
                f"boundary_limited={subgraph_result.boundary_limited}."
            ),
        ))

        subgraph_services = subgraph_result.subgraph_services
        subgraph_data = {s: metrics[s] for s in subgraph_services if s in metrics}
        subgraph_df = pd.concat(
            [df.assign(service=svc) for svc, df in subgraph_data.items()],
            ignore_index=True,
        ) if subgraph_data else pd.DataFrame()

        # ── STAGE 5: FCI ──────────────────────────────────────────────────────
        t0 = time.time()
        pag_result: Optional[PAGResult] = None
        fci_status = "SKIPPED"
        fci_notes = ""

        if len(subgraph_services) >= 2 and not subgraph_df.empty:
            try:
                pivot = subgraph_df.pivot_table(
                    index="time", columns="service", values="value", aggfunc="mean"
                ).ffill().fillna(0.0)
                pag_result = run_fci(pivot, alpha=0.05)
                fci_status = "COMPLETE"
                fci_notes = (
                    f"FCI produced PAG with {len(pag_result.edges)} edges "
                    f"over {len(pag_result.variables)} variables. "
                    f"Runtime: {pag_result.runtime_seconds:.2f}s."
                )
            except Exception as exc:
                fci_status = "FAILED"
                fci_notes = f"FCI failed: {exc}. Falling back to empty PAG."
                pag_result = PAGResult(
                    variables=subgraph_services,
                    edges=[],
                    n_samples_used=0,
                    n_variables=len(subgraph_services),
                    notes=f"Fallback empty PAG due to FCI failure: {exc}",
                )
        else:
            fci_notes = "Skipped: fewer than 2 services in subgraph."
            pag_result = PAGResult(
                variables=subgraph_services,
                edges=[],
                n_samples_used=0,
                n_variables=len(subgraph_services),
                notes="Empty PAG: subgraph too small for FCI.",
            )

        provenance_map["FCI"] = {
            "source": "fci/fci_runner.py run_fci()",
            "upstream": "ANOMALY_SUBGRAPH",
            "telemetry_ref": telemetry_ref,
            "n_variables": len(subgraph_services),
            "alpha": 0.05,
        }
        stage_records.append(self._stage(
            "FCI", t0, fci_status,
            {"n_edges": len(pag_result.edges) if pag_result else 0,
             "n_variables": len(subgraph_services),
             "hidden_confounders": len(pag_result.hidden_confounder_pairs) if pag_result else 0},
            "ANOMALY_SUBGRAPH",
            notes=fci_notes,
        ))

        # ── STAGE 6: PAG ──────────────────────────────────────────────────────
        t0 = time.time()
        directed_edges = [
            e for e in (pag_result.edges if pag_result else [])
            if e.edge_type == PAGEdgeType.DIRECTED
        ]
        bidirected_edges = [
            e for e in (pag_result.edges if pag_result else [])
            if e.edge_type == PAGEdgeType.BIDIRECTED
        ]
        bidirected_pairs = [(e.source, e.target) for e in bidirected_edges]

        provenance_map["PAG"] = {
            "source": "PAGResult from FCI stage",
            "upstream": "FCI",
            "telemetry_ref": telemetry_ref,
            "n_directed": len(directed_edges),
            "n_bidirected": len(bidirected_edges),
        }
        stage_records.append(self._stage(
            "PAG", t0, "COMPLETE",
            {"directed_edges": [(e.source, e.target) for e in directed_edges],
             "bidirected_edges": bidirected_pairs,
             "n_partially_directed": sum(
                 1 for e in (pag_result.edges if pag_result else [])
                 if e.edge_type == PAGEdgeType.PARTIALLY_DIRECTED
             )},
            "FCI",
            notes=(
                f"{len(directed_edges)} directed, {len(bidirected_edges)} bidirected edges. "
                "Bidirected edges signal potential hidden confounders."
            ),
        ))

        # ── STAGE 7: IDENTIFIABILITY ─────────────────────────────────────────
        t0 = time.time()
        identifiability_results = {}
        identifiable_pairs: List[Tuple[str, str]] = []
        non_identifiable_count = 0

        # Check identifiability for all anomalous → non-anomalous downstream pairs
        if pag_result and directed_edges:
            for edge in directed_edges:
                ident = identify_query(pag_result, edge.source, edge.target)
                identifiability_results[f"{edge.source}→{edge.target}"] = ident.status.value
                if ident.status not in (
                    IdentifiabilityStatus.NOT_IDENTIFIABLE,
                ):
                    identifiable_pairs.append((edge.source, edge.target))
                else:
                    non_identifiable_count += 1

        provenance_map["IDENTIFIABILITY"] = {
            "source": "identifiability/identifiability.py identify_query()",
            "upstream": "PAG",
            "telemetry_ref": telemetry_ref,
            "identifiable_pairs": identifiable_pairs,
            "non_identifiable_count": non_identifiable_count,
        }
        stage_records.append(self._stage(
            "IDENTIFIABILITY", t0, "COMPLETE",
            {"results": identifiability_results,
             "identifiable_count": len(identifiable_pairs),
             "non_identifiable_count": non_identifiable_count},
            "PAG",
            notes=(
                f"{len(identifiable_pairs)} identifiable pairs; "
                f"{non_identifiable_count} non-identifiable (RIFT abstains on those)."
            ),
        ))

        # ── STAGE 8: INTERVENTION CANDIDATES ─────────────────────────────────
        t0 = time.time()
        candidate_posterior: Dict[str, float] = {
            svc: anomaly_scores.get(svc, 0.0)
            for svc in subgraph_services
        }
        total_p = sum(candidate_posterior.values()) or 1.0
        candidate_posterior = {k: v / total_p for k, v in candidate_posterior.items()}

        intervention_candidates = [
            InterventionCandidate(
                service_id=svc,
                variable="lat_p99",
                intervention_type="LATENCY",
                target_value=100.0,
                nominal_value=10.0,
                description=f"Latency injection on {svc}",
            )
            for svc in subgraph_services
        ]

        provenance_map["INTERVENTION_CANDIDATES"] = {
            "source": "optimizer/cost_model.py compute_intervention_costs()",
            "upstream": "IDENTIFIABILITY + ANOMALY_DETECTION",
            "telemetry_ref": telemetry_ref,
            "n_candidates": len(intervention_candidates),
        }
        stage_records.append(self._stage(
            "INTERVENTION_CANDIDATES", t0, "COMPLETE",
            {"n_candidates": len(intervention_candidates),
             "services": [c.service_id for c in intervention_candidates]},
            "IDENTIFIABILITY + ANOMALY_DETECTION",
            notes=f"{len(intervention_candidates)} intervention candidates built.",
        ))

        # ── STAGE 9: COST SELECTION (MSIS) ───────────────────────────────────
        t0 = time.time()
        costed = compute_intervention_costs(
            candidates=intervention_candidates,
            causal_graph=service_graph,
            candidate_posterior=candidate_posterior,
            service_count=len(self.services),
        )
        msis_result = greedy_msis(
            costs=costed,
            candidate_posterior=candidate_posterior,
            theta_entropy=0.5,
            t_budget=self.t_budget_s,
        )
        selected_services = [
            c.candidate.service_id for c in msis_result.selected_interventions
        ]

        provenance_map["COST_SELECTION"] = {
            "source": "optimizer/cost_model.py greedy_msis()",
            "upstream": "INTERVENTION_CANDIDATES",
            "telemetry_ref": telemetry_ref,
            "entropy_before": msis_result.entropy_before,
            "entropy_after": msis_result.entropy_after,
            "submodularity_verified": msis_result.submodularity_verified,
        }
        stage_records.append(self._stage(
            "COST_SELECTION", t0, "COMPLETE",
            {"n_selected": len(msis_result.selected_interventions),
             "selected_services": selected_services,
             "entropy_reduction": msis_result.entropy_reduction,
             "stopped_reason": msis_result.stopped_reason,
             "submodularity_verified": msis_result.submodularity_verified},
            "INTERVENTION_CANDIDATES",
            notes=(
                f"MSIS greedy selected {len(msis_result.selected_interventions)} interventions. "
                f"Entropy {msis_result.entropy_before:.3f}→{msis_result.entropy_after:.3f} nats. "
                f"Stopped: {msis_result.stopped_reason}. "
                f"Submodularity: {msis_result.submodularity_note}"
            ),
        ))

        if not msis_result.selected_interventions:
            return self._build_record(
                run_id, run_start, stage_records,
                "ABSTAINED", None, "NONE",
                live_telemetry_used=self._live,
                synthetic_substitution=synthetic_sub,
                intervention_records=[],
                ebd_results=[],
                provenance=provenance_map,
                notes="MSIS returned no eligible interventions. RIFT ABSTAINS. " + extra_notes,
            )

        # ── STAGE 10: do(X) ───────────────────────────────────────────────────
        # Recovery P1: every probe goes through ProbeExecutor (authorise -> token ->
        # apply -> measured verify -> SLO-guarded observe -> verified rollback).
        # There is no other path to a backend in this module.
        t0 = time.time()
        outcomes: List[ProbeOutcome] = []
        do_notes_parts: List[str] = []
        executor = self._probe_executor
        selected = list(msis_result.selected_interventions)
        for ic in selected:
            req = ProbeRequest(
                incident_id=run_id,
                candidate=ic.candidate,
                cost=ic,
                namespace=self._namespace,
                source_service=self.probe_source_service,
                destination_service=ic.candidate.service_id,
                control_service=self._control_service,
                observation_s=self.post_window_s,
                poll_interval_s=self.probe_poll_interval_s,
                observe_services=list(self.services),
            )
            try:
                outcome = executor.run(req, collect_fn=self.telemetry_source.collect)
            except RollbackFailedError as exc:
                bad = getattr(exc, "outcome", None)
                if bad is not None:
                    outcomes.append(bad)
                stage_records.append(self._stage(
                    "DO_X", t0, "FAILED",
                    {"n_probes": len(outcomes), "rollback_failed": True},
                    "COST_SELECTION",
                    notes=f"ROLLBACK_FAILED: {exc}. Kill switch tripped; run halted.",
                ))
                return self._build_record(
                    run_id, run_start, stage_records, "FAILED", None, "NONE",
                    live_telemetry_used=self._live,
                    synthetic_substitution=True if not executor.is_live else synthetic_sub,
                    intervention_records=[o.summary() for o in outcomes],
                    ebd_results=[],
                    provenance=provenance_map,
                    notes="Run halted: rollback could not be verified. " + extra_notes,
                )
            outcomes.append(outcome)
            do_notes_parts.append(
                f"do({ic.candidate.service_id}: lat={ic.candidate.target_value}ms) "
                f"→ {outcome.status.value}"
                f"{' [DRY_RUN]' if outcome.dry_run else ''}"
                f"{' (' + outcome.reason + ')' if outcome.reason else ''}"
            )
        if not executor.is_live:
            # The intervention was simulated: the run can never be gate-valid.
            synthetic_sub = True

        provenance_map["DO_X"] = {
            "source": "intervention/probe_executor.py ProbeExecutor",
            "upstream": "COST_SELECTION",
            "telemetry_ref": telemetry_ref,
            "dry_run": not executor.is_live,
            "n_interventions": len(outcomes),
            "record_ids": [o.network_record.record_id for o in outcomes if o.network_record],
            "statuses": [o.status.value for o in outcomes],
        }
        stage_records.append(self._stage(
            "DO_X", t0, "COMPLETE" if outcomes else "FAILED",
            {"n_applied": sum(1 for o in outcomes if o.status == ProbeStatus.COMPLETED),
             "dry_run": not executor.is_live,
             "statuses": [o.status.value for o in outcomes]},
            "COST_SELECTION",
            notes="; ".join(do_notes_parts),
        ))

        # ── STAGE 11: INTERVENTION VALIDATION ────────────────────────────────
        # Five validity checks, each computed (or NOT_COMPUTABLE -> probe excluded).
        t0 = time.time()
        baseline_stats = baseline_stats_from(baseline_metrics, metrics)
        validity_reports: Dict[str, ValidityReport] = {}
        valid_outcomes: List[ProbeOutcome] = []
        for o in outcomes:
            net = o.network_record
            rid = net.record_id if net else f"no-record-{len(validity_reports)}"
            report = ValidityReport()
            if o.status != ProbeStatus.COMPLETED or net is None:
                report.checks["lifecycle"] = CheckResult(
                    "lifecycle", FAIL, f"probe status {o.status.value}: {o.reason}"
                )
            else:
                simulated = o.dry_run
                report.checks["precision_check"] = (
                    CheckResult("precision_check", PASS, "measured added delay within tolerance")
                    if net.precision_check_pass is True
                    else CheckResult(
                        "precision_check", PASS, "DRY_RUN: not measured (not evidence)", evidence=False
                    ) if simulated
                    else CheckResult("precision_check", FAIL, "added delay not verified")
                )
                report.checks["isolation_verified"] = (
                    CheckResult("isolation_verified", PASS, "control destination unaffected")
                    if net.isolation_verified
                    else CheckResult(
                        "isolation_verified", PASS, "DRY_RUN: not measured (not evidence)", evidence=False
                    ) if simulated
                    else CheckResult("isolation_verified", FAIL, "control destination affected")
                )
                report.checks["clean_window"] = clean_window(
                    o.request.candidate.service_id, o.observations, baseline_stats,
                    service_graph, theta=self.theta_detect,
                )
                t_a = o.t_applied or t0
                report.checks["concurrent_event_free"] = concurrent_event_free(
                    self._event_source, t_a, time.time(), margin_s=30.0
                )
                report.checks["recovery_confirmed"] = recovery_confirmed(
                    o.rollback_verified, simulated=simulated
                )
            validity_reports[rid] = report
            if report.valid and o.usable_for_attribution:
                valid_outcomes.append(o)

        all_valid = bool(outcomes) and len(valid_outcomes) == len(outcomes)
        intervention_records_out = []
        for o in outcomes:
            s = o.summary()
            net = o.network_record
            s["latency_ms"] = o.request.candidate.target_value
            s["source_service"] = o.request.candidate.service_id
            s["precision_check_pass"] = net.precision_check_pass if net else None
            s["valid"] = o in valid_outcomes
            intervention_records_out.append(s)

        provenance_map["INTERVENTION_VALIDATION"] = {
            "source": "ProbeExecutor outcome + validity_checks (5 checks)",
            "upstream": "DO_X",
            "telemetry_ref": telemetry_ref,
            "all_valid": all_valid,
            "validity_checks": {k: v.to_dict() for k, v in validity_reports.items()},
        }
        stage_records.append(self._stage(
            "INTERVENTION_VALIDATION", t0,
            "COMPLETE" if all_valid else "FAILED",
            {"all_valid": all_valid,
             "n_valid": len(valid_outcomes), "n_probes": len(outcomes),
             "checks": {k: v.to_dict() for k, v in validity_reports.items()}},
            "DO_X",
            notes=(
                f"{len(valid_outcomes)}/{len(outcomes)} probes valid. "
                "Checks: precision, clean_window, concurrent_event_free, "
                "recovery_confirmed, isolation_verified. "
                + " | ".join(
                    f"{k}: {v.reason()}" for k, v in validity_reports.items() if not v.valid
                )
            ),
        ))

        # ── STAGE 12: POST-INTERVENTION OBSERVATION ───────────────────────────
        # Metrics were collected inside each probe while its rule was active.
        t0 = time.time()
        stage_records.append(self._stage(
            "POST_OBSERVE", t0,
            "COMPLETE" if any(o.observations for o in outcomes) else "FAILED",
            {"n_probes_observed": sum(1 for o in outcomes if o.observations),
             "window_s": self.post_window_s},
            telemetry_ref,
            notes=(
                f"Post-intervention metrics collected per probe for "
                f"{sum(1 for o in outcomes if o.observations)}/{len(outcomes)} probes. "
                "No synthetic fallback: a failed collection invalidates its probe."
            ),
        ))
        provenance_map["POST_OBSERVE"] = {
            "source": telemetry_ref,
            "upstream": "DO_X + INTERVENTION_VALIDATION",
            "telemetry_ref": telemetry_ref,
            "n_probes_observed": sum(1 for o in outcomes if o.observations),
        }

        # Fail-closed validation rule: ALL executed probes must pass all validity checks.
        # If any probe fails (e.g. k/n probes valid where k < n, or 0 probes executed),
        # the run must ABSTAIN with a recorded reason ('VALIDATION_FAILED: k/n probes valid')
        # and no CID or attribution is produced.
        if not all_valid:
            invalid_reasons = " | ".join(
                f"{k}: {v.reason()}" for k, v in validity_reports.items() if not v.valid
            ) or ("no probes executed" if not outcomes else "probe validation failed")
            reason_msg = f"VALIDATION_FAILED: {len(valid_outcomes)}/{len(outcomes)} probes valid. {invalid_reasons}"
            return self._build_record(
                run_id, run_start, stage_records,
                "ABSTAINED", None, "NONE",
                live_telemetry_used=self._live,
                synthetic_substitution=synthetic_sub,
                intervention_records=intervention_records_out,
                ebd_results=[],
                provenance=provenance_map,
                notes=(
                    f"ABSTAIN: {reason_msg} " + extra_notes
                ),
            )
        selected_services = [o.request.candidate.service_id for o in valid_outcomes]

        # ── STAGE 13: CID ─────────────────────────────────────────────────────
        t0 = time.time()
        # Sprint 4.2.4: canonical CID identity = (intervened service X, outcome service Y).
        # For each valid do(X) we compare Y's baseline vs post-intervention distribution for
        # every OTHER observed service Y.
        # Baseline for Y is its PRE-INCIDENT distribution (caller-supplied baseline_metrics, else
        # the first half of the observation window, consistent with _default_baselines). Using the
        # incident window itself would fold the fault into the "baseline" and make CID > 0 even
        # when the intervention had no effect.
        # Recovery P1: only outcomes with a COMPLETED lifecycle, verified rollback and all five
        # validity checks passing are admitted here.
        cid_store = CIDEvidenceStore()
        for o in valid_outcomes:
            if not o.usable_for_attribution:  # defensive: failed lifecycles never reach CID
                continue
            x = o.request.candidate.service_id
            post_metrics = o.observations
            for y in sorted(metrics):
                if y == x or y not in post_metrics:
                    continue
                if baseline_metrics and y in baseline_metrics:
                    base_vals = baseline_metrics[y]["value"].values
                else:
                    base_vals = metrics[y]["value"].values[: max(1, len(metrics[y]) // 2)]
                cid = compute_cid(
                    baseline_samples=base_vals,
                    post_intervention_samples=post_metrics[y]["value"].values,
                    source_variable=x,
                    target_variable=y,
                    t_intervention=o.t_applied or time.time(),
                    intervention_record_id=o.network_record.record_id,
                    n_bootstrap=200,   # reduced for runtime budget
                    n_permutations=1000,
                )
                cid_store.add(cid)
        cid_results = cid_store

        provenance_map["CID"] = {
            "source": "cid/cid.py compute_cid() W1 Wasserstein",
            "upstream": "POST_OBSERVE (valid probes only) + baseline from OBSERVE",
            "telemetry_ref": telemetry_ref,
            "n_pairs": len(cid_store),
            "schema": "rift.cid_evidence/1",
            "metric": "Wasserstein W1",
            "theta_cid": "0.1 * IQR_baseline",
        }
        stage_records.append(self._stage(
            "CID", t0, "COMPLETE",
            {"n_pairs": len(cid_store),
             "grades": {k.as_legacy_string(): v.grade.value for k, v in cid_store},
             "exceeds_threshold": {
                 k.as_legacy_string(): v.exceeds_threshold for k, v in cid_store
             }},
            "POST_OBSERVE",
            notes=(
                f"CID computed for {len(cid_store)} (intervened, outcome) pairs. "
                "Primary metric: W1 Wasserstein. θ_cid = 0.1×IQR_baseline."
            ),
        ))

        # ── STAGE 14: EBD ─────────────────────────────────────────────────────
        t0 = time.time()
        if incident_window is None:
            all_times = [t for df in metrics.values() for t in df["time"].tolist()]
            t_min = min(all_times) if all_times else 0.0
            t_max = max(all_times) if all_times else 300.0
            incident_window = (t_min, t_max)

        ebd_candidates = compute_ebd(
            metrics=metrics,
            baselines=baselines,
            pag_result=pag_result,
            incident_window=incident_window,
            cid_results=cid_results,
            delta_t=self.delta_t,
            theta_detect=self.theta_detect,
        )

        ebd_results_out = [
            {
                "result_id": r.result_id,
                "service_id": r.service_id,
                "t_star": r.t_star,
                "confidence": r.confidence,
                "r1_pass": r.r1_pass,
                "r2_pass": r.r2_pass,
                "r3_pass": r.r3_pass,
                "r4_pass": r.r4_pass,
                "boundary_limited": r.boundary_limited,
                "anomaly_score": r.anomaly_score,
                "identifiability_state": r.identifiability_state,
                "causal_path_kind": r.causal_path_kind,
                "evidence_type": r.evidence_type,
            }
            for r in ebd_candidates
        ]

        provenance_map["EBD"] = {
            "source": "ebd/ebd.py compute_ebd()",
            "upstream": "CID + ANOMALY_DETECTION + FCI",
            "telemetry_ref": telemetry_ref,
            "n_candidates": len(ebd_candidates),
            "incident_window": incident_window,
        }
        stage_records.append(self._stage(
            "EBD", t0, "COMPLETE",
            {"n_candidates": len(ebd_candidates),
             "top_candidate": ebd_results_out[0] if ebd_results_out else None},
            "CID + ANOMALY_DETECTION + FCI",
            notes=(
                f"{len(ebd_candidates)} EBD candidates. "
                f"Top: {ebd_results_out[0]['service_id'] if ebd_results_out else 'none'} "
                f"confidence={ebd_results_out[0]['confidence'] if ebd_results_out else 'NONE'}."
            ),
        ))

        # ── STAGE 15: GRAPH UPDATE ────────────────────────────────────────────
        t0 = time.time()
        cl_engine = ClosedLoop()
        edge_confidences: Dict[Tuple[str, str], float] = {}
        for src, dst in service_graph.edges():
            edge_confidences[(src, dst)] = 0.5

        cl_state = ClosedLoopState(
            current_state=RIFTState.UPDATE,
            causal_graph=service_graph.copy(),
            edge_confidences=edge_confidences,
            candidate_posterior=candidate_posterior.copy(),
            budget_remaining=self.t_budget_s,
        )

        # Apply evidence from each CID result (canonical (intervened, outcome) identity)
        for svc in selected_services:
            by_outcome = cid_store.for_intervened(svc)
            for outcome, cid in sorted(by_outcome.items()):
                if cid.w1_estimate is not None:
                    cl_state = cl_engine.update_edge_confidence(cl_state, svc, outcome, cid.w1_estimate)
            valid = [c.w1_estimate for c in by_outcome.values() if c.w1_estimate is not None]
            if valid:
                cl_state = cl_engine.update_candidate_posterior(cl_state, svc, max(valid))

        provenance_map["GRAPH_UPDATE"] = {
            "source": "loop/closed_loop.py ClosedLoop.update_edge_confidence() + update_candidate_posterior()",
            "upstream": "CID + EBD",
            "telemetry_ref": telemetry_ref,
            "structure_changed": cl_state.structure_changed,
            "iteration": cl_state.iteration,
        }
        stage_records.append(self._stage(
            "GRAPH_UPDATE", t0, "COMPLETE",
            {"structure_changed": cl_state.structure_changed,
             "iteration": cl_state.iteration,
             "top_posterior": sorted(
                 cl_state.candidate_posterior.items(), key=lambda x: -x[1]
             )[:3]},
            "CID + EBD",
            notes=(
                f"Edge confidences and posterior updated. "
                f"Structure changed: {cl_state.structure_changed}. "
                f"Posterior entropy: {cl_engine.posterior_entropy(cl_state):.3f} nats."
            ),
        ))

        # ── STAGE 16: ATTRIBUTION / ABSTENTION ────────────────────────────────
        t0 = time.time()
        if ebd_candidates:
            top_ebd = ebd_candidates[0]
            attribution = top_ebd.service_id
            attribution_confidence = top_ebd.confidence
        else:
            attribution = None
            attribution_confidence = "NONE"

        # RIFT abstains if top EBD is NONE, boundary_limited with no CID support, or
        # NOT_IDENTIFIABLE (bidirected edge adjacent -> possible hidden confounder) with
        # no interventional (R4) evidence. Sprint 4.2.3: the last clause was missing, so
        # a confounder-adjacent candidate was reported as a PASS attribution.
        abstain = (
            attribution_confidence == "NONE" or
            (ebd_candidates and ebd_candidates[0].boundary_limited and not ebd_candidates[0].r4_pass) or
            (ebd_candidates and ebd_candidates[0].identifiability_state == "NOT_IDENTIFIABLE"
             and not ebd_candidates[0].r4_pass)
        )
        if abstain:
            attribution = None
            attribution_confidence = "NONE"
            final_state = "ABSTAINED"
        else:
            final_state = "PASS"

        provenance_map["ATTRIBUTION_ABSTENTION"] = {
            "source": "EBD top candidate + identifiability check",
            "upstream": "EBD + GRAPH_UPDATE",
            "telemetry_ref": telemetry_ref,
            "attribution": attribution,
            "confidence": attribution_confidence,
            "abstained": abstain,
        }
        stage_records.append(self._stage(
            "ATTRIBUTION_ABSTENTION", t0, "COMPLETE",
            {"attribution": attribution,
             "confidence": attribution_confidence,
             "abstained": abstain},
            "EBD + GRAPH_UPDATE",
            notes=(
                f"Attribution: {attribution!r} ({attribution_confidence}). "
                f"Abstained: {abstain}."
            ),
        ))

        # ── STAGE 17: STOP ─────────────────────────────────────────────────────
        t0 = time.time()
        should_stop, stop_reason = cl_engine.check_stopping(cl_state)
        stop_notes = (
            f"Stopping condition: {stop_reason if stop_reason else 'iteration_limit'}. "
            f"Entropy: {cl_engine.posterior_entropy(cl_state):.3f} nats. "
            f"Budget remaining: {cl_state.budget_remaining:.1f}s."
        )

        provenance_map["STOP"] = {
            "source": "loop/closed_loop.py ClosedLoop.check_stopping()",
            "upstream": "GRAPH_UPDATE",
            "telemetry_ref": telemetry_ref,
            "should_stop": should_stop,
            "stop_reason": stop_reason or "ITERATION_COMPLETE",
        }
        stage_records.append(self._stage(
            "STOP", t0, "COMPLETE",
            {"should_stop": should_stop,
             "stop_reason": stop_reason or "ITERATION_COMPLETE",
             "entropy_final": cl_engine.posterior_entropy(cl_state),
             "budget_remaining_s": cl_state.budget_remaining},
            "GRAPH_UPDATE",
            notes=stop_notes,
        ))

        # Each probe was rolled back (and verified) inside ProbeExecutor.run().

        return self._build_record(
            run_id, run_start, stage_records,
            final_state, attribution, attribution_confidence,
            live_telemetry_used=self._live,
            synthetic_substitution=synthetic_sub,
            intervention_records=intervention_records_out,
            ebd_results=ebd_results_out,
            provenance=provenance_map,
            notes=extra_notes,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Record construction
    # ─────────────────────────────────────────────────────────────────────────

    def _build_record(
        self,
        run_id: str,
        run_start: float,
        stage_records: List[PipelineStageRecord],
        final_state: str,
        attribution: Optional[str],
        attribution_confidence: str,
        live_telemetry_used: bool,
        synthetic_substitution: bool,
        intervention_records: List[dict],
        ebd_results: List[dict],
        provenance: dict,
        notes: str,
    ) -> RIFTRunRecord:
        total_duration = time.time() - run_start
        return RIFTRunRecord(
            run_id=run_id,
            started_at=run_start,
            pipeline_stages=stage_records,
            final_state=final_state,
            attribution=attribution,
            attribution_confidence=attribution_confidence,
            live_telemetry_used=live_telemetry_used,
            synthetic_substitution=synthetic_substitution,
            intervention_records=intervention_records,
            ebd_results=ebd_results,
            total_duration_s=total_duration,
            provenance=provenance,
            notes=notes,
        )
