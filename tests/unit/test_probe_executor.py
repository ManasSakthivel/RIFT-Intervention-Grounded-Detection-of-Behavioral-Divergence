"""ProbeExecutor — the single mandatory probe path (macOS-runnable; fake kernel).

Covers authorization gating, destination rejection, SLO-guarded observation,
kill switch, budget, rollback-in-finally, signals/context manager.
"""
from __future__ import annotations

import os
import signal

import pytest

from src.rift.intervention.backends.dry_run import DryRunBackend
from src.rift.intervention.budget import BudgetLedger, ProbeBudget
from src.rift.intervention.destination import StaticMapResolver
from src.rift.intervention.errors import RollbackFailedError
from src.rift.intervention.network_intervention import NetworkInterventionStatus as NS_
from src.rift.intervention.probe_executor import ProbeExecutor, ProbeRequest, ProbeStatus as P
from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost
from src.rift.safety.safety import HardStopReason, SafetyController
from src.rift.safety.slo_guard import SLISpec, SLOGuard
from tests.support.builders import (
    CONTROL_IP, NS, SRC_IP, SUBNET, TARGET_IP, WatchdogFactory, new_backend, new_kernel,
)
from tests.support.tokens import make_record, token_for


def _cand(service="svc-a", typ="LATENCY"):
    return InterventionCandidate(service, "latency", typ, 100.0, 0.0)


def _cost(br=0.01, sla=0.001, dur=30.0, svc="svc-a"):
    return InterventionCost(_cand(svc), br, sla, dur, 0.1, 1.0, 0.5, 1.0, 0.1, 0.5, True, "AUTONOMOUS")


def _req(**kw):
    base = dict(
        incident_id="inc-1", candidate=_cand(), cost=_cost(), namespace=NS, source_service="svc-src",
        destination_service="svc-a", control_service="svc-ctl", observation_s=4.0, poll_interval_s=1.0,
    )
    base.update(kw)
    return ProbeRequest(**base)


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, d):
        self.t += d


class Env:
    """A live-backend ProbeExecutor over the fake kernel."""

    def __init__(self, tmp_path, slo_fetch=None, budget=None, resolver=None, safety_kw=None,
                 supervisor=None, install_signals=False, backend_kw=None, kernel_kw=None):
        self.kernel = new_kernel(**(kernel_kw or {}))
        self.before = self.kernel.state()
        self.wd = WatchdogFactory()
        self.kill_file = str(tmp_path / "KILL")
        self.safety = SafetyController(
            approved_namespaces=[NS], approved_targets={"svc-a"}, kill_switch_file=self.kill_file,
            **(safety_kw or {}),
        )
        self.slo_calls = 0
        self.fetch = slo_fetch or self._healthy
        self.guard = SLOGuard([SLISpec("p99", "q_p99", 1.0)], self._counting_fetch)
        self.clock = Clock()
        self.backend = new_backend(self.kernel, self.wd, **(backend_kw or {}))
        self.resolver = resolver or StaticMapResolver(
            {"svc-a": TARGET_IP, "svc-ctl": CONTROL_IP, "svc-self": SRC_IP, "svc-any": "0.0.0.0",
             "svc-out": "10.9.9.9", "svc-lo": "127.0.0.1", "svc-v6": "fd00::2", "svc-empty": ""})
        self.ex = ProbeExecutor(
            self.backend, self.safety, self.resolver, [SUBNET], budget or ProbeBudget(5, 1000.0),
            slo_guard=self.guard, supervisor_approval=supervisor, clock=self.clock.now,
            sleep=self.clock.sleep, install_signal_handlers=install_signals,
        )

    def _healthy(self, q, n):
        return [0.1]

    def _counting_fetch(self, q):
        self.slo_calls += 1
        return self.fetch(q, self.slo_calls)

    def mutations(self):
        return self.kernel.tc_mutation_labels()


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def _collect(services, window_s):
    return {s: [1, 2, 3] for s in services}


# ----------------------------------------------------------------------------
# happy path and ordering
# ----------------------------------------------------------------------------

def test_happy_path_applies_verifies_observes_rolls_back(env):
    out = env.ex.run(_req(), _collect)
    assert out.status == P.COMPLETED, out.reason
    assert out.rollback_verified is True and out.verification_measured is True
    assert out.usable_for_attribution and out.observations
    assert env.kernel.state() == env.before                        # snapshot restored
    assert env.mutations()[:3] == ["add:root_prio", "add:netem", "add:u32_filter"]
    assert env.mutations()[3:] == ["del:u32_filter", "del:netem", "del:root_prio"]
    assert out.network_record.status == NS_.ROLLED_BACK
    assert env.wd.created[0].disarmed
    assert out.budget_used["probes"] == 1
    # observation polled the SLO guard at the configured interval, starting before the wait
    assert [t["t_elapsed_s"] for t in out.slo_trace if "t_elapsed_s" in t] == [0.0, 1.0, 2.0, 3.0, 4.0]
    assert out.slo_trace[-1]["phase"] == "post_rollback"


