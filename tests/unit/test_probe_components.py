"""Unit tests for the probe-path building blocks (macOS-runnable, no kernel)."""
from __future__ import annotations

import json
import math
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src.rift.intervention import tc_plan, ttl_watchdog
from src.rift.intervention.budget import BudgetExhausted, BudgetLedger, ProbeBudget
from src.rift.intervention.command_runner import CommandResult, TranscriptRunner
from src.rift.intervention.delay_measurement import (
    MeasurementError, evaluate_added_delay, parse_ping_rtts_ms,
)
from src.rift.intervention.destination import (
    ContainerRuntimeResolver, DestinationError, DestinationPolicy, StaticMapResolver,
)
from src.rift.safety.safety import HardStopReason, SafetyController, SafetyDecision
from src.rift.safety.slo_guard import SLISpec, SLOGuard, prometheus_instant_fetch

# ----------------------------------------------------------------------------
# 1b destination resolver / policy
# ----------------------------------------------------------------------------

POLICY = DestinationPolicy(["10.200.0.0/24"])


@pytest.mark.parametrize(
    "value, msg",
    [
        ("", "empty"),
        (None, "empty"),
        ("   ", "empty"),
        ("0.0.0.0", "unspecified"),
        ("127.0.0.1", "loopback"),
        ("127.1.2.3", "loopback"),
        ("10.200.0.1", "own address"),
        ("::1", "not IPv4"),
        ("::", "not IPv4"),
        ("2001:db8::1", "not IPv4"),
        ("::ffff:10.200.0.5", "not IPv4"),
        ("10.200.0.300", "not an IP address"),
        ("localhost", "not an IP address"),
        ("10.0.0.1", "outside allow-listed"),
        ("10.200.1.5", "outside allow-listed"),
        ("192.168.1.1", "outside allow-listed"),
        ("255.255.255.255", "reserved"),
        ("224.1.1.1", "multicast"),
        ("169.254.0.5", "link-local"),
    ],
)
def test_destination_policy_rejects(value, msg):
    with pytest.raises(DestinationError, match=msg):
        POLICY.validate(value, ["10.200.0.1"])


def test_destination_policy_accepts_in_subnet_and_normalises():
    assert POLICY.validate(" 10.200.0.7 ", ["10.200.0.1"]) == "10.200.0.7"


def test_destination_policy_with_no_subnets_fails_closed():
    with pytest.raises(DestinationError, match="fail closed"):
        DestinationPolicy([]).validate("10.200.0.7")


def test_destination_policy_rejects_ipv6_subnet_config():
    with pytest.raises(ValueError):
        DestinationPolicy(["fd00::/64"])


def test_static_resolver_unknown_service():
    with pytest.raises(DestinationError, match="no address configured"):
        StaticMapResolver({"a": "10.200.0.2"}).resolve("b")
    assert StaticMapResolver({"a": "10.200.0.2"}).resolve("a") == "10.200.0.2"


def test_container_runtime_resolver_uses_inspect_and_requires_single_ip():
    calls = []

    def runner(argv, t=10.0):
        calls.append(list(argv))
        if argv[-1] == "rift-cart":
            return CommandResult(0, "10.200.0.9 \n")
        if argv[-1] == "rift-multi":
            return CommandResult(0, "10.200.0.9 10.200.1.9 \n")
        return CommandResult(1, "", "no such container")

    r = ContainerRuntimeResolver(runner, "podman")
    assert r.resolve("cart") == "10.200.0.9"
    assert calls[0][:2] == ["podman", "inspect"]
    with pytest.raises(DestinationError, match="exactly one IP"):
        r.resolve("multi")
    with pytest.raises(DestinationError, match="inspect failed"):
        r.resolve("gone")
    with pytest.raises(ValueError):
        ContainerRuntimeResolver(runner, "rm")


# ----------------------------------------------------------------------------
# 5 budget ledger
# ----------------------------------------------------------------------------

