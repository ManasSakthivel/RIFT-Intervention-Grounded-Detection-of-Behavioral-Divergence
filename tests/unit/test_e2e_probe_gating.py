"""Defect 4 — validity checks are computed (or fail closed), and a failed probe never reaches CID.

Also: e2e runner has exactly one probe path (ProbeExecutor), no dead _safety_checker, no literal-True checks.
"""
from __future__ import annotations

import ast
import inspect
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import networkx as nx
import numpy as np
import pandas as pd
import pytest

import src.rift.pipeline.e2e_runner as e2e
from src.rift.intervention.budget import ProbeBudget
from src.rift.intervention.destination import StaticMapResolver
from src.rift.intervention.probe_executor import ProbeExecutor, ProbeStatus
from src.rift.intervention.validity_checks import (
    FAIL, NOT_COMPUTABLE, PASS, CheckResult, PrometheusEventSource, SyntheticEventSource,
    ValidityReport, baseline_stats_from, clean_window, concurrent_event_free, recovery_confirmed,
)
from src.rift.pipeline.e2e_runner import RIFTEndToEndRunner
from src.rift.safety.safety import SafetyController
from src.rift.safety.slo_guard import SLISpec, SLOGuard
from tests.integration.test_sprint424_cid_r4_integration import _Telemetry
from tests.support.builders import NS, WatchdogFactory, new_backend, new_kernel

# ----------------------------------------------------------------------------
# validity_checks
# ----------------------------------------------------------------------------

def _df(vals):
    return pd.DataFrame({"time": [float(i) for i in range(len(vals))], "value": list(vals)})


def _graph():
    g = nx.DiGraph()
    g.add_edge("X", "D")          # D is a descendant of X
    g.add_node("N")               # unrelated
    return g


STATS = {"N": (10.0, 1.0, 20), "D": (10.0, 1.0, 20), "X": (10.0, 1.0, 20)}


class TestCleanWindow:
    def test_pass_when_non_descendants_unchanged_and_descendants_exempt(self):
        post = {"X": _df([99] * 5), "D": _df([99] * 5), "N": _df([10.2, 9.8, 10.1, 10.0, 9.9])}
        r = clean_window("X", post, STATS, _graph())
        assert r.status == PASS and "N" in r.detail

    def test_fail_when_non_descendant_shifted(self):
        post = {"N": _df([20.0] * 5)}
        r = clean_window("X", post, STATS, _graph())
        assert r.status == FAIL and "'N'" in r.detail

    def test_shifted_descendant_is_not_a_failure(self):
        assert clean_window("X", {"D": _df([50] * 5)}, STATS, _graph()).status == PASS

    @pytest.mark.parametrize("post, stats", [
        ({"N": _df([10, 10])}, STATS),                                   # too few post samples
        ({"N": _df([10] * 5)}, {"N": (10.0, 1.0, 2)}),                   # too few baseline samples
        ({"N": _df([10] * 5)}, {"N": (10.0, 0.0, 20)}),                  # degenerate std
        ({"N": _df([10] * 5)}, {}),                                      # no baseline at all
        ({"N": _df([float("nan")] * 5)}, STATS),                         # only NaN
    ])
    def test_not_computable_fails_closed(self, post, stats):
        assert clean_window("X", post, stats, _graph()).status == NOT_COMPUTABLE

    def test_baseline_stats_default_is_first_half(self):
        s = baseline_stats_from(None, {"N": _df([1, 2, 3, 4, 100, 100, 100, 100])})
        assert s["N"][2] == 4 and s["N"][0] == 2.5
        s2 = baseline_stats_from({"N": _df([5, 5, 6, 6])}, {"N": _df([1, 2, 3, 4])})
        assert s2["N"][0] == 5.5


class TestConcurrentEvents:
    def test_no_source_is_not_computable(self):
        assert concurrent_event_free(None, 0, 10).status == NOT_COMPUTABLE

    def test_synthetic_source_passes_but_is_flagged_not_evidence(self):
        r = concurrent_event_free(SyntheticEventSource(), 0, 10)
        assert r.status == PASS and r.evidence is False

    def test_events_fail(self):
        class Src:
            is_evidence = True

            def concurrent_events(self, a, b, m):
                return [{"name": "deploy"}]
        r = concurrent_event_free(Src(), 0, 10)
        assert r.status == FAIL and r.evidence is True

    def test_source_error_is_not_computable(self):
        class Src:
            def concurrent_events(self, a, b, m):
                raise OSError("down")
        assert concurrent_event_free(Src(), 0, 10).status == NOT_COMPUTABLE

    @pytest.mark.parametrize("value, status", [("0", PASS), ("2", FAIL)])
    def test_prometheus_event_source(self, value, status):
        seen = {}

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                seen["p"] = self.path
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"status": "success", "data": {"result": [
                    {"value": [1, value]}]}}).encode())

            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            src = PrometheusEventSource(f"http://127.0.0.1:{srv.server_port}", {"restarts": "changes(x[{window}])"})
            assert concurrent_event_free(src, 100.0, 160.0).status == status
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(seen["p"]).query)["query"][0]
            assert q == "changes(x[120s])"                       # {window} = (160-100) + 2*30
        finally:
            srv.shutdown()

    def test_prometheus_empty_result_is_not_computable(self):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"success","data":{"result":[]}}')

            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            src = PrometheusEventSource(f"http://127.0.0.1:{srv.server_port}", {"r": "q[{window}]"})
            assert concurrent_event_free(src, 0, 10).status == NOT_COMPUTABLE
        finally:
            srv.shutdown()

    def test_prometheus_source_needs_queries(self):
        with pytest.raises(ValueError):
            PrometheusEventSource("http://x", {})


