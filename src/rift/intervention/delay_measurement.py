"""Measured verification of an applied netem delay.

Replaces the former "assume pass" / "grep the handle" verification.

Method: from the SOURCE network namespace, sample ICMP RTT to the TARGET
destination and to a CONTROL destination, once before apply and once after.
(The netem rule delays egress packets of the source device that match the
target's /32; echo replies leave the destination's own device, so the RTT grows
by the one-way configured delay.)

    added_target  = median(target_post)  - median(target_pre)
    delta_control = median(control_post) - median(control_pre)

PASS iff
    |added_target - requested| <= tolerance * requested        (default 20 %)
    and |delta_control| <= control_max_delta_ms                 (configured)

Anything that cannot be measured (too few replies, ping missing) is a FAILURE,
never a pass.

Second, independent method (``TcpConnectRttMeasurer``): repeated TCP ``connect()``
timing to ``host:port`` from inside the source namespace.  A connect to a port
that answers SYN-ACK costs exactly one RTT (SYN out, SYN-ACK back).  The netem
rule sits on the SOURCE device's egress only, so the SYN is delayed by the
configured delay while the SYN-ACK (leaving the target's own device) is not:
the added delay seen by a TCP connect is ~= the requested delay, exactly like
ICMP.  ``evaluate_dual_method`` PASSES only if both methods pass individually
AND their added-delay values agree; a missing/blocked method fails closed.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from src.rift.intervention.command_runner import CommandRunner

_TIME_RE = re.compile(r"time[=<]\s*([0-9]*\.?[0-9]+)\s*ms")


class MeasurementError(RuntimeError):
    pass


def parse_ping_rtts_ms(output: str) -> List[float]:
    return [float(m.group(1)) for m in _TIME_RE.finditer(output)]


class PingRttMeasurer:
    """ICMP RTT sampler running inside a namespace via ``wrap`` (argv prefix)."""

    def __init__(
        self,
        runner: CommandRunner,
        wrap: Sequence[str],
        count: int = 20,
        interval_s: float = 0.2,
        reply_timeout_s: int = 2,
        min_valid_fraction: float = 0.8,
    ):
        self._run = runner
        self._wrap = list(wrap)
        self.count = count
        self.interval_s = interval_s
        self.reply_timeout_s = reply_timeout_s
        self.min_valid_fraction = min_valid_fraction

    def sample(self, dest_ip: str) -> List[float]:
        argv = self._wrap + [
            "ping", "-n", "-c", str(self.count), "-i", f"{self.interval_s}",
            "-W", str(self.reply_timeout_s), dest_ip,
        ]
        budget = self.count * (self.interval_s + self.reply_timeout_s) + 5.0
        res = self._run(argv, budget)
        rtts = parse_ping_rtts_ms(res.stdout)
        if len(rtts) < self.min_valid_fraction * self.count:
            raise MeasurementError(
                f"only {len(rtts)}/{self.count} ICMP replies from {dest_ip} "
                f"(rc={res.returncode}, stderr={res.stderr.strip()!r})"
            )
        return rtts


# Runs INSIDE the namespace (``<wrap> python3 -c SCRIPT host port count timeout interval``).
# One line per attempt: connect time in ms on success, ``ERR <reason>`` otherwise.
_TCP_CONNECT_SCRIPT = (
    "import socket,sys,time\n"
    "h,p,n,t,i=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),float(sys.argv[4]),float(sys.argv[5])\n"
    "for k in range(n):\n"
    "    s=socket.socket(socket.AF_INET,socket.SOCK_STREAM)\n"
    "    s.settimeout(t)\n"
    "    t0=time.perf_counter()\n"
    "    try:\n"
    "        s.connect((h,p))\n"
    "        print('%.3f'%((time.perf_counter()-t0)*1000.0))\n"
    "    except Exception as e:\n"
    "        print('ERR '+type(e).__name__)\n"
    "    finally:\n"
    "        s.close()\n"
    "    sys.stdout.flush()\n"
    "    time.sleep(i)\n"
)
_FLOAT_LINE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*$")


def parse_tcp_connect_times_ms(output: str) -> List[float]:
    """Valid connect times (ms) from the helper output; ``ERR`` / junk lines are ignored."""
    vals: List[float] = []
    for line in (output or "").splitlines():
        m = _FLOAT_LINE_RE.match(line)
        if m:
            vals.append(float(m.group(1)))
    return vals


class TcpConnectRttMeasurer:
    """TCP-connect RTT sampler running inside a namespace via ``wrap`` (argv prefix).

    ``sample(dest_ip)`` has the same shape as ``PingRttMeasurer.sample``.  The
    destination must have ``port`` open (SYN-ACK); refused (RST) or filtered
    ports count as failed connects and therefore yield too few samples.
    """

    def __init__(
        self,
        runner: CommandRunner,
        wrap: Sequence[str],
        port: int = 80,
        count: int = 20,
        interval_s: float = 0.2,
        connect_timeout_s: float = 2.0,
        min_valid_fraction: float = 0.8,
        python: str = "python3",
    ):
        self._run = runner
        self._wrap = list(wrap)
        self.port = int(port)
        self.count = count
        self.interval_s = interval_s
        self.connect_timeout_s = connect_timeout_s
        self.min_valid_fraction = min_valid_fraction
        self.python = python

    def sample(self, dest_ip: str) -> List[float]:
        argv = self._wrap + [
            self.python, "-c", _TCP_CONNECT_SCRIPT,
            dest_ip, str(self.port), str(self.count),
            f"{self.connect_timeout_s}", f"{self.interval_s}",
        ]
        budget = self.count * (self.interval_s + self.connect_timeout_s) + 5.0
        res = self._run(argv, budget)
        times = parse_tcp_connect_times_ms(res.stdout)
        if len(times) < self.min_valid_fraction * self.count:
            raise MeasurementError(
                f"only {len(times)}/{self.count} TCP connects to {dest_ip}:{self.port} "
                f"succeeded (rc={res.returncode}, stderr={res.stderr.strip()!r})"
            )
        return times


@dataclass
class DelayVerdict:
    passed: bool
    requested_ms: float
    added_target_ms: float
    delta_control_ms: float
    tolerance: float
    control_max_delta_ms: float
    precision: float            # 1 - |added-requested|/requested
    reasons: List[str] = field(default_factory=list)
    samples: Dict[str, List[float]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def evaluate_added_delay(
    requested_ms: float,
    target_pre: Sequence[float],
    target_post: Sequence[float],
    control_pre: Sequence[float],
    control_post: Sequence[float],
    tolerance: float = 0.20,
    control_max_delta_ms: float = 5.0,
) -> DelayVerdict:
    if requested_ms <= 0:
        raise MeasurementError("requested_ms must be > 0 to verify a delay")
    for name, s in (("target_pre", target_pre), ("target_post", target_post),
                    ("control_pre", control_pre), ("control_post", control_post)):
        if not s:
            raise MeasurementError(f"no samples for {name}")
    added = statistics.median(target_post) - statistics.median(target_pre)
    dctl = statistics.median(control_post) - statistics.median(control_pre)
    rel_err = abs(added - requested_ms) / requested_ms
    reasons: List[str] = []
    if rel_err > tolerance:
        reasons.append(
            f"added delay {added:.2f}ms vs requested {requested_ms:.2f}ms "
            f"(error {rel_err:.1%} > {tolerance:.0%})"
        )
    if abs(dctl) > control_max_delta_ms:
        reasons.append(
            f"control destination delta {dctl:.2f}ms exceeds {control_max_delta_ms:.2f}ms"
        )
    return DelayVerdict(
        passed=not reasons,
        requested_ms=requested_ms,
        added_target_ms=added,
        delta_control_ms=dctl,
        tolerance=tolerance,
        control_max_delta_ms=control_max_delta_ms,
        precision=1.0 - rel_err,
        reasons=reasons,
        samples={
            "target_pre": list(target_pre), "target_post": list(target_post),
            "control_pre": list(control_pre), "control_post": list(control_post),
        },
    )


@dataclass
class DualDelayVerdict:
    passed: bool
    requested_ms: Optional[float]
    icmp_added_ms: Optional[float]
    tcp_added_ms: Optional[float]
    agreement_tolerance: float
    reasons: List[str] = field(default_factory=list)
    icmp: Optional[DelayVerdict] = None
    tcp: Optional[DelayVerdict] = None

    def to_dict(self) -> Dict[str, Any]:
        d = dict(self.__dict__)
        d["icmp"] = self.icmp.to_dict() if self.icmp else None
        d["tcp"] = self.tcp.to_dict() if self.tcp else None
        return d


def evaluate_dual_method(
    icmp_verdict: Optional[DelayVerdict],
    tcp_verdict: Optional[DelayVerdict],
    agreement_tolerance: float = 0.20,
    icmp_error: Optional[str] = None,
    tcp_error: Optional[str] = None,
) -> DualDelayVerdict:
    """PASS only if ICMP and TCP-connect both pass AND agree.

    ``None`` for a verdict means that method was unavailable/blocked (pass the
    ``MeasurementError`` text as ``*_error`` for the reason); that FAILS CLOSED.
    Agreement: ``|icmp_added - tcp_added| <= agreement_tolerance * requested``.
    """
    reasons: List[str] = []
    for name, v, err in (("ICMP", icmp_verdict, icmp_error), ("TCP", tcp_verdict, tcp_error)):
        if v is None:
            reasons.append(f"{name} measurement unavailable" + (f": {err}" if err else "")
                           + " (fail closed)")
        elif not v.passed:
            reasons.append(f"{name} verdict failed: " + "; ".join(v.reasons or ["no reason recorded"]))
    present = [v for v in (icmp_verdict, tcp_verdict) if v is not None]
    requested = present[0].requested_ms if present else None
    if icmp_verdict is not None and tcp_verdict is not None:
        if icmp_verdict.requested_ms != tcp_verdict.requested_ms:
            reasons.append(
                f"requested_ms mismatch between methods "
                f"({icmp_verdict.requested_ms} vs {tcp_verdict.requested_ms})"
            )
        else:
            diff = abs(icmp_verdict.added_target_ms - tcp_verdict.added_target_ms)
            if requested is None or requested <= 0 or diff > agreement_tolerance * requested:
                reasons.append(
                    f"ICMP added {icmp_verdict.added_target_ms:.2f}ms and TCP added "
                    f"{tcp_verdict.added_target_ms:.2f}ms disagree by {diff:.2f}ms "
                    f"(> {agreement_tolerance:.0%} of requested {requested}ms)"
                )
    return DualDelayVerdict(
        passed=not reasons,
        requested_ms=requested,
        icmp_added_ms=icmp_verdict.added_target_ms if icmp_verdict else None,
        tcp_added_ms=tcp_verdict.added_target_ms if tcp_verdict else None,
        agreement_tolerance=agreement_tolerance,
        reasons=reasons,
        icmp=icmp_verdict,
        tcp=tcp_verdict,
    )