class TestBudgetLedger:
    def test_probe_count_exhaustion(self):
        led = BudgetLedger(ProbeBudget(2, 1000.0))
        led.reserve("inc", 10)
        led.commit("inc", 10)
        led.reserve("inc", 10)
        led.commit("inc", 10)
        with pytest.raises(BudgetExhausted, match="probe count"):
            led.reserve("inc", 10)

    def test_duration_exhaustion_counts_committed_actual_time(self):
        led = BudgetLedger(ProbeBudget(10, 100.0))
        led.reserve("inc", 60)
        led.commit("inc", 60)
        with pytest.raises(BudgetExhausted, match="duration"):
            led.reserve("inc", 60)
        led.reserve("inc", 40)             # exactly fits

    def test_attempt_that_never_commits_still_consumes_a_slot(self):
        led = BudgetLedger(ProbeBudget(1, 1000.0))
        led.reserve("inc", 1)
        with pytest.raises(BudgetExhausted):
            led.reserve("inc", 1)

    def test_incidents_are_independent(self):
        led = BudgetLedger(ProbeBudget(1, 100.0))
        led.reserve("a", 10)
        led.reserve("b", 10)

    def test_ledger_persists_across_instances(self, tmp_path):
        p = str(tmp_path / "ledger.json")
        l1 = BudgetLedger(ProbeBudget(2, 100.0), p)
        l1.reserve("inc", 10)
        l1.commit("inc", 10)
        l2 = BudgetLedger(ProbeBudget(2, 100.0), p)
        assert l2.used("inc") == {"probes": 1, "duration_s": 10.0}
        l2.reserve("inc", 10)
        with pytest.raises(BudgetExhausted):
            BudgetLedger(ProbeBudget(2, 100.0), p).reserve("inc", 10)

    def test_zero_budget_refuses_everything_and_negative_rejected(self):
        with pytest.raises(BudgetExhausted):
            BudgetLedger(ProbeBudget(0, 100.0)).reserve("i", 1)
        with pytest.raises(ValueError):
            ProbeBudget(-1, 1.0)


# ----------------------------------------------------------------------------
# 3 SLO guard + kill switch
# ----------------------------------------------------------------------------

def _guard(fetch, **kw):
    return SLOGuard([SLISpec("p99", "q_p99", 1.0, "gt"), SLISpec("avail", "q_av", 0.99, "lt")], fetch, **kw)


class TestSLOGuard:
    def test_no_breach(self):
        g = _guard(lambda q: [0.5] if q == "q_p99" else [0.999])
        p = g.poll()
        assert not p.breaches and not p.unavailable and not p.abort_unavailable

    def test_gt_breach_uses_worst_series(self):
        g = _guard(lambda q: [0.2, 1.7] if q == "q_p99" else [1.0])
        assert [r.name for r in g.poll().breaches] == ["p99"]

    def test_lt_breach(self):
        g = _guard(lambda q: [0.1] if q == "q_p99" else [0.5, 0.97])
        assert [r.name for r in g.poll().breaches] == ["avail"]

    def test_threshold_is_strict(self):
        g = _guard(lambda q: [1.0] if q == "q_p99" else [0.99])
        assert not g.poll().breaches

    @pytest.mark.parametrize("bad", [[], [math.nan], [math.inf]])
    def test_missing_nan_inf_data_is_unavailable_not_ok(self, bad):
        g = _guard(lambda q: bad if q == "q_p99" else [1.0])
        p = g.poll()
        assert [r.name for r in p.unavailable] == ["p99"] and p.abort_unavailable

    def test_fetch_exception_is_unavailable_with_error_text(self):
        def f(q):
            raise OSError("connection refused")
        p = _guard(f).poll()
        assert p.abort_unavailable and "connection refused" in p.unavailable[0].error

    def test_tolerated_consecutive_unavailable_then_abort_then_reset(self):
        state = {"bad": True}
        g = _guard(lambda q: [] if state["bad"] else ([0.1] if q == "q_p99" else [1.0]),
                   max_consecutive_unavailable=1)
        assert not g.poll().abort_unavailable
        assert g.poll().abort_unavailable
        state["bad"] = False
        assert g.poll().consecutive_unavailable == 0

    def test_guard_needs_slis_and_valid_comparator(self):
        with pytest.raises(ValueError):
            SLOGuard([], lambda q: [1.0])
        with pytest.raises(ValueError):
            SLISpec("x", "q", 1.0, "eq")

    def test_from_dict_configurable_queries_and_thresholds(self):
        g = SLOGuard.from_dict(
            {"prometheus_url": "http://unused", "max_consecutive_unavailable": 2,
             "slis": [{"name": "e", "query": "rate(err[1m])", "threshold": 0.05}]},
            fetch=lambda q: [0.06] if q == "rate(err[1m])" else [],
        )
        assert g.max_consecutive_unavailable == 2
        assert g.poll().breaches[0].value == 0.06

    def test_prometheus_instant_fetch_parses_http_api(self):
        seen = {}

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                seen["path"] = self.path
                body = json.dumps({"status": "success", "data": {"resultType": "vector", "result": [
                    {"metric": {}, "value": [1.0, "0.42"]}, {"metric": {}, "value": [1.0, "0.9"]}]}})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *a):  # silence
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            f = prometheus_instant_fetch(f"http://127.0.0.1:{srv.server_port}")
            assert f("up{job='x'}") == [0.42, 0.9]
            assert seen["path"].startswith("/api/v1/query?query=up")
        finally:
            srv.shutdown()

    def test_prometheus_error_status_raises(self):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"error","error":"bad query"}')

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with pytest.raises(ValueError, match="bad query"):
                prometheus_instant_fetch(f"http://127.0.0.1:{srv.server_port}")("x")
        finally:
            srv.shutdown()


