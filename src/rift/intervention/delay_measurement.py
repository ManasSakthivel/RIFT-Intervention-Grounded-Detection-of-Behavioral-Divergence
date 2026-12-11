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
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence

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
