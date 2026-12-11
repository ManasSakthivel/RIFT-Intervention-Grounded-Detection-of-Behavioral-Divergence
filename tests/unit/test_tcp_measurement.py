"""TCP-connect RTT measurer and the dual-method (ICMP + TCP) agreement rule."""
from __future__ import annotations

import pytest

from src.rift.intervention.command_runner import CommandResult
from src.rift.intervention.delay_measurement import (
    MeasurementError,
    TcpConnectRttMeasurer,
    evaluate_added_delay,
    evaluate_dual_method,
    parse_tcp_connect_times_ms,
)

WRAP = ["ip", "netns", "exec", "rift-eval-src"]


class Runner:
    def __init__(self, stdout="", rc=0, stderr=""):
        self.calls = []
        self.res = CommandResult(rc, stdout, stderr)

    def __call__(self, argv, timeout_s=10.0):
        self.calls.append((list(argv), timeout_s))
        return self.res


def _lines(vals):
    return "".join(f"{v:.3f}\n" for v in vals)


def _verdict(added, requested=100.0, base=10.0, ctl=0.0):
    pre = [base] * 5
    return evaluate_added_delay(
        requested, pre, [base + added] * 5, [5.0] * 5, [5.0 + ctl] * 5
    )


def test_parse_ignores_err_and_junk():
    out = "12.5\nERR timeout\n\ngarbage 3.0\n 7.25 \n-4\n"
    assert parse_tcp_connect_times_ms(out) == [12.5, 7.25]


def test_sample_wraps_in_namespace_and_returns_times():
    r = Runner(_lines([10.0] * 20))
    m = TcpConnectRttMeasurer(r, WRAP, port=8080, count=20)
    assert m.sample("10.0.0.2") == [10.0] * 20
    argv, timeout = r.calls[0]
    assert argv[:4] == WRAP and argv[4:6] == ["python3", "-c"]
    assert argv[7:9] == ["10.0.0.2", "8080"] and argv[9] == "20"
    compile(argv[6], "<helper>", "exec")          # helper script is valid python
    assert timeout > 20 * 0.2


def test_sample_tolerates_a_few_failures():
    out = _lines([10.0] * 17) + "ERR timeout\n" * 3
    assert len(TcpConnectRttMeasurer(Runner(out), WRAP, count=20).sample("1.1.1.1")) == 17


def test_tcp_blocked_raises():
    out = "ERR timeout\n" * 20
    with pytest.raises(MeasurementError, match="0/20 TCP connects"):
        TcpConnectRttMeasurer(Runner(out, rc=0), WRAP, count=20).sample("1.1.1.1")


def test_too_few_valid_raises_and_missing_python_raises():
    with pytest.raises(MeasurementError):
        TcpConnectRttMeasurer(Runner(_lines([10.0] * 15)), WRAP, count=20).sample("1.1.1.1")
    with pytest.raises(MeasurementError, match="rc=127"):
        TcpConnectRttMeasurer(Runner("", rc=127, stderr="python3: not found"), WRAP).sample("1.1.1.1")


def test_icmp_blocked_fails_closed():
    tcp = _verdict(100.0)
    v = evaluate_dual_method(None, tcp, icmp_error="only 0/20 ICMP replies")
    assert not v.passed and v.icmp_added_ms is None
    assert any("ICMP measurement unavailable" in r and "fail closed" in r for r in v.reasons)


def test_tcp_blocked_fails_closed():
    v = evaluate_dual_method(_verdict(100.0), None, tcp_error="0/20 TCP connects")
    assert not v.passed and v.tcp_added_ms is None
    assert any("TCP measurement unavailable" in r for r in v.reasons)


def test_both_unavailable_fails():
    v = evaluate_dual_method(None, None)
    assert not v.passed and len(v.reasons) == 2 and v.requested_ms is None


def test_both_agree_pass():
    v = evaluate_dual_method(_verdict(100.0), _verdict(108.0))
    assert v.passed and v.reasons == []
    assert v.to_dict()["icmp"]["passed"] is True


def test_agreement_boundary_inclusive():
    # both individually pass at 20 % tolerance (|added-100| <= 20); differ by exactly 20 = 0.20*100
    v = evaluate_dual_method(_verdict(90.0), _verdict(110.0))
    assert v.passed


def test_disagree_fails_even_if_both_pass_individually():
    a, b = _verdict(85.0), _verdict(115.0)         # each within 20 % of 100, differ by 30
    assert a.passed and b.passed
    v = evaluate_dual_method(a, b)
    assert not v.passed and any("disagree" in r for r in v.reasons)
    # a looser agreement tolerance accepts the same pair
    assert evaluate_dual_method(a, b, agreement_tolerance=0.30).passed


def test_individual_failure_fails_dual_even_when_methods_agree():
    a, b = _verdict(40.0), _verdict(42.0)          # agree with each other, both wrong
    assert not a.passed and not b.passed
    v = evaluate_dual_method(a, b)
    assert not v.passed
    assert sum("verdict failed" in r for r in v.reasons) == 2
    assert not any("disagree" in r for r in v.reasons)


def test_control_delta_failure_propagates():
    v = evaluate_dual_method(_verdict(100.0, ctl=50.0), _verdict(100.0))
    assert not v.passed and any("ICMP verdict failed" in r for r in v.reasons)


def test_requested_mismatch_fails():
    v = evaluate_dual_method(_verdict(100.0, requested=100.0), _verdict(50.0, requested=50.0))
    assert not v.passed and any("requested_ms mismatch" in r for r in v.reasons)