class TestSafetyControllerDuring:
    def _sc(self, **kw):
        return SafetyController(approved_namespaces=["rift-eval-x"], **kw)

    def test_breach_aborts_with_slo_breach(self):
        a = self._sc().assess_during_intervention(slo_guard=_guard(lambda q: [5.0] if q == "q_p99" else [1.0]))
        assert a.decision == SafetyDecision.SAFE_ABORT and a.hard_stop_reason == HardStopReason.SLO_BREACH
        assert "p99" in a.notes

    def test_unavailable_aborts_fail_closed(self):
        a = self._sc().assess_during_intervention(slo_guard=_guard(lambda q: []))
        assert a.hard_stop_reason == HardStopReason.SLO_UNAVAILABLE

    def test_healthy_passes(self):
        a = self._sc().assess_during_intervention(slo_guard=_guard(lambda q: [0.1] if q == "q_p99" else [1.0]))
        assert a.decision != SafetyDecision.SAFE_ABORT

    def test_kill_switch_file_is_checked_on_every_poll(self, tmp_path):
        f = tmp_path / "KILL"
        sc = self._sc(kill_switch_file=str(f))
        g = _guard(lambda q: [0.1] if q == "q_p99" else [1.0])
        assert sc.assess_during_intervention(slo_guard=g).decision != SafetyDecision.SAFE_ABORT
        f.write_text("stop")
        a = sc.assess_during_intervention(slo_guard=g)
        assert a.decision == SafetyDecision.SAFE_ABORT and a.hard_stop_reason == HardStopReason.KILL_SWITCH
        f.unlink()
        assert sc.assess_during_intervention(slo_guard=g).decision != SafetyDecision.SAFE_ABORT

    def test_kill_switch_file_blocks_pre_intervention(self, tmp_path):
        from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost
        f = tmp_path / "KILL"
        f.write_text("x")
        sc = self._sc(kill_switch_file=str(f))
        cand = InterventionCandidate("s", "latency", "LATENCY", 1.0, 0.0)
        cost = InterventionCost(cand, 0.01, 0.001, 10, 0.1, 1, 1, 1, 0.1, 0.5, True, "AUTONOMOUS")
        a = sc.assess_pre_intervention(cand, cost, "rift-eval-x", 0.0)
        assert a.hard_stop_reason == HardStopReason.KILL_SWITCH

    def test_trip_kill_switch_latches_and_writes_file(self, tmp_path):
        f = tmp_path / "KILL"
        sc = self._sc(kill_switch_file=str(f))
        sc.trip_kill_switch("rollback failed")
        assert sc.kill_switch_active and f.exists() and "rollback failed" in f.read_text()
        f.unlink()
        assert sc.kill_switch_active                                  # in-memory latch remains


# ----------------------------------------------------------------------------
# 1g measurement verdict
# ----------------------------------------------------------------------------

def _verdict(added, ctl_delta=0.0, req=100.0):
    return evaluate_added_delay(req, [1.0] * 5, [1.0 + added] * 5, [1.0] * 5, [1.0 + ctl_delta] * 5)