def test_executor_passes_a_token_that_backend_consumes(env):
    seen = []
    orig = env.backend.apply

    def spy(record, token=None):
        seen.append(token)
        return orig(record, token)
    env.backend.apply = spy
    out = env.ex.run(_req(), _collect)
    assert out.status == P.COMPLETED
    assert len(seen) == 1 and seen[0] is not None
    assert seen[0].record_id == out.network_record.record_id and seen[0].namespace == NS
    assert seen[0].max_lifetime_s == pytest.approx(4.0 + 60.0)


def test_destination_comes_from_resolver_not_constants(env):
    env.ex.run(_req(destination_service="svc-a"), _collect)
    adds = [e["argv"] for e in env.kernel.log if e["label"] == "add:u32_filter"]
    assert f"{TARGET_IP}/32" in adds[0]


# ----------------------------------------------------------------------------
# 2 authorization gate (SafetyController.assess_pre_intervention)
# ----------------------------------------------------------------------------

class TestAuthorizationGate:
    def test_default_thresholds_deny_high_blast_radius_before_any_command(self, env):
        out = env.ex.run(_req(cost=_cost(br=0.5)), _collect)
        assert out.status == P.DENIED and "blast_radius" in out.reason
        assert env.kernel.log == []                                # kernel never touched

    def test_unapproved_namespace_is_hard_stop(self, tmp_path):
        e = Env(tmp_path, backend_kw={"namespace_label": "rift-eval-not-approved"})
        out = e.ex.run(_req(namespace="rift-eval-not-approved"), _collect)
        assert out.status == P.DENIED and out.assessment.hard_stop_reason == HardStopReason.PRODUCTION_NAMESPACE
        assert e.kernel.log == []

    @pytest.mark.parametrize("ns", ["default", "host", "", "prod"])
    def test_non_eval_namespaces_denied(self, tmp_path, ns):
        e = Env(tmp_path, backend_kw={"namespace_label": ns or None})
        out = e.ex.run(_req(namespace=ns), _collect)
        assert out.status in (P.DENIED, P.INVALID_REQUEST)
        assert e.kernel.log == []

    def test_unauthorized_target_denied(self, env):
        out = env.ex.run(_req(candidate=_cand("svc-zzz"), cost=_cost(svc="svc-zzz")), _collect)
        assert out.status == P.DENIED
        assert out.assessment.hard_stop_reason == HardStopReason.UNAUTHORIZED_TARGET
        assert env.kernel.log == []

    def test_namespace_mismatch_with_backend_rejected(self, env):
        out = env.ex.run(_req(namespace="rift-eval-other"), _collect)
        assert out.status == P.INVALID_REQUEST and env.kernel.log == []

    def test_only_latency_executable(self, env):
        out = env.ex.run(_req(candidate=_cand(typ="PACKET_LOSS")), _collect)
        assert out.status == P.INVALID_REQUEST and env.kernel.log == []

    def test_supervised_requires_supervisor_approval(self, tmp_path):
        kw = dict(safety_kw={"autonomous_br_threshold": 0.0001})
        req = _req(cost=_cost(br=0.02, sla=0.004))
        denied = Env(tmp_path, **kw).ex.run(req, _collect)
        assert denied.status == P.DENIED and "supervisor" in denied.reason
        refusing = Env(tmp_path, supervisor=lambda r, a: False, **kw).ex.run(req, _collect)
        assert refusing.status == P.DENIED
        approving = Env(tmp_path, supervisor=lambda r, a: True, **kw).ex.run(req, _collect)
        assert approving.status == P.COMPLETED

    def test_pre_existing_kill_switch_file_prevents_apply(self, env):
        open(env.kill_file, "w").write("stop")
        out = env.ex.run(_req(), _collect)
        assert out.status == P.DENIED and env.kernel.log == []

    def test_live_backend_without_slo_guard_is_refused_at_construction(self, tmp_path):
        e = Env(tmp_path)
        with pytest.raises(ValueError, match="SLO guard"):
            ProbeExecutor(e.backend, e.safety, e.resolver, [SUBNET], ProbeBudget(1, 10), slo_guard=None)

    def test_executor_is_wired_so_failed_rollback_trips_the_safety_kill_switch(self, env):
        env.backend.on_rollback_failed("x")
        assert env.safety.kill_switch_active


