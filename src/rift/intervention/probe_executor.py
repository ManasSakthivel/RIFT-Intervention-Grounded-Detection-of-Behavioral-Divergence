"""ProbeExecutor — the ONLY code path that may apply a network probe.

Mandatory sequence for every probe (``ProbeExecutor.run``)::

    resolve + validate destination/control  (DestinationPolicy; no hard-coded IPs)
    InterventionLifecycle.prepare/authorize  -> SafetyController.assess_pre_intervention
    deny if any soft safety check failed; SUPERVISED needs a supervisor callable
    budget.reserve (hard per-incident probe-count + cumulative-duration budget)
    mint_token  (only call site in src/; AST-enforced)  ->  backend.apply(record, token)
    backend.verify  (live: measured target-vs-control delay; failure => abort)
    SLO-guarded observation: every poll_interval_s
        SafetyController.assess_during_intervention(slo_guard=...)  (kill-switch file,
        Prometheus SLIs) -> SAFE_ABORT on breach / unreadable SLI / kill switch
    finally: backend.rollback (verified state == snapshot), assess_post_rollback,
             budget.commit(actual elapsed)

Interruption: SIGINT/SIGTERM handlers (main thread only) merely set a flag; the
observation loop sees it, the ``finally`` block rolls back, the previous
handlers are restored and the signal is re-delivered.  ``KeyboardInterrupt`` or
any exception raised in the body also reaches the ``finally`` block.  The
executor is also a context manager: leaving the ``with`` block (for whatever
reason) rolls back any record still registered as active.

A rollback that cannot be verified trips the kill switch (via
``safety.trip_kill_switch``) and raises ``RollbackFailedError``; the probe's
outcome (status ROLLBACK_FAILED) is attached as ``exc.outcome``.

A process kill (SIGKILL) cannot run any handler; that case is covered by the
detached TTL watchdog armed by the live backend (ttl_watchdog.py).

This module does not run experiments and does not change any scientific method.
"""
from __future__ import annotations

import signal
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from src.rift.intervention.authorization import AuthorizationError, mint_token
from src.rift.intervention.backends.dry_run import DryRunBackend
from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend
from src.rift.intervention.budget import BudgetExhausted, BudgetLedger, ProbeBudget
from src.rift.intervention.destination import (
    DestinationError,
    DestinationPolicy,
    ServiceResolver,
    StaticMapResolver,
)
from src.rift.intervention.errors import RollbackFailedError
from src.rift.intervention.intervention_lifecycle import (
    InterventionLifecycle,
    InterventionLifecycleRecord,
)
from src.rift.intervention.network_intervention import (
    NetworkInterventionRecord,
    NetworkInterventionStatus,
)
from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost
from src.rift.safety.safety import (
    HardStopReason,
    SafetyAssessment,
    SafetyController,
    SafetyDecision,
)

SupervisorApproval = Callable[["ProbeRequest", SafetyAssessment], bool]
CollectFn = Callable[..., Dict[str, Any]]


class ProbeStatus(str, Enum):
    COMPLETED = "COMPLETED"
    INVALID_REQUEST = "INVALID_REQUEST"
    REJECTED_DESTINATION = "REJECTED_DESTINATION"
    DENIED = "DENIED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    APPLY_FAILED = "APPLY_FAILED"
    VERIFY_FAILED = "VERIFY_FAILED"
    ABORTED_SLO = "ABORTED_SLO"
    ABORTED_KILL_SWITCH = "ABORTED_KILL_SWITCH"
    ABORTED_SAFETY = "ABORTED_SAFETY"
    OBSERVATION_FAILED = "OBSERVATION_FAILED"
    INTERRUPTED = "INTERRUPTED"
    ROLLBACK_FAILED = "ROLLBACK_FAILED"
    ERROR = "ERROR"


@dataclass
class ProbeRequest:
    incident_id: str
    candidate: InterventionCandidate
    cost: InterventionCost
    namespace: str                      # must match rift-eval-* and be approved by SafetyController
    source_service: str                 # vantage point whose netns carries the rule
    destination_service: str            # resolved to the target IP by the ServiceResolver
    control_service: str                # resolved to the control IP (must NOT be delayed)
    interface: str = "eth0"
    observation_s: float = 60.0
    poll_interval_s: float = 5.0
    observe_services: Sequence[str] = ()
    lifetime_grace_s: float = 60.0      # extra rule lifetime for verify + rollback (token/watchdog TTL)
    source_addresses: Sequence[str] = ()  # optional extra own-address list for destination validation