@pytest.mark.parametrize("added, ok", [(100, True), (81, True), (119, True), (79, False), (121, False),
                                       (0, False), (250, False)])
def test_tolerance_plus_minus_20_percent(added, ok):
    assert _verdict(added).passed is ok


@pytest.mark.parametrize("ctl, ok", [(0.0, True), (4.9, True), (-4.9, True), (5.1, False), (-6.0, False), (80, False)])
def test_control_delta_threshold(ctl, ok):
    v = _verdict(100, ctl)
    assert v.passed is ok and (ok or any("control" in r for r in v.reasons))


def test_custom_threshold_and_tolerance_are_honoured():
    v = evaluate_added_delay(100, [1], [91], [1], [3], tolerance=0.05, control_max_delta_ms=1.0)
    assert not v.passed and len(v.reasons) == 2


def test_measurement_requires_samples_and_positive_request():
    with pytest.raises(MeasurementError):
        evaluate_added_delay(100, [], [1], [1], [1])
    with pytest.raises(MeasurementError):
        evaluate_added_delay(0, [1], [1], [1], [1])


def test_ping_parser():
    out = "64 bytes from 10.0.0.2: icmp_seq=1 ttl=64 time=0.123 ms\n64 bytes: icmp_seq=2 time=101 ms\n"
    assert parse_ping_rtts_ms(out) == [0.123, 101.0]


# ----------------------------------------------------------------------------
# tc_plan helpers
# ----------------------------------------------------------------------------

RIFT_ROOT_FLAT = {"kind": "prio", "handle": "1:", "root": True, "bands": 3, "priomap": [2] * 16}
RIFT_ROOT_NESTED = {"kind": "prio", "handle": "1:", "root": True, "options": {"bands": 3, "priomap": [2] * 16}}


@pytest.mark.parametrize("entry", [RIFT_ROOT_FLAT, RIFT_ROOT_NESTED])
def test_is_rift_root_accepts_flat_and_nested_option_shapes_and_matches_watchdog(entry):
    assert tc_plan.is_rift_root(entry) is True
    assert ttl_watchdog._is_rift_root(entry) is True


@pytest.mark.parametrize("entry", [
    {"kind": "prio", "handle": "1:", "root": True, "options": {"bands": 3, "priomap": [0] * 16}},
    {"kind": "prio", "handle": "2:", "root": True, "options": {"bands": 3, "priomap": [2] * 16}},
    {"kind": "prio", "handle": "1:", "root": True, "options": {"bands": 4, "priomap": [2] * 16}},
    {"kind": "htb", "handle": "1:", "root": True, "options": {"bands": 3, "priomap": [2] * 16}},
    {"kind": "prio", "handle": "1:", "options": {"bands": 3, "priomap": [2] * 16}},      # not root
    {"kind": "noqueue", "handle": "0:", "root": True, "options": {}},
])
def test_non_rift_roots_rejected_consistently(entry):
    assert tc_plan.is_rift_root(entry) is False
    assert ttl_watchdog._is_rift_root(entry) is False


def test_preflight_accepts_only_default_root():
    ok = tc_plan.make_state([{"kind": "noqueue", "handle": "0:", "root": True, "options": {}}], [])
    assert tc_plan.preflight_problem(ok) is None
    mq = tc_plan.make_state([{"kind": "mq", "handle": "0:", "root": True},
                             {"kind": "fq_codel", "handle": "0:", "parent": ":1"}], [])
    assert tc_plan.preflight_problem(mq) is None
    for q in ({"kind": "htb", "handle": "1:", "root": True}, {"kind": "noqueue", "handle": "1:", "root": True},
              {"kind": "netem", "handle": "0:", "root": True}):
        assert tc_plan.preflight_problem(tc_plan.make_state([q], [])), q
    assert tc_plan.preflight_problem(tc_plan.make_state([], []))           # no root at all
    assert tc_plan.preflight_problem(tc_plan.make_state(list(ok.qdisc), [{"kind": "u32"}]))


def test_transcript_runner_records_every_call():
    t = TranscriptRunner(lambda argv, to: CommandResult(3, "o", "e"))
    t(["tc", "x"], 1.0)
    assert t.entries[0]["argv"] == ["tc", "x"] and t.entries[0]["returncode"] == 3