# ----------------------------------------------------------------------------
# 1b destination resolution through the executor
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("svc", ["svc-empty", "svc-any", "svc-lo", "svc-self", "svc-v6", "svc-out", "svc-unknown"])
def test_executor_rejects_bad_destinations_without_touching_kernel(env, svc):
    out = env.ex.run(_req(destination_service=svc, source_addresses=[SRC_IP]), _collect)
    assert out.status == P.REJECTED_DESTINATION
    assert env.kernel.log == []


def test_executor_rejects_bad_control(env):
    out = env.ex.run(_req(control_service="svc-any"), _collect)
    assert out.status == P.REJECTED_DESTINATION and env.kernel.log == []
    out = env.ex.run(_req(control_service="svc-a"), _collect)           # control == destination
    assert out.status == P.REJECTED_DESTINATION


# ----------------------------------------------------------------------------
# 3 SLO guard, kill switch
# ----------------------------------------------------------------------------

def test_slo_breach_aborts_rolls_back_and_records_trace(tmp_path):
    e = Env(tmp_path, slo_fetch=lambda q, n: [0.1] if n < 3 else [2.5])
    out = e.ex.run(_req(observation_s=10.0), _collect)
    assert out.status == P.ABORTED_SLO and "SLO_BREACH" in out.reason
    assert e.kernel.state() == e.before and out.rollback_verified is True
    assert out.network_record.status == NS_.ROLLED_BACK
    polls = [t for t in out.slo_trace if "t_elapsed_s" in t]
    assert [t["decision"] for t in polls][-1] == "SAFE_ABORT" and polls[-1]["hard_stop"] == "SLO_BREACH"
    assert len(polls) == 3                                             # stopped at the first breach
    assert out.observations == {} and not out.usable_for_attribution


def test_slo_unreadable_aborts_fail_closed(tmp_path):
    def broken(q, n):
        raise OSError("prometheus down")
    e = Env(tmp_path, slo_fetch=broken)
    out = e.ex.run(_req(), _collect)
    assert out.status == P.ABORTED_SLO and "SLO_UNAVAILABLE" in out.reason
    assert e.kernel.state() == e.before


def test_kill_switch_file_created_mid_observation_aborts_and_rolls_back(tmp_path):
    kill = str(tmp_path / "KILL")

    def fetch(q, n):
        if n == 3:
            open(kill, "w").write("operator stop")
        return [0.1]
    e = Env(tmp_path, slo_fetch=fetch)
    out = e.ex.run(_req(observation_s=10.0), _collect)
    assert out.status == P.ABORTED_KILL_SWITCH
    assert e.kernel.state() == e.before and out.rollback_verified is True


def test_in_memory_kill_switch_aborts_next_poll(tmp_path):
    def fetch(q, n):
        if n == 2:
            e.safety.trip_kill_switch("test")
        return [0.1]
    e = Env(tmp_path, slo_fetch=fetch)
    out = e.ex.run(_req(observation_s=10.0), _collect)
    assert out.status == P.ABORTED_KILL_SWITCH and e.kernel.state() == e.before


def test_poll_interval_is_configurable(tmp_path):
    e = Env(tmp_path)
    out = e.ex.run(_req(observation_s=6.0, poll_interval_s=2.0), _collect)
    assert [t["t_elapsed_s"] for t in out.slo_trace if "t_elapsed_s" in t] == [0.0, 2.0, 4.0, 6.0]


# ----------------------------------------------------------------------------
# apply / verify failures, rollback failure
# ----------------------------------------------------------------------------

def test_apply_failure_midway_is_undone_and_reported(env):
    env.kernel.fail_on("add:u32_filter", stderr="RTNETLINK answers: injected")
    out = env.ex.run(_req(), _collect)
    assert out.status == P.APPLY_FAILED and "injected" in out.reason
    assert env.kernel.state() == env.before and out.rollback_verified is True
    assert not out.usable_for_attribution and out.observations == {}


def test_verification_failure_aborts_and_rolls_back(env):
    env.kernel.fail_on("add:u32_filter", noop=True)                # rule has no effect
    out = env.ex.run(_req(), _collect)
    assert out.status == P.VERIFY_FAILED
    assert env.kernel.state() == env.before and out.rollback_verified is True
    assert out.observations == {}