@dataclass
class ProbeOutcome:
    request: ProbeRequest
    status: ProbeStatus
    reason: str = ""
    dry_run: bool = True
    lifecycle: Optional[InterventionLifecycleRecord] = None
    network_record: Optional[NetworkInterventionRecord] = None
    destination_ip: Optional[str] = None
    control_ip: Optional[str] = None
    assessment: Optional[SafetyAssessment] = None
    verification_measured: bool = False
    rollback_verified: Optional[bool] = None
    observations: Dict[str, Any] = field(default_factory=dict)
    observation_error: str = ""
    slo_trace: List[Dict[str, Any]] = field(default_factory=list)
    elapsed_s: float = 0.0
    t_applied: Optional[float] = None
    budget_used: Dict[str, float] = field(default_factory=dict)

    @property
    def usable_for_attribution(self) -> bool:
        """Only a COMPLETED probe whose rollback was verified may feed CID."""
        return (
            self.status == ProbeStatus.COMPLETED
            and self.rollback_verified is True
            and bool(self.observations)
        )

    def summary(self) -> Dict[str, Any]:
        nr = self.network_record
        return {
            "incident_id": self.request.incident_id,
            "candidate_service": self.request.candidate.service_id,
            "status": self.status.value,
            "reason": self.reason,
            "dry_run": self.dry_run,
            "destination_ip": self.destination_ip,
            "control_ip": self.control_ip,
            "verification_measured": self.verification_measured,
            "rollback_verified": self.rollback_verified,
            "usable_for_attribution": self.usable_for_attribution,
            "elapsed_s": self.elapsed_s,
            "network_status": nr.status.value if nr else None,
            "record_id": nr.record_id if nr else None,
        }


