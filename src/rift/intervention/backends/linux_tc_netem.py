"""Linux tc netem backend — per-destination latency in an explicit network namespace.

Status: rewritten in recovery P1.  Unit-tested on macOS with an injected fake
command runner; the real-kernel behaviour is covered by the ``linux_netns``
integration tests (tests/integration/test_linux_netns.py), which are SKIPPED
unless run as root on Linux.

Requires: Linux, CAP_NET_ADMIN, an explicit namespace wrapper
(``sandbox_namespace`` -> ``ip netns exec``, ``container_pid`` -> ``nsenter -t``,
``netns_path`` -> ``nsenter --net=``).  Never targets the host namespace.

FINAL tc COMMANDS (see src/rift/intervention/tc_plan.py)
-------------------------------------------------------
Pre-flight (inside the target netns)::

    tc -j qdisc show dev D          # snapshot A
    tc -j filter show dev D         # snapshot B
    ip -j -4 addr show dev D        # source addresses (destination must not be one)

Apply::

    tc qdisc add dev D root handle 1: prio bands 3 priomap 2 2 2 2 2 2 2 2 2 2 2 2 2 2 2 2
    tc qdisc add dev D parent 1:1 handle 10: netem delay <lat>ms <jit>ms distribution normal loss <p>%
    tc filter add dev D parent 1: protocol ip prio 1 u32 match ip dst <ip>/32 flowid 1:1

Rollback (only the artifacts still present, in reverse order)::

    tc filter del dev D parent 1: protocol ip prio 1
    tc qdisc  del dev D parent 1:1 handle 10:
    tc qdisc  del dev D root handle 1:

Why this design: priomap value 2 selects band 3 (class 1:3).  All unclassified
traffic therefore goes to 1:3, which has no netem.  netem sits under 1:1 with
the unique non-root handle ``10:`` and is reached only by the u32 match on the
destination /32.  (The previous design used ``priomap 0*16`` -> everything to
band 1, and gave netem the same handle as the root.)

SAFETY PROPERTIES ENFORCED HERE
-------------------------------
* ``apply`` needs an AuthorizationToken (authorization.py) bound to the record.
* Destination validated by DestinationPolicy (explicit allow-listed subnet).
* Target netns must differ from the host's and the controller's.
* Pre-flight refuses unless the root qdisc is a kernel default with no filters
  (a non-default root is never modified or deleted); one active rule per
  (namespace, device); a second apply fails closed.
* Detached TTL watchdog armed BEFORE the first tc command.
* Any failed step -> already-applied steps are undone, state re-read and
  compared with the snapshot, status FAILED with tc stderr.
* Rollback: state re-read and compared (parsed JSON) with the snapshot, bounded
  retries with exponential backoff; on failure ROLLBACK_FAILED, kill switch
  tripped, backend latched, RollbackFailedError raised, watchdog left armed.
  ROLLED_BACK is only ever set after verified equality.
* ``verify`` measures target-vs-control RTT (delay_measurement.py).
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.rift.intervention import tc_plan, ttl_watchdog
from src.rift.intervention.authorization import AuthorizationToken, verify_and_consume
from src.rift.intervention.command_runner import (
    CommandResult,
    CommandRunner,
    SubprocessRunner,
    TranscriptRunner,
)
from src.rift.intervention.delay_measurement import (
    MeasurementError,
    PingRttMeasurer,
    TcpConnectRttMeasurer,
    evaluate_added_delay,
    evaluate_dual_method,
)
from src.rift.intervention.destination import DestinationError, DestinationPolicy
from src.rift.intervention.errors import RollbackFailedError
from src.rift.intervention.network_intervention import (
    NetworkInterventionRecord,
    NetworkInterventionStatus,
)


@dataclass
class _Active:
    record: NetworkInterventionRecord
    key: Tuple[str, str]
    steps: List[tc_plan.Step]
    applied_steps: List[tc_plan.Step]
    snapshot: tc_plan.TcState
    watchdog: Any
    baseline: Dict[str, List[float]] = field(default_factory=dict)


class LinuxTcNetemBackend:
    """Live Linux tc u32 + per-destination netem backend (see module docstring)."""

    name: str = "LINUX_TC_NETEM"
    is_live: bool = True

    def __init__(
        self,
        sandbox_namespace: Optional[str] = None,
        container_pid: Optional[int] = None,
        netns_path: Optional[str] = None,
        *,
        namespace_label: Optional[str] = None,
        runner: Optional[CommandRunner] = None,
        allowed_subnets: Sequence[str] = (),
        measurer_factory: Optional[Callable[[CommandRunner, Sequence[str]], Any]] = None,
        tcp_port: Optional[int] = None,
        tcp_measurer_factory: Optional[Callable[[CommandRunner, Sequence[str], int], Any]] = None,
        tolerance: float = 0.20,
        control_max_delta_ms: float = 5.0,
        rollback_retries: int = 3,
        rollback_backoff_s: float = 0.2,
        sleep: Callable[[float], None] = time.sleep,
        watchdog_margin_s: float = 10.0,
        watchdog_state_dir: Optional[str] = None,
        arm_watchdog: Optional[Callable[..., Any]] = None,
        on_rollback_failed: Optional[Callable[[str], None]] = None,
    ):
        self.sandbox_namespace = sandbox_namespace
        self.container_pid = container_pid
        self.netns_path = netns_path
        self.namespace_label = namespace_label or sandbox_namespace
        self._active: Dict[Tuple[str, str], _Active] = {}

        self.transcript_runner = TranscriptRunner(runner or SubprocessRunner())
        self._run: CommandRunner = self.transcript_runner
        self.policy = DestinationPolicy(allowed_subnets)
        self._measurer_factory = measurer_factory or (lambda r, w: PingRttMeasurer(r, w))
        # Second, independent measurement (TCP connect to a listener on ``tcp_port`` on BOTH the
        # target and the control address).  Mandatory: without it apply is refused (fail closed).
        self.tcp_port = tcp_port
        self._tcp_measurer_factory = tcp_measurer_factory or (
            lambda r, w, port: TcpConnectRttMeasurer(r, w, port=port)
        )
        self.tolerance = tolerance
        self.control_max_delta_ms = control_max_delta_ms
        self.rollback_retries = max(1, rollback_retries)
        self.rollback_backoff_s = rollback_backoff_s
        self._sleep = sleep
        self.watchdog_margin_s = watchdog_margin_s
        self.watchdog_state_dir = watchdog_state_dir
        self._arm_watchdog = arm_watchdog or ttl_watchdog.arm
        self.on_rollback_failed = on_rollback_failed
        self._latched: Optional[str] = None

        # Validate that a namespace wrapper is present and does not target host
        self._validate_isolation_target()

    # ------------------------------------------------------------------
    # isolation target
    # ------------------------------------------------------------------

    def _validate_isolation_target(self) -> None:
        """Fail closed if targeting host namespace or no namespace provided."""
        if self.container_pid is not None and self.container_pid in (0, 1):
            raise ValueError(
                f"Invalid container_pid={self.container_pid}: targeting host PID namespace is forbidden."
            )
        if self.sandbox_namespace and self.sandbox_namespace.lower() in ("host", "root", "default"):
            raise ValueError(
                f"Invalid sandbox_namespace='{self.sandbox_namespace}': targeting host namespace is forbidden."
            )
        if self.netns_path and self.netns_path in ("/proc/1/ns/net", "/proc/self/ns/net"):
            raise ValueError(
                f"Invalid netns_path='{self.netns_path}': targeting host namespace descriptor is forbidden."
            )

    def _wrap_ns(self, cmd: List[str]) -> List[str]:
        if self.container_pid is not None and self.container_pid > 1:
            return ["nsenter", "-t", str(self.container_pid), "-n"] + cmd
        elif self.netns_path:
            return ["nsenter", f"--net={self.netns_path}"] + cmd
        elif self.sandbox_namespace:
            return ["ip", "netns", "exec", self.sandbox_namespace] + cmd
        else:
            raise ValueError(
                "Host network namespace intervention forbidden: an explicit, "
                "validated container network namespace (container_pid, netns_path, "
                "or sandbox_namespace) is required."
            )

    def _ns_ref_path(self) -> str:
        if self.container_pid is not None and self.container_pid > 1:
            return f"/proc/{self.container_pid}/ns/net"
        if self.netns_path:
            return self.netns_path
        if self.sandbox_namespace:
            return f"/var/run/netns/{self.sandbox_namespace}"
        raise ValueError("no namespace target")

    def _ns_key(self, iface: str) -> Tuple[str, str]:
        return (self._ns_ref_path(), iface)

    # ------------------------------------------------------------------
    # low-level helpers
    # ------------------------------------------------------------------

    def _in_ns(self, argv: Sequence[str], timeout_s: float = 10.0) -> CommandResult:
        """Run ``argv`` inside the target namespace."""
        return self._run(self._wrap_ns(list(argv)), timeout_s)

    def _inode(self, path: str) -> int:
        res = self._run(["stat", "-L", "-c", "%i", path], 5.0)
        if res.returncode != 0 or not res.stdout.strip().isdigit():
            raise RuntimeError(f"cannot stat netns {path}: {res.stderr.strip()}")
        return int(res.stdout.strip())

    def netns_identifier(self) -> str:
        """Kernel identifier (inode) of the target network namespace, as ``stat -L %i``."""
        return str(self._inode(self._ns_ref_path()))

    def _assert_not_host_netns(self) -> None:
        target = self._inode(self._ns_ref_path())
        for forbidden in ("/proc/1/ns/net", "/proc/self/ns/net"):
            if target == self._inode(forbidden):
                raise ValueError(
                    f"Host network namespace intervention forbidden: target netns "
                    f"inode {target} equals {forbidden}"
                )

    def _read_state(self, iface: str) -> tc_plan.TcState:
        out: List[List[Dict[str, Any]]] = []
        for argv, what in zip(tc_plan.snapshot_cmds(iface), ("qdisc show", "filter show")):
            res = self._in_ns(argv)
            if res.returncode != 0:
                raise tc_plan.TcStateError(f"tc {what} failed rc={res.returncode}: {res.stderr.strip()}")
            out.append(tc_plan.parse_tc_json(res.stdout, what))
        return tc_plan.make_state(out[0], out[1])

    def _source_addresses(self, iface: str) -> List[str]:
        res = self._in_ns(["ip", "-j", "-4", "addr", "show", "dev", iface])
        if res.returncode != 0:
            raise RuntimeError(f"cannot read source addresses: {res.stderr.strip()}")
        try:
            data = json.loads(res.stdout or "[]")
        except ValueError as exc:
            raise RuntimeError(f"ip -j addr output not JSON: {exc}") from exc
        return [a["local"] for d in data for a in d.get("addr_info", []) if "local" in a]

    @staticmethod
    def _fail(record: NetworkInterventionRecord, msg: str) -> NetworkInterventionRecord:
        record.status = NetworkInterventionStatus.FAILED
        record.notes = msg
        return record

    # ------------------------------------------------------------------
    # restore (shared by failed-apply undo and rollback)
    # ------------------------------------------------------------------

    def _remaining_undo(
        self, state: tc_plan.TcState, steps: Sequence[tc_plan.Step], band: int
    ) -> List[Tuple[str, Tuple[str, ...]]]:
        """Undo commands for artifacts that still exist, in reverse order.

        Nothing is ever undone unless the current root is the RIFT prio root.
        """
        roots = tc_plan.root_entries(state)
        if not (len(roots) == 1 and tc_plan.is_rift_root(roots[0])):
            return []
        present = {
            "root_prio": True,
            "netem": tc_plan.find_netem(state, band) is not None,
            "u32_filter": bool(state.filt),
        }
        return [(s.name, s.undo_argv) for s in reversed(list(steps)) if present.get(s.name)]

    def _restore_and_verify(
        self,
        record: NetworkInterventionRecord,
        steps: Sequence[tc_plan.Step],
        snapshot: tc_plan.TcState,
    ) -> bool:
        """Undo ``steps`` and verify the device state equals ``snapshot``.

        Return codes of every undo command are checked and logged in
        ``record.notes``; the final authority is the re-read state.
        """
        band = tc_plan.netem_band(record.tc_handle)
        for attempt in range(self.rollback_retries):
            record.rollback_attempts += 1
            try:
                state = self._read_state(record.interface)
            except (tc_plan.TcStateError, RuntimeError) as exc:
                record.notes += f" | rollback attempt {attempt + 1}: cannot read state: {exc}"
                state = None
            if state is not None:
                if tc_plan.states_equal(state, snapshot):
                    return True
                for name, argv in self._remaining_undo(state, steps, band):
                    res = self._in_ns(argv)
                    if res.returncode != 0:
                        record.notes += (
                            f" | rollback attempt {attempt + 1}: {name} undo rc="
                            f"{res.returncode} stderr={res.stderr.strip()!r}"
                        )
                try:
                    state = self._read_state(record.interface)
                    if tc_plan.states_equal(state, snapshot):
                        return True
                except (tc_plan.TcStateError, RuntimeError) as exc:
                    record.notes += f" | post-undo state read failed: {exc}"
            if attempt + 1 < self.rollback_retries:
                self._sleep(self.rollback_backoff_s * (2 ** attempt))
        return False

    def _rollback_failed(self, record: NetworkInterventionRecord, reason: str) -> None:
        record.status = NetworkInterventionStatus.ROLLBACK_FAILED
        record.rollback_verified = False
        record.notes += f" | ROLLBACK_FAILED: {reason}"
        self._latched = reason
        if self.on_rollback_failed is not None:
            try:
                self.on_rollback_failed(reason)
            except Exception:  # noqa: BLE001 - the latch above already blocks this backend
                pass
        raise RollbackFailedError(
            f"rollback for record {record.record_id} could not be verified: {reason}"
        )

    # ------------------------------------------------------------------
    # apply
    # ------------------------------------------------------------------

    def apply(
        self,
        record: NetworkInterventionRecord,
        token: Optional[AuthorizationToken] = None,
    ) -> NetworkInterventionRecord:
        """Apply per-destination netem. Requires an AuthorizationToken."""
        # The backend reads the namespace identifier itself (never from the token/caller)
        # and verifies the HMAC/binding/expiry/single-use BEFORE any tc command is built.
        verify_and_consume(token, record, self.namespace_label or "", netns_id=self.netns_identifier())
        t_mark = len(self.transcript_runner.entries)
        try:
            return self._apply_checked(record, token)
        finally:
            record.tc_transcript.extend(self.transcript_runner.entries[t_mark:])

    def _apply_checked(self, record, token) -> NetworkInterventionRecord:
        if self._latched:
            return self._fail(record, f"REFUSED: backend latched after rollback failure: {self._latched}")
        if record.latency_ms <= 0:
            return self._fail(record, "REFUSED: only delay probes (latency_ms > 0) are verifiable")
        if not record.control_ip:
            return self._fail(record, "REFUSED: control_ip is required for measured verification")
        if self.tcp_port is None:
            return self._fail(
                record,
                "REFUSED: tcp_port is required (verification needs ICMP and TCP-connect to agree)",
            )
        key = self._ns_key(record.interface)
        if key in self._active:
            return self._fail(
                record,
                f"REFUSED: device {record.interface} in {key[0]} already has an active RIFT rule "
                "(second apply fails closed)",
            )

        # Namespace identity, destination validation
        self._assert_not_host_netns()
        try:
            src_addrs = self._source_addresses(record.interface)
            record.destination_ip = self.policy.validate(record.destination_ip, src_addrs)
            record.control_ip = self.policy.validate(record.control_ip, src_addrs)
        except DestinationError as exc:
            return self._fail(record, f"REFUSED: destination rejected: {exc}")
        if record.control_ip == record.destination_ip:
            return self._fail(record, "REFUSED: control_ip equals destination_ip")
        steps = tc_plan.build_apply_steps(
            record.interface, record.destination_ip, record.latency_ms,
            record.jitter_ms, record.packet_loss_pct, record.tc_handle,
        )
        band = tc_plan.netem_band(record.tc_handle)

        # Snapshot + pre-flight
        try:
            snapshot = self._read_state(record.interface)
        except (tc_plan.TcStateError, RuntimeError) as exc:
            return self._fail(record, f"REFUSED: cannot snapshot tc state: {exc}")
        problem = tc_plan.preflight_problem(snapshot)
        if problem:
            return self._fail(record, f"REFUSED: pre-flight: {problem}")

        # Baseline RTT (nothing applied yet)
        measurer = self._measurer_factory(self._run, self._wrap_ns([]))
        tcp = self._tcp_measurer_factory(self._run, self._wrap_ns([]), self.tcp_port)
        try:
            baseline = {
                "target_pre": measurer.sample(record.destination_ip),
                "control_pre": measurer.sample(record.control_ip),
                "tcp_target_pre": tcp.sample(record.destination_ip),
                "tcp_control_pre": tcp.sample(record.control_ip),
            }
        except MeasurementError as exc:
            return self._fail(record, f"REFUSED: baseline RTT measurement failed: {exc}")

        # Watchdog BEFORE the first mutating command
        try:
            wd = self._arm_watchdog(
                wrap=self._wrap_ns([]),
                dev=record.interface,
                ttl_s=token.max_lifetime_s + self.watchdog_margin_s,
                state_dir=self.watchdog_state_dir,
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(record, f"REFUSED: watchdog could not be armed: {exc}")

        active = _Active(record, key, steps, [], snapshot, wd, baseline)
        failure: Optional[str] = None
        try:
            for step in steps:
                res = self._in_ns(step.argv)
                if res.returncode != 0:
                    failure = (
                        f"tc step {step.name!r} failed rc={res.returncode}: "
                        f"{' '.join(step.argv)}\nstderr: {res.stderr.strip()}"
                    )
                    break
                active.applied_steps.append(step)
            if failure is None:
                problem = tc_plan.applied_structure_problem(self._read_state(record.interface), band)
                if problem:
                    failure = f"post-apply structure check: {problem}"
        except BaseException:
            # signal / unexpected error mid-sequence: undo, then propagate
            try:
                ok = self._restore_and_verify(record, active.applied_steps, snapshot)
            except BaseException:  # noqa: BLE001
                ok = False
            if ok:
                wd.disarm()
                record.status = NetworkInterventionStatus.FAILED
                record.rollback_verified = True
            else:
                self._active[key] = active  # watchdog stays armed
                self._rollback_failed(record, "undo after interrupted apply not verified")
            raise

        if failure is not None:
            return self._undo_failed_apply(record, active, failure)

        record.t_applied = time.time()
        record.status = NetworkInterventionStatus.APPLIED
        self._active[key] = active
        return record

    def _undo_failed_apply(self, record, active: _Active, msg: str) -> NetworkInterventionRecord:
        record.notes = msg
        ok = self._restore_and_verify(record, active.applied_steps, active.snapshot)
        if not ok:
            self._active[active.key] = active  # watchdog stays armed
            self._rollback_failed(record, f"undo after failed apply not verified; original failure: {msg}")
        active.watchdog.disarm()
        record.status = NetworkInterventionStatus.FAILED
        record.rollback_verified = True
        return record

    # ------------------------------------------------------------------
    # verify (measured)
    # ------------------------------------------------------------------

    def verify(self, record: NetworkInterventionRecord) -> NetworkInterventionRecord:
        """Measured verification: target-vs-control added RTT, tolerance ±20%."""
        if record.status != NetworkInterventionStatus.APPLIED:
            record.notes = "Cannot verify: not in APPLIED state."
            return record
        active = self._active.get(self._ns_key(record.interface))
        if active is None or active.record.record_id != record.record_id:
            record.notes = "Cannot verify: no active rule for this record."
            return record
        t_mark = len(self.transcript_runner.entries)
        measurer = self._measurer_factory(self._run, self._wrap_ns([]))
        tcp = self._tcp_measurer_factory(self._run, self._wrap_ns([]), self.tcp_port)
        kw = dict(tolerance=self.tolerance, control_max_delta_ms=self.control_max_delta_ms)
        verdicts: Dict[str, Any] = {"icmp": None, "tcp": None}
        errors: Dict[str, str] = {}
        for name, m, pre_t, pre_c in (
            ("icmp", measurer, "target_pre", "control_pre"),
            ("tcp", tcp, "tcp_target_pre", "tcp_control_pre"),
        ):
            try:
                verdicts[name] = evaluate_added_delay(
                    record.latency_ms,
                    active.baseline[pre_t], m.sample(record.destination_ip),
                    active.baseline[pre_c], m.sample(record.control_ip),
                    **kw,
                )
            except MeasurementError as exc:
                errors[name] = str(exc)
        dual = evaluate_dual_method(
            verdicts["icmp"], verdicts["tcp"], agreement_tolerance=self.tolerance,
            icmp_error=errors.get("icmp"), tcp_error=errors.get("tcp"),
        )
        if verdicts["icmp"] is None or verdicts["tcp"] is None:
            record.precision_check_pass = False
            record.isolation_verified = False
            record.status = NetworkInterventionStatus.CONFOUNDED
            record.notes += (
                " | verification impossible (treated as failure): " + "; ".join(dual.reasons)
            )
            record.measurement = {"dual": dual.to_dict(), "errors": errors}
            record.tc_transcript.extend(self.transcript_runner.entries[t_mark:])
            return record
        verdict = verdicts["icmp"]
        record.measurement = dict(verdict.to_dict())          # ICMP verdict at top level (unchanged keys)
        record.measurement["tcp"] = verdicts["tcp"].to_dict()
        record.measurement["dual"] = {k: v for k, v in dual.to_dict().items() if k not in ("icmp", "tcp")}
        record.precision_achieved = verdict.precision
        record.precision_check_pass = all(
            abs(v.added_target_ms - record.latency_ms) <= self.tolerance * record.latency_ms
            for v in (verdicts["icmp"], verdicts["tcp"])
        )
        record.isolation_verified = all(
            abs(v.delta_control_ms) <= self.control_max_delta_ms for v in (verdicts["icmp"], verdicts["tcp"])
        )
        if dual.passed:
            record.status = NetworkInterventionStatus.VERIFIED
        else:
            record.status = NetworkInterventionStatus.CONFOUNDED
            record.notes += " | verification failed: " + "; ".join(dual.reasons)
        record.tc_transcript.extend(self.transcript_runner.entries[t_mark:])
        return record

    # ------------------------------------------------------------------
    # rollback
    # ------------------------------------------------------------------

    def rollback(self, record: NetworkInterventionRecord) -> NetworkInterventionRecord:
        """Remove the rule and verify state == snapshot. Raises RollbackFailedError otherwise."""
        key = self._ns_key(record.interface)
        active = self._active.get(key)
        if active is None or active.record.record_id != record.record_id:
            # Nothing applied by this backend for this record (e.g. apply was
            # refused, or its own undo already restored and verified the state).
            return record
        t_mark = len(self.transcript_runner.entries)
        try:
            ok = self._restore_and_verify(record, active.applied_steps, active.snapshot)
            if not ok:
                self._rollback_failed(record, "state after rollback differs from snapshot")
            record.t_rolled_back = time.time()
            record.rollback_verified = True
            record.status = NetworkInterventionStatus.ROLLED_BACK
            active.watchdog.disarm()
            self._active.pop(key, None)
            return record
        finally:
            record.tc_transcript.extend(self.transcript_runner.entries[t_mark:])

    def rollback_all(self) -> List[NetworkInterventionRecord]:
        rolled: List[NetworkInterventionRecord] = []
        first_error: Optional[BaseException] = None
        for key in list(self._active.keys()):
            rec = self._active[key].record
            try:
                rolled.append(self.rollback(rec))
            except RollbackFailedError as exc:
                first_error = first_error or exc
        if first_error:
            raise first_error
        return rolled