def test_rollback_failure_raises_trips_kill_switch_and_blocks_next_probe(env):
    env.kernel.fail_on("del:root_prio", persist=True)
    with pytest.raises(RollbackFailedError) as ei:
        env.ex.run(_req(), _collect)
    out = ei.value.outcome
    assert out.status == P.ROLLBACK_FAILED and out.rollback_verified is False
    assert out.network_record.status == NS_.ROLLBACK_FAILED
    assert env.safety.kill_switch_active and os.path.exists(env.kill_file)
    assert not out.usable_for_attribution
    env.kernel.log.clear()
    nxt = env.ex.run(_req(incident_id="inc-2"), _collect)
    assert nxt.status in (P.DENIED, P.ABORTED_KILL_SWITCH) and env.kernel.log == []


def test_collect_fn_exception_leads_to_observation_failed_and_rollback(env):
    def boom(services, window_s):
        raise RuntimeError("prometheus down")
    out = env.ex.run(_req(), boom)
    assert out.status == P.OBSERVATION_FAILED
    assert env.kernel.state() == env.before and not out.usable_for_attribution


def test_keyboard_interrupt_in_collect_still_rolls_back_then_propagates(env):
    def interrupted(services, window_s):
        raise KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        env.ex.run(_req(), interrupted)
    assert env.kernel.state() == env.before
    assert env.ex.last_outcome.rollback_verified is True


def test_unexpected_exception_during_verify_still_rolls_back(env):
    def bad_verify(record):
        raise RuntimeError("verify exploded")
    env.backend.verify = bad_verify
    out = env.ex.run(_req(), _collect)
    assert out.status == P.ERROR and "verify exploded" in out.reason
    assert env.kernel.state() == env.before and out.rollback_verified is True


# ----------------------------------------------------------------------------
# signals and context manager
# ----------------------------------------------------------------------------

def test_sigterm_during_observation_rolls_back_before_signal_is_redelivered(tmp_path):
    got = []

    def fetch(q, n):
        if n == 2:
            os.kill(os.getpid(), signal.SIGTERM)
        return [0.1]
    e = Env(tmp_path, slo_fetch=fetch, install_signals=True)

    def recorder(signum, frame):
        got.append((signum, e.kernel.state() == e.before))
    prev = signal.signal(signal.SIGTERM, recorder)
    try:
        out = e.ex.run(_req(observation_s=10.0), _collect)
    finally:
        signal.signal(signal.SIGTERM, prev)
    assert out.status == P.INTERRUPTED and out.rollback_verified is True
    assert e.kernel.state() == e.before
    assert got == [(signal.SIGTERM, True)]          # re-delivered only after rollback completed


def test_signal_handlers_are_restored_after_run(tmp_path):
    e = Env(tmp_path, install_signals=True)
    h_int, h_term = signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)
    e.ex.run(_req(), _collect)
    assert signal.getsignal(signal.SIGINT) is h_int and signal.getsignal(signal.SIGTERM) is h_term


def test_context_manager_rolls_back_registered_active_records(env):
    rec = make_record()
    env.backend.apply(rec, token_for(rec, NS))
    assert env.kernel.state() != env.before
    with env.ex as ex:
        ex._active[rec.record_id] = rec
    assert env.kernel.state() == env.before and rec.status == NS_.ROLLED_BACK


def test_context_manager_rolls_back_on_exception_and_does_not_swallow_it(env):
    rec = make_record()
    env.backend.apply(rec, token_for(rec, NS))
    with pytest.raises(ZeroDivisionError):
        with env.ex as ex:
            ex._active[rec.record_id] = rec
            1 / 0
    assert env.kernel.state() == env.before


def test_context_manager_rollback_failure_trips_kill_switch_and_raises(env):
    rec = make_record()
    env.backend.apply(rec, token_for(rec, NS))
    env.kernel.fail_on("del:root_prio", persist=True)
    with pytest.raises(RollbackFailedError):
        with env.ex as ex:
            ex._active[rec.record_id] = rec
    assert env.safety.kill_switch_active


# ----------------------------------------------------------------------------
# 5 budget enforced by the executor
# ----------------------------------------------------------------------------