class ProbeExecutor:
    """Single mandatory execution path for probes. See module docstring."""

    def __init__(
        self,
        backend: Any,
        safety: SafetyController,
        resolver: ServiceResolver,
        allowed_subnets: Sequence[str],
        budget: Union[ProbeBudget, BudgetLedger],
        slo_guard: Any = None,
        supervisor_approval: Optional[SupervisorApproval] = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        install_signal_handlers: bool = True,
        wait_in_dry_run: bool = False,
    ):
        self.backend = backend
        self.safety = safety
        self.resolver = resolver
        self.policy = DestinationPolicy(allowed_subnets)
        self.ledger = budget if isinstance(budget, BudgetLedger) else BudgetLedger(budget)
        self.slo_guard = slo_guard
        self.supervisor_approval = supervisor_approval
        self._clock = clock
        self._sleep = sleep
        self._install_signals = install_signal_handlers
        self._wait_in_dry_run = wait_in_dry_run
        self._active: Dict[str, NetworkInterventionRecord] = {}
        self._interrupt_signal: Optional[int] = None
        self.outcomes: List[ProbeOutcome] = []
        self.last_outcome: Optional[ProbeOutcome] = None

        self.is_live = bool(getattr(backend, "is_live", False))
        if self.is_live and slo_guard is None:
            raise ValueError(
                "a live backend requires an SLO guard (fail closed); "
                "pass slo_guard=SLOGuard(...)"
            )
        # A rollback that cannot be verified must trip the shared kill switch.
        if hasattr(backend, "on_rollback_failed"):
            backend.on_rollback_failed = lambda reason: self.safety.trip_kill_switch(
                f"rollback failed: {reason}"
            )

    # ------------------------------------------------------------------
    # factories (the only places a backend is constructed outside tests)
    # ------------------------------------------------------------------

    @classmethod
    def dry_run(
        cls,
        safety: SafetyController,
        resolver: StaticMapResolver,
        allowed_subnets: Sequence[str],
        budget: Union[ProbeBudget, BudgetLedger],
        namespace_label: str,
        supervisor_approval: Optional[SupervisorApproval] = None,
        **kw: Any,
    ) -> "ProbeExecutor":
        """Executor over the simulated DryRunBackend (executes nothing)."""
        return cls(
            DryRunBackend(namespace_label=namespace_label), safety, resolver,
            allowed_subnets, budget, supervisor_approval=supervisor_approval, **kw,
        )

    @classmethod
    def live_linux(
        cls,
        safety: SafetyController,
        resolver: ServiceResolver,
        allowed_subnets: Sequence[str],
        budget: Union[ProbeBudget, BudgetLedger],
        slo_guard: Any,
        namespace_label: str,
        container_pid: Optional[int] = None,
        netns_path: Optional[str] = None,
        sandbox_namespace: Optional[str] = None,
        runner: Any = None,
        supervisor_approval: Optional[SupervisorApproval] = None,
        backend_kwargs: Optional[Dict[str, Any]] = None,
        **kw: Any,
    ) -> "ProbeExecutor":
        """Executor over LinuxTcNetemBackend in an explicit, named network namespace."""
        backend = LinuxTcNetemBackend(
            sandbox_namespace=sandbox_namespace, container_pid=container_pid,
            netns_path=netns_path, namespace_label=namespace_label, runner=runner,
            allowed_subnets=allowed_subnets, **(backend_kwargs or {}),
        )
        return cls(
            backend, safety, resolver, allowed_subnets, budget, slo_guard=slo_guard,
            supervisor_approval=supervisor_approval, **kw,
        )

    # ------------------------------------------------------------------
    # context manager: emergency rollback of anything still registered
    # ------------------------------------------------------------------

    def __enter__(self) -> "ProbeExecutor":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.emergency_rollback()
        return False

    def emergency_rollback(self) -> None:
        """Roll back every record still registered as active; raise if any fails."""
        first: Optional[BaseException] = None
        for rid, rec in list(self._active.items()):
            try:
                self.backend.rollback(rec)
                if rec.rollback_verified is not False:
                    self._active.pop(rid, None)
            except BaseException as exc:  # noqa: BLE001
                self.safety.trip_kill_switch(f"emergency rollback failed: {exc}")
                first = first or exc
        if first is not None:
            raise first

    # ------------------------------------------------------------------
    # signals
    # ------------------------------------------------------------------

    class _SignalScope:
        def __init__(self, ex: "ProbeExecutor"):
            self.ex = ex
            self.prev: Dict[int, Any] = {}

        def __enter__(self):
            self.ex._interrupt_signal = None
            if (
                self.ex._install_signals
                and threading.current_thread() is threading.main_thread()
            ):
                for sig in (signal.SIGINT, signal.SIGTERM):
                    self.prev[sig] = signal.signal(sig, self._handler)
            return self

        def _handler(self, signum, frame):  # noqa: ARG002
            self.ex._interrupt_signal = signum

        def __exit__(self, exc_type, exc, tb):
            for sig, h in self.prev.items():
                signal.signal(sig, h)
            pending = self.ex._interrupt_signal
            self.ex._interrupt_signal = None
            if pending is not None and exc_type is None and self.prev:
                # re-deliver to the previous handler now that rollback is done
                signal.raise_signal(pending)
            return False

    # ------------------------------------------------------------------
    # main entry
    # ------------------------------------------------------------------

    def run(self, request: ProbeRequest, collect_fn: Optional[CollectFn] = None) -> ProbeOutcome:
        outcome = ProbeOutcome(request=request, status=ProbeStatus.ERROR, dry_run=not self.is_live)
        self.outcomes.append(outcome)
        self.last_outcome = outcome
        state = _RunState()
        t_start = self._clock()
        with self._SignalScope(self):
            try:
                self._body(request, outcome, state, collect_fn)
            except Exception as exc:  # noqa: BLE001 - fail closed, rollback below
                if outcome.status in (ProbeStatus.ERROR, ProbeStatus.COMPLETED):
                    outcome.status = ProbeStatus.ERROR
                outcome.reason = f"{type(exc).__name__}: {exc}"
            finally:
                outcome.elapsed_s = self._clock() - t_start
                self._rollback_phase(outcome, state)
        return outcome

    # ------------------------------------------------------------------
    # body
    # ------------------------------------------------------------------

    def _fail(self, outcome: ProbeOutcome, status: ProbeStatus, reason: str) -> None:
        outcome.status = status
        outcome.reason = reason

    def _body(
        self,
        req: ProbeRequest,
        outcome: ProbeOutcome,
        state: "_RunState",
        collect_fn: Optional[CollectFn],
    ) -> None:
        # 0. request sanity
        if req.observation_s <= 0 or req.poll_interval_s <= 0:
            return self._fail(outcome, ProbeStatus.INVALID_REQUEST, "observation_s and poll_interval_s must be > 0")
        if req.candidate.intervention_type != "LATENCY":
            return self._fail(
                outcome, ProbeStatus.INVALID_REQUEST,
                f"intervention_type {req.candidate.intervention_type!r} is not executable (LATENCY only)",
            )
        label = getattr(self.backend, "namespace_label", None)
        if label and label != req.namespace:
            return self._fail(
                outcome, ProbeStatus.INVALID_REQUEST,
                f"request namespace {req.namespace!r} != backend namespace {label!r}",
            )

        # 1. destination + control resolution and validation
        try:
            dest = self.policy.validate(self.resolver.resolve(req.destination_service), req.source_addresses)
            ctrl = self.policy.validate(self.resolver.resolve(req.control_service), req.source_addresses)
            if dest == ctrl:
                raise DestinationError("control address equals destination address")
        except DestinationError as exc:
            return self._fail(outcome, ProbeStatus.REJECTED_DESTINATION, str(exc))
        outcome.destination_ip, outcome.control_ip = dest, ctrl

        # 2. prepare + authorize (SafetyController.assess_pre_intervention)
        used = self.ledger.used(req.incident_id)
        lc = InterventionLifecycle(
            req.candidate, req.cost, self.safety, req.namespace,
            cumulative_ed_s=used["duration_s"], dry_run=not self.is_live,
        )
        state.lifecycle = lc
        outcome.lifecycle = lc.record
        if not lc.prepare():
            return self._fail(outcome, ProbeStatus.DENIED, "prepare failed: " + lc.record.notes)
        authorized = lc.authorize(used["duration_s"])
        assessment = lc.assessment
        outcome.assessment = assessment
        if not authorized or assessment is None:
            return self._fail(outcome, ProbeStatus.DENIED, "safety denied: " + lc.record.notes)
        if assessment.checks_failed:
            lc.record.authorized = False
            return self._fail(
                outcome, ProbeStatus.DENIED,
                f"soft safety checks failed: {assessment.checks_failed}",
            )
        if assessment.decision == SafetyDecision.APPROVED_SUPERVISED:
            if self.supervisor_approval is None or not self.supervisor_approval(req, assessment):
                lc.record.authorized = False
                return self._fail(outcome, ProbeStatus.DENIED, "SUPERVISED probe without supervisor approval")

        # 3. budget (count + cumulative duration), independent of the caller
        try:
            self.ledger.reserve(req.incident_id, req.observation_s)
        except BudgetExhausted as exc:
            return self._fail(outcome, ProbeStatus.BUDGET_EXHAUSTED, str(exc))
        state.reserved = True

        # 4. apply with an authorization token (only mint_token call site)
        net = lc.begin_apply(
            source_service=req.source_service, destination_ip=dest,
            control_ip=ctrl, interface=req.interface,
        )
        outcome.network_record = net
        net.budget_id = req.incident_id
        net.ttl_s = req.observation_s + req.lifetime_grace_s
        try:
            token = mint_token(
                assessment, net, lc.record.lifecycle_id, req.namespace,
                max_lifetime_s=net.ttl_s,
                netns_id=self.backend.netns_identifier(), budget_id=net.budget_id,
            )
        except (AuthorizationError, RuntimeError) as exc:
            return self._fail(outcome, ProbeStatus.DENIED, str(exc))
        if self._interrupt_signal is not None:
            return self._fail(outcome, ProbeStatus.INTERRUPTED, "signal received before apply")
        self._active[net.record_id] = net
        state.net = net
        try:
            self.backend.apply(net, token)
        except AuthorizationError as exc:
            return self._fail(outcome, ProbeStatus.DENIED, f"backend rejected token: {exc}")
        except RollbackFailedError as exc:
            state.rollback_error = exc
            return self._fail(outcome, ProbeStatus.ROLLBACK_FAILED, str(exc))
        outcome.t_applied = net.t_applied
        if not lc.record_apply_result(net):
            # backend already undid and verified any partial state (or refused)
            if net.rollback_verified is True or net.status in (
                NetworkInterventionStatus.FAILED, NetworkInterventionStatus.PENDING
            ):
                self._active.pop(net.record_id, None)
                state.net = None
            return self._fail(outcome, ProbeStatus.APPLY_FAILED, net.notes)
        state.applied = True

        # 5. verify (live: measured target-vs-control; failure => abort)
        if self._interrupt_signal is not None:
            return self._fail(outcome, ProbeStatus.INTERRUPTED, "signal received after apply")
        self.backend.verify(net)
        ok = lc.record_verify_result(net)
        outcome.verification_measured = net.precision_check_pass is True
        if not ok:
            return self._fail(outcome, ProbeStatus.VERIFY_FAILED, net.notes)

        # 6. SLO-guarded observation
        if not self._observe(req, outcome, state):
            return
        # 7. collect observations while the rule is still active
        if collect_fn is not None:
            services = list(req.observe_services) or [req.candidate.service_id]
            obs = lc.observe(collect_fn, duration_s=req.observation_s, services=services)
            if not obs:
                return self._fail(
                    outcome, ProbeStatus.OBSERVATION_FAILED,
                    "no observations collected: " + lc.record.notes,
                )
            outcome.observations = obs
        outcome.status = ProbeStatus.COMPLETED

    def _observe(self, req: ProbeRequest, outcome: ProbeOutcome, state: "_RunState") -> bool:
        """Poll the safety controller every interval. Returns False if aborted."""
        waits = self.is_live or self._wait_in_dry_run
        t0 = self._clock()
        elapsed = 0.0
        while True:
            if self._interrupt_signal is not None:
                self._fail(outcome, ProbeStatus.INTERRUPTED, f"signal {self._interrupt_signal}")
                return False
            a = self.safety.assess_during_intervention(elapsed_s=elapsed, slo_guard=self.slo_guard)
            outcome.slo_trace.append({
                "t_elapsed_s": round(elapsed, 3),
                "decision": a.decision.value,
                "hard_stop": a.hard_stop_reason.value if a.hard_stop_reason else None,
                "checks_failed": list(a.checks_failed),
                "notes": a.notes,
            })
            if a.decision == SafetyDecision.SAFE_ABORT:
                hs = a.hard_stop_reason
                status = (
                    ProbeStatus.ABORTED_KILL_SWITCH if hs == HardStopReason.KILL_SWITCH
                    else ProbeStatus.ABORTED_SLO if hs in (HardStopReason.SLO_BREACH, HardStopReason.SLO_UNAVAILABLE)
                    else ProbeStatus.ABORTED_SAFETY
                )
                self._fail(outcome, status, f"{hs.value if hs else 'SAFE_ABORT'}: {a.notes}")
                return False
            if not waits:
                return True
            remaining = req.observation_s - elapsed
            if remaining <= 0:
                return True
            self._sleep(min(req.poll_interval_s, remaining))
            elapsed = self._clock() - t0

    # ------------------------------------------------------------------
    # rollback (always)
    # ------------------------------------------------------------------

    def _rollback_phase(self, outcome: ProbeOutcome, state: "_RunState") -> None:
        lc = state.lifecycle
        net = state.net
        rollback_error: Optional[BaseException] = state.rollback_error
        if net is not None and rollback_error is None:
            try:
                self.backend.rollback(net)
            except RollbackFailedError as exc:
                rollback_error = exc
            except Exception as exc:  # noqa: BLE001 - unverifiable => treated as failed
                rollback_error = RollbackFailedError(f"backend.rollback raised {exc!r}")
        if net is not None:
            ok = rollback_error is None and net.rollback_verified is not False
            if ok:
                self._active.pop(net.record_id, None)
            outcome.rollback_verified = bool(ok)
            post = self.safety.assess_post_rollback(
                rollback_succeeded=ok, rollback_record=net
            )
            if not ok:
                self.safety.trip_kill_switch("rollback not verified")
            outcome.slo_trace.append({
                "phase": "post_rollback", "decision": post.decision.value,
                "hard_stop": post.hard_stop_reason.value if post.hard_stop_reason else None,
                "notes": post.notes,
            })
            if lc is not None:
                lc.record_rollback_result(ok)
        elif lc is not None:
            lc.record_rollback_result(True)  # nothing was ever applied
            outcome.rollback_verified = True
        if state.reserved:
            self.ledger.commit(outcome.request.incident_id, outcome.elapsed_s)
        outcome.budget_used = self.ledger.used(outcome.request.incident_id)
        if lc is not None:
            lc.finalize()
        if rollback_error is not None:
            outcome.status = ProbeStatus.ROLLBACK_FAILED
            outcome.reason = (outcome.reason + " | " if outcome.reason else "") + str(rollback_error)
            err = rollback_error if isinstance(rollback_error, RollbackFailedError) else RollbackFailedError(str(rollback_error))
            err.outcome = outcome  # type: ignore[attr-defined]
            raise err


@dataclass
class _RunState:
    lifecycle: Optional[InterventionLifecycle] = None
    net: Optional[NetworkInterventionRecord] = None
    applied: bool = False
    reserved: bool = False
    rollback_error: Optional[BaseException] = None