class TestRecoveryAndReport:
    @pytest.mark.parametrize("rb, sim, status, ev", [
        (True, False, PASS, True), (True, True, PASS, False), (False, False, FAIL, True), (None, False, NOT_COMPUTABLE, True),
    ])
    def test_recovery(self, rb, sim, status, ev):
        r = recovery_confirmed(rb, sim)
        assert r.status == status and r.evidence is ev
        if status == PASS:
            assert "metric-level recovery" in r.detail and "not implemented" in r.detail

    def test_report_valid_only_if_all_pass_and_empty_is_invalid(self):
        assert not ValidityReport().valid
        ok = ValidityReport({"a": CheckResult("a", PASS), "b": CheckResult("b", PASS)})
        assert ok.valid
        for bad in (FAIL, NOT_COMPUTABLE):
            rep = ValidityReport({"a": CheckResult("a", PASS), "b": CheckResult("b", bad, "why")})
            assert not rep.valid and "b=" in rep.reason()


# ----------------------------------------------------------------------------
# e2e runner: static properties
# ----------------------------------------------------------------------------

def test_e2e_runner_has_no_literal_true_validity_values_and_no_dead_safety_checker():
    src = inspect.getsource(e2e)
    tree = ast.parse(src)
    names = {"clean_window", "concurrent_event_free", "recovery_confirmed"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if isinstance(k, ast.Constant) and k.value in names:
                    assert not (isinstance(v, ast.Constant) and v.value is True), k.value
        if isinstance(node, ast.Assign):
            for t in node.targets:
                nm = t.id if isinstance(t, ast.Name) else getattr(t, "attr", None)
                if nm in names:
                    assert not (isinstance(node.value, ast.Constant) and node.value.value is True), nm
    assert "_safety_checker" not in src
    assert "NetworkInterventionEngine" not in src


# ----------------------------------------------------------------------------
# e2e runner: gating behaviour
# ----------------------------------------------------------------------------

def _graph3():
    g = nx.DiGraph()
    g.add_edge("A", "B")
    g.add_node("C")
    return g


def _runner(**kw):
    kw.setdefault("post_window_s", 300.0)
    kw.setdefault("observe_window_s", 600.0)
    return RIFTEndToEndRunner(kw.pop("telemetry", None) or _Telemetry(400.0), ["A", "B", "C"], _graph3(), **kw)


def _stage(rec, name):
    return next(s for s in rec.pipeline_stages if s.stage == name)


def test_dry_run_false_without_executor_raises():
    with pytest.raises(ValueError, match="requires an explicit ProbeExecutor"):
        _runner(dry_run=False)


def test_live_executor_conflicts_with_dry_run_flag(tmp_path):
    ex = _live_executor(tmp_path)[0]
    with pytest.raises(ValueError, match="conflicts"):
        _runner(dry_run=True, probe_executor=ex)


def test_default_thresholds_deny_high_blast_radius_probe_and_it_is_excluded_from_cid():
    runner = _runner(dry_run=True)                         # default SafetyController thresholds
    rec = runner.run()
    by_svc = {o.request.candidate.service_id: o for o in runner._probe_executor.outcomes}
    assert by_svc["A"].status == ProbeStatus.DENIED and "blast_radius" in by_svc["A"].reason
    assert not by_svc["A"].usable_for_attribution
    assert "CID" not in [s.stage for s in rec.pipeline_stages]      # fail closed: no CID produced on validation failure
    assert _stage(rec, "INTERVENTION_VALIDATION").status == "FAILED"
    assert rec.final_state == "ABSTAINED"
    assert rec.attribution_confidence == "NONE"
    assert rec.attribution is None
    assert rec.is_valid_for_gate is False


def test_live_telemetry_without_event_source_abstains_with_reason():
    class LiveTelemetry(_Telemetry):
        is_live = True
    runner = _runner(telemetry=LiveTelemetry(400.0), dry_run=True,
                     safety_kwargs={"max_blast_radius": 1.0, "max_sla_impact": 1.0})
    rec = runner.run()
    assert rec.attribution_confidence == "NONE" and rec.attribution is None
    assert rec.final_state == "ABSTAINED"
    checks = rec.provenance["INTERVENTION_VALIDATION"]["validity_checks"]
    assert checks and all(
        c["checks"]["concurrent_event_free"]["status"] == NOT_COMPUTABLE for c in checks.values()
    )
    assert "concurrent_event_free" in rec.notes and "NOT_COMPUTABLE" in rec.notes
    assert rec.is_valid_for_gate is False


def test_dry_run_is_flagged_synthetic_and_never_gate_valid():
    rec = _runner(dry_run=True, safety_kwargs={"max_blast_radius": 1.0, "max_sla_impact": 1.0}).run()
    assert rec.synthetic_substitution is True and rec.is_valid_for_gate is False
    checks = rec.provenance["INTERVENTION_VALIDATION"]["validity_checks"]
    assert all(c["checks"]["recovery_confirmed"]["evidence"] is False for c in checks.values())
    assert all(c["checks"]["concurrent_event_free"]["evidence"] is False for c in checks.values())
    assert all(c["checks"]["precision_check"]["evidence"] is False for c in checks.values())


def _live_executor(tmp_path, kernel_setup=None):
    kernel = new_kernel(base_rtt_ms={"10.200.0.2": 1.0, "10.200.0.3": 1.0, "10.200.0.4": 1.0, "10.200.0.9": 1.0})
    if kernel_setup:
        kernel_setup(kernel)
    safety = SafetyController(approved_namespaces=[NS], max_blast_radius=1.0, max_sla_impact=1.0, t_budget=5000.0,
                              kill_switch_file=str(tmp_path / "KILL"))
    backend = new_backend(kernel, WatchdogFactory())
    t = {"t": 0.0}

    def sleep(d):
        t["t"] += d
    ex = ProbeExecutor(
        backend, safety,
        StaticMapResolver({"A": "10.200.0.2", "B": "10.200.0.3", "C": "10.200.0.4", "rift-control": "10.200.0.9"}),
        ["10.200.0.0/24"], ProbeBudget(5, 5000.0),
        slo_guard=SLOGuard([SLISpec("p99", "q", 1.0)], lambda q: [0.1]),
        supervisor_approval=lambda r, a: True, clock=lambda: t["t"], sleep=sleep,
        install_signal_handlers=False,
    )
    return ex, kernel


def test_failed_lifecycle_never_flows_into_cid(tmp_path):
    ex, kernel = _live_executor(tmp_path, lambda k: k.fail_on("add:netem", persist=True))
    tele = _Telemetry(400.0)
    runner = _runner(telemetry=tele, dry_run=False, probe_executor=ex, probe_poll_interval_s=100.0)
    rec = runner.run()
    assert [o.status for o in ex.outcomes] == [ProbeStatus.APPLY_FAILED] * 3
    assert tele.calls == 1                                  # no post-intervention collection happened
    assert "CID" not in [s.stage for s in rec.pipeline_stages]      # CID stage never reached
    assert rec.attribution_confidence == "NONE" and rec.final_state == "ABSTAINED"
    assert "lifecycle=FAIL" in rec.notes and "APPLY_FAILED" in rec.notes
    assert kernel.state()["qdisc"][0]["kind"] == "noqueue"  # nothing left behind


def test_live_executor_happy_path_flows_through_all_five_checks(tmp_path):
    ex, kernel = _live_executor(tmp_path)

    class Events:
        is_evidence = True

        def concurrent_events(self, a, b, m):
            return []
    tele = _Telemetry(400.0)
    runner = _runner(telemetry=tele, dry_run=False, probe_executor=ex, event_source=Events(),
                     probe_poll_interval_s=100.0)
    rec = runner.run()
    assert all(o.status in (ProbeStatus.COMPLETED,) for o in ex.outcomes), [o.reason for o in ex.outcomes]
    assert all(o.verification_measured and o.rollback_verified for o in ex.outcomes)
    checks = rec.provenance["INTERVENTION_VALIDATION"]["validity_checks"]
    names = {"precision_check", "isolation_verified", "clean_window", "concurrent_event_free", "recovery_confirmed"}
    assert all(set(c["checks"]) == names for c in checks.values())
    assert all(c["checks"]["precision_check"]["evidence"] and c["checks"]["recovery_confirmed"]["evidence"]
               for c in checks.values())
    assert kernel.state()["qdisc"][0]["kind"] == "noqueue"


def test_rollback_failure_halts_run_and_trips_kill_switch(tmp_path):
    ex, kernel = _live_executor(tmp_path, lambda k: k.fail_on("del:root_prio", persist=True))
    runner = _runner(dry_run=False, probe_executor=ex, probe_poll_interval_s=100.0)
    rec = runner.run()
    assert rec.final_state == "FAILED" and ex.safety.kill_switch_active
    assert len(ex.outcomes) == 1                            # run halted at the first unverifiable rollback
    assert rec.attribution_confidence == "NONE"


def test_probe_budget_applies_to_pipeline_requests(tmp_path):
    runner = _runner(dry_run=True, max_probes=1, safety_kwargs={"max_blast_radius": 1.0, "max_sla_impact": 1.0})
    runner.run()
    st = [o.status for o in runner._probe_executor.outcomes]
    assert st.count(ProbeStatus.COMPLETED) == 1 and st.count(ProbeStatus.BUDGET_EXHAUSTED) == 2