class TestExecutorBudget:
    def test_probe_count_budget(self, tmp_path):
        e = Env(tmp_path, budget=ProbeBudget(2, 1000.0))
        assert e.ex.run(_req(), _collect).status == P.COMPLETED
        assert e.ex.run(_req(), _collect).status == P.COMPLETED
        n = len(e.kernel.log)
        out = e.ex.run(_req(), _collect)
        assert out.status == P.BUDGET_EXHAUSTED and len(e.kernel.log) == n

    def test_cumulative_duration_budget(self, tmp_path):
        e = Env(tmp_path, budget=ProbeBudget(10, 10.0))
        assert e.ex.run(_req(observation_s=4.0), _collect).status == P.COMPLETED     # ~4s used
        assert e.ex.run(_req(observation_s=4.0), _collect).status == P.COMPLETED     # ~8s used
        n = len(e.kernel.log)
        out = e.ex.run(_req(observation_s=4.0), _collect)
        assert out.status == P.BUDGET_EXHAUSTED and len(e.kernel.log) == n

    def test_budget_is_per_incident(self, tmp_path):
        e = Env(tmp_path, budget=ProbeBudget(1, 1000.0))
        assert e.ex.run(_req(incident_id="a"), _collect).status == P.COMPLETED
        assert e.ex.run(_req(incident_id="b"), _collect).status == P.COMPLETED
        assert e.ex.run(_req(incident_id="a"), _collect).status == P.BUDGET_EXHAUSTED

    def test_failed_and_aborted_probes_consume_budget(self, tmp_path):
        e = Env(tmp_path, budget=ProbeBudget(1, 1000.0))
        e.kernel.fail_on("add:netem")
        assert e.ex.run(_req(), _collect).status == P.APPLY_FAILED
        assert e.ex.run(_req(), _collect).status == P.BUDGET_EXHAUSTED

    def test_denied_probe_does_not_consume_budget(self, tmp_path):
        e = Env(tmp_path, budget=ProbeBudget(1, 1000.0))
        assert e.ex.run(_req(cost=_cost(br=0.9)), _collect).status == P.DENIED
        assert e.ex.run(_req(), _collect).status == P.COMPLETED

    def test_budget_cannot_be_bypassed_by_new_request_objects_or_callers(self, tmp_path):
        e = Env(tmp_path, budget=ProbeBudget(1, 1000.0))
        e.ex.run(_req(), _collect)
        for _ in range(3):
            assert e.ex.run(_req(), _collect).status == P.BUDGET_EXHAUSTED

    def test_persistent_ledger_shared_across_executors(self, tmp_path):
        led = str(tmp_path / "ledger.json")
        e1 = Env(tmp_path, budget=BudgetLedger(ProbeBudget(1, 1000.0), led))
        assert e1.ex.run(_req(), _collect).status == P.COMPLETED
        e2 = Env(tmp_path, budget=BudgetLedger(ProbeBudget(1, 1000.0), led))
        assert e2.ex.run(_req(), _collect).status == P.BUDGET_EXHAUSTED

    def test_safety_t_budget_also_enforced_with_cumulative_duration(self, tmp_path):
        e = Env(tmp_path, safety_kw={"t_budget": 40.0}, budget=ProbeBudget(10, 1000.0))
        assert e.ex.run(_req(cost=_cost(dur=30.0)), _collect).status == P.COMPLETED
        out = e.ex.run(_req(cost=_cost(dur=37.0)), _collect)       # ~4 s used + 37 s planned > 40 s
        assert out.status == P.DENIED and out.assessment.hard_stop_reason == HardStopReason.BUDGET_EXCEEDED


# ----------------------------------------------------------------------------
# dry-run executor
# ----------------------------------------------------------------------------

def test_dry_run_executor_is_labelled_not_measured_and_needs_token_internally(tmp_path):
    safety = SafetyController(approved_namespaces=[NS], approved_targets={"svc-a"})
    ex = ProbeExecutor.dry_run(
        safety, StaticMapResolver({"svc-a": TARGET_IP, "svc-ctl": CONTROL_IP}), [SUBNET],
        ProbeBudget(3, 100.0), namespace_label=NS,
    )
    out = ex.run(_req(), _collect)
    assert out.status == P.COMPLETED and out.dry_run is True
    assert out.verification_measured is False                      # nothing was measured
    assert isinstance(ex.backend, DryRunBackend) and not ex.is_live
    assert any("[DRY_RUN APPLY]" in l for l in ex.backend.get_log())
    # still goes through authorization: unapproved target is denied in dry-run too
    out2 = ex.run(_req(candidate=_cand("svc-x"), cost=_cost(svc="svc-x")), _collect)
    assert out2.status == P.DENIED


def test_dry_run_executor_still_enforces_destination_policy():
    safety = SafetyController(approved_namespaces=[NS], approved_targets={"svc-a"})
    ex = ProbeExecutor.dry_run(
        safety, StaticMapResolver({"svc-a": "0.0.0.0", "svc-ctl": CONTROL_IP}), [SUBNET],
        ProbeBudget(3, 100.0), namespace_label=NS,
    )
    assert ex.run(_req(), _collect).status == P.REJECTED_DESTINATION
