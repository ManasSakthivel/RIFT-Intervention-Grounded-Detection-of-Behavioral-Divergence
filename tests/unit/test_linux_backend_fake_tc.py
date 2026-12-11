"""LinuxTcNetemBackend against the stateful FakeKernel (macOS-runnable).

These tests check command sequences, snapshot/restore equality, failure
handling and token enforcement.  They do NOT show how a real kernel behaves;
see tests/integration/test_linux_netns.py (SKIPPED unless run as root on Linux).
"""
from __future__ import annotations

import copy

import pytest

from src.rift.intervention import tc_plan
from src.rift.intervention.authorization import AuthorizationError, AuthorizationToken
from src.rift.intervention.errors import RollbackFailedError
from src.rift.intervention.network_intervention import NetworkInterventionStatus as S
from tests.support.builders import (
    CONTROL_IP, NS, SRC_IP, SUBNET, TARGET_IP, WatchdogFactory, new_backend, new_kernel,
)
from tests.support.fake_tc import HOST_INODE, foreign_htb_root
from tests.support.tokens import approved_assessment, denied_assessment, make_record, token_for

WRAP = ["ip", "netns", "exec", NS]
PRIOMAP = ["2"] * 16


def _apply(backend, record=None, **kw):
    record = record or make_record(**kw)
    return backend.apply(record, token_for(record, NS))


def _mut(kernel):
    return kernel.tc_mutations()


# ----------------------------------------------------------------------------
# 1a  qdisc design / exact command sequence
# ----------------------------------------------------------------------------

class TestCommandSequence:
    def test_exact_apply_and_rollback_sequence(self):
        k = new_kernel()
        b = new_backend(k)
        rec = _apply(b)
        assert rec.status == S.APPLIED
        assert _mut(k) == [
            ["tc", "qdisc", "add", "dev", "eth0", "root", "handle", "1:", "prio", "bands", "3",
             "priomap", *PRIOMAP],
            ["tc", "qdisc", "add", "dev", "eth0", "parent", "1:1", "handle", "10:", "netem",
             "delay", "100.0ms", "5.0ms", "distribution", "normal", "loss", "0.00%"],
            ["tc", "filter", "add", "dev", "eth0", "parent", "1:", "protocol", "ip", "prio", "1",
             "u32", "match", "ip", "dst", f"{TARGET_IP}/32", "flowid", "1:1"],
        ]
        n = k.mark()
        b.verify(rec)
        b.rollback(rec)
        rb = [e["argv"] for e in k.log[n:] if e["label"].startswith("del:")]
        assert rb == [
            ["tc", "filter", "del", "dev", "eth0", "parent", "1:", "protocol", "ip", "prio", "1"],
            ["tc", "qdisc", "del", "dev", "eth0", "parent", "1:1", "handle", "10:"],
            ["tc", "qdisc", "del", "dev", "eth0", "root", "handle", "1:"],
        ]

    def test_every_command_runs_inside_the_named_namespace(self):
        k = new_kernel()
        b = new_backend(k)
        rec = _apply(b)
        b.verify(rec)
        b.rollback(rec)
        # stat on the namespace reference is the only command allowed outside the wrapper
        for raw in k.raw_log:
            if raw[0] == "stat":
                continue
            assert raw[:4] == WRAP, raw

    def test_snapshot_commands_are_json_show_for_qdisc_and_filter(self):
        k = new_kernel()
        b = new_backend(k)
        _apply(b)
        shows = [e["argv"] for e in k.log if e["label"].startswith("show:")]
        assert shows[0] == ["tc", "-j", "qdisc", "show", "dev", "eth0"]
        assert shows[1] == ["tc", "-j", "filter", "show", "dev", "eth0"]

    def test_netem_has_unique_nonroot_handle_and_unclassified_goes_to_plain_band(self):
        k = new_kernel()
        b = new_backend(k)
        _apply(b)
        qd = k.state()["qdisc"]
        root = next(q for q in qd if q.get("root"))
        netem = next(q for q in qd if q["kind"] == "netem")
        assert root["handle"] == "1:" and netem["handle"] == "10:" and netem["handle"] != root["handle"]
        assert netem["parent"] == "1:1"
        assert root["options"]["priomap"] == [2] * 16          # every priority -> band 3 (1:3)
        assert not any(q["kind"] == "netem" and q["parent"] == "1:3" for q in qd)
        flt = [f for f in k.state()["filter"] if f.get("options")]
        assert len(flt) == 1 and flt[0]["options"]["flowid"] == "1:1"
        assert flt[0]["options"]["match"]["dst"] == TARGET_IP

    def test_unmatched_destination_is_not_delayed(self):
        k = new_kernel()
        b = new_backend(k)
        _apply(b)
        assert k.state() and k._delay_for(k._s["devs"]["eth0"], CONTROL_IP) == 0.0
        assert k._delay_for(k._s["devs"]["eth0"], TARGET_IP) == pytest.approx(100.0)

    @pytest.mark.parametrize("handle", ["3:", "0:", "4:"])
    def test_invalid_band_rejected(self, handle):
        with pytest.raises(ValueError):
            tc_plan.build_apply_steps("eth0", TARGET_IP, 100, 5, 0, handle)

    def test_hardcoded_defaults_are_gone(self):
        import inspect
        from src.rift.intervention import intervention_lifecycle as il
        from src.rift.intervention.backends import linux_tc_netem as bk
        for mod in (il, bk, tc_plan):
            src = inspect.getsource(mod)
            code = [ln for ln in src.splitlines() if not ln.lstrip().startswith(("#", '"', "'"))]
            assert not any('"0.0.0.0"' in ln or "'0.0.0.0'" in ln for ln in code), mod.__name__
            assert "10.0.0.1" not in "\n".join(code), mod.__name__


# ----------------------------------------------------------------------------
# 1c  snapshot / pre-flight
# ----------------------------------------------------------------------------

class TestPreflightAndSnapshot:
    def test_foreign_root_qdisc_is_refused_and_never_touched(self):
        k = new_kernel(initial_qdisc=[foreign_htb_root()])
        before = k.state()
        b = new_backend(k)
        rec = _apply(b)
        assert rec.status == S.FAILED and "non-default root qdisc" in rec.notes
        assert k.tc_mutations() == []                      # nothing added, nothing deleted
        assert k.state() == before

    def test_foreign_prio_root_with_same_handle_still_refused(self):
        foreign = {"kind": "prio", "handle": "1:", "root": True, "refcnt": 2,
                   "options": {"bands": 3, "priomap": [1] * 16}}
        k = new_kernel(initial_qdisc=[foreign])
        rec = _apply(new_backend(k))
        assert rec.status == S.FAILED
        assert k.tc_mutations() == []

    def test_existing_filters_refuse(self):
        k = new_kernel()
        k.set_state("eth0", [{"kind": "noqueue", "handle": "0:", "root": True, "refcnt": 2, "options": {}}],
                    [{"protocol": "ip", "pref": 9, "kind": "u32", "chain": 0}])
        rec = _apply(new_backend(k))
        assert rec.status == S.FAILED and "filter" in rec.notes
        assert k.tc_mutations() == []

    def test_snapshot_failure_refuses(self):
        k = new_kernel()
        k.fail_on("show:qdisc", rc=1, stderr="boom")
        rec = _apply(new_backend(k))
        assert rec.status == S.FAILED and "cannot snapshot" in rec.notes
        assert k.tc_mutations() == []

    def test_non_json_tc_output_refuses(self):
        k = new_kernel()
        orig = k.__call__

        class Bad:
            def __call__(self, argv, t=10.0):
                res = orig(argv, t)
                if "-j" in argv and "qdisc" in argv:
                    res.stdout = "qdisc noqueue 0: root refcnt 2"
                return res
        rec = _apply(new_backend(k, runner=Bad()))
        assert rec.status == S.FAILED and "not JSON" in rec.notes

    def test_rollback_restores_snapshot_exactly(self):
        k = new_kernel()
        before = k.state()
        b = new_backend(k)
        rec = _apply(b)
        assert k.state() != before
        b.rollback(rec)
        assert k.state() == before
        assert rec.status == S.ROLLED_BACK and rec.rollback_verified is True

    def test_states_equal_is_order_insensitive_and_detects_difference(self):
        a = tc_plan.make_state([{"kind": "a", "handle": "1:"}, {"kind": "b", "handle": "2:"}], [])
        b = tc_plan.make_state([{"handle": "2:", "kind": "b"}, {"handle": "1:", "kind": "a"}], [])
        c = tc_plan.make_state([{"kind": "a", "handle": "1:"}], [])
        assert tc_plan.states_equal(a, b)
        assert not tc_plan.states_equal(a, c)


# ----------------------------------------------------------------------------
# 1d  partial failure and idempotency
# ----------------------------------------------------------------------------

class TestPartialFailure:
    @pytest.mark.parametrize(
        "fail_label, expected",
        [
            ("add:root_prio", ["add:root_prio"]),
            ("add:netem", ["add:root_prio", "add:netem", "del:root_prio"]),
            ("add:u32_filter", ["add:root_prio", "add:netem", "add:u32_filter", "del:netem", "del:root_prio"]),
        ],
    )
    def test_failure_after_each_step_undoes_applied_steps(self, fail_label, expected):
        k = new_kernel()
        before = k.state()
        wd = WatchdogFactory()
        b = new_backend(k, wd)
        k.fail_on(fail_label, rc=2, stderr="RTNETLINK answers: injected failure")
        rec = _apply(b)
        assert rec.status == S.FAILED
        assert "RTNETLINK answers: injected failure" in rec.notes      # tc stderr reported
        assert fail_label.split(":")[1] in rec.notes
        assert k.tc_mutation_labels() == expected
        assert k.state() == before                                    # verified restore
        assert rec.rollback_verified is True
        assert wd.created[0].disarmed                                 # nothing left to expire
        # nothing registered as active -> a later apply works
        k.faults.clear()
        rec2 = _apply(b)
        assert rec2.status == S.APPLIED

    def test_undo_failure_during_failed_apply_is_rollback_failed(self):
        k = new_kernel()
        wd = WatchdogFactory()
        tripped = []
        b = new_backend(k, wd, on_rollback_failed=tripped.append)
        k.fail_on("add:u32_filter")
        k.fail_on("del:root_prio", persist=True)
        rec = make_record()
        with pytest.raises(RollbackFailedError):
            b.apply(rec, token_for(rec, NS))
        assert rec.status == S.ROLLBACK_FAILED and rec.rollback_verified is False
        assert tripped, "kill switch callback must fire"
        assert not wd.created[0].disarmed                              # watchdog left armed
        # latched: further applies refused
        rec2 = _apply(b)
        assert rec2.status == S.FAILED and "latched" in rec2.notes

    def test_post_apply_structure_check_failure_undoes(self):
        k = new_kernel()
        before = k.state()
        k.fail_on("add:netem", noop=True)       # rc 0 but netem never installed
        rec = _apply(new_backend(k))
        assert rec.status == S.FAILED and "post-apply structure check" in rec.notes
        assert k.state() == before

    def test_second_apply_same_device_fails_closed(self):
        k = new_kernel()
        b = new_backend(k)
        first = _apply(b)
        mark = k.mark()
        state_after_first = k.state()
        second = _apply(b, dest="10.200.0.9")
        assert first.status == S.APPLIED
        assert second.status == S.FAILED and "second apply fails closed" in second.notes
        assert k.tc_mutations()[3:] == []            # no further mutation after the first 3
        assert [e for e in k.log[mark:] if e["label"].startswith(("add:", "del:"))] == []
        assert k.state() == state_after_first
        # the first rule still rolls back cleanly
        b.rollback(first)
        assert first.status == S.ROLLED_BACK

    def test_second_apply_after_rollback_is_allowed(self):
        k = new_kernel()
        b = new_backend(k)
        r1 = _apply(b)
        b.rollback(r1)
        r2 = _apply(b)
        assert r2.status == S.APPLIED

    def test_second_backend_instance_sees_rift_root_and_refuses(self):
        """A different controller over the same device must not stack rules."""
        k = new_kernel()
        _apply(new_backend(k))
        rec = _apply(new_backend(k), dest="10.200.0.9")
        assert rec.status == S.FAILED and "non-default root qdisc" in rec.notes

    def test_keyboard_interrupt_mid_apply_undoes_and_propagates(self):
        k = new_kernel()
        before = k.state()

        class Interrupt:
            def __init__(self):
                self.n = 0

            def __call__(self, argv, t=10.0):
                if "netem" in argv and "add" in argv:
                    raise KeyboardInterrupt()
                return k(argv, t)

        b = new_backend(k, runner=Interrupt())
        rec = make_record()
        with pytest.raises(KeyboardInterrupt):
            b.apply(rec, token_for(rec, NS))
        assert k.state() == before
        assert rec.status == S.FAILED and rec.rollback_verified is True


# ----------------------------------------------------------------------------
# 1e  rollback verification
# ----------------------------------------------------------------------------

class TestRollbackVerification:
    def test_rollback_retries_after_nonzero_rc_with_exponential_backoff(self):
        k = new_kernel()
        b = new_backend(k, rollback_backoff_s=0.2)
        rec = _apply(b)
        k.fail_on("del:root_prio", times=1)
        b.rollback(rec)
        assert rec.status == S.ROLLED_BACK and rec.rollback_verified is True
        assert "undo rc=2" in rec.notes                                # rc recorded, not ignored
        assert b._test_sleeps == [0.2]

    def test_persistent_failure_is_rollback_failed_trips_kill_switch_and_raises(self):
        k = new_kernel()
        tripped = []
        b = new_backend(k, on_rollback_failed=tripped.append, rollback_retries=3, rollback_backoff_s=0.2)
        rec = _apply(b)
        k.fail_on("del:root_prio", persist=True)
        with pytest.raises(RollbackFailedError):
            b.rollback(rec)
        assert rec.status == S.ROLLBACK_FAILED and rec.rollback_verified is False
        assert rec.status != S.ROLLED_BACK
        assert len(tripped) == 1
        assert k.labels().count("del:root_prio") == 3                  # bounded retries
        assert b._test_sleeps == [0.2, 0.4]                            # bounded exponential backoff

    def test_rc_zero_but_state_unchanged_is_not_rolled_back(self):
        k = new_kernel()
        b = new_backend(k, rollback_retries=2)
        rec = _apply(b)
        k.fail_on("del:root_prio", noop=True, persist=True)           # claims success, does nothing
        with pytest.raises(RollbackFailedError):
            b.rollback(rec)
        assert rec.status == S.ROLLBACK_FAILED

    def test_unreadable_state_after_rollback_is_failure(self):
        k = new_kernel()
        b = new_backend(k, rollback_retries=2)
        rec = _apply(b)
        k.fail_on("show:qdisc", rc=1, stderr="cannot read", persist=True)
        with pytest.raises(RollbackFailedError):
            b.rollback(rec)
        assert rec.status == S.ROLLBACK_FAILED

    def test_watchdog_stays_armed_when_rollback_fails_and_disarms_on_success(self):
        k = new_kernel()
        wd = WatchdogFactory()
        b = new_backend(k, wd, rollback_retries=1)
        rec = _apply(b)
        k.fail_on("del:root_prio", persist=True)
        with pytest.raises(RollbackFailedError):
            b.rollback(rec)
        assert not wd.created[0].disarmed
        k.faults.clear()
        b.rollback(rec)                                                # operator retry
        assert rec.status == S.ROLLED_BACK and wd.created[0].disarmed

    def test_rollback_does_not_delete_a_foreign_root_that_appeared_meanwhile(self):
        k = new_kernel()
        b = new_backend(k, rollback_retries=1)
        rec = _apply(b)
        k.set_state("eth0", [foreign_htb_root()])                      # someone replaced our root
        with pytest.raises(RollbackFailedError):
            b.rollback(rec)
        assert [m for m in k.tc_mutation_labels() if m.startswith("del:")] == []
        assert k.state()["qdisc"] == [foreign_htb_root()]

    def test_rollback_all_rolls_back_every_active_record(self):
        k = new_kernel()
        k.set_state("eth0", k.state()["qdisc"])
        b = new_backend(k)
        rec = _apply(b)
        out = b.rollback_all()
        assert [r.status for r in out] == [S.ROLLED_BACK] and rec.status == S.ROLLED_BACK

    def test_rollback_of_unknown_record_is_noop(self):
        k = new_kernel()
        b = new_backend(k)
        rec = make_record()
        assert b.rollback(rec) is rec
        assert k.tc_mutations() == []


# ----------------------------------------------------------------------------
# 1b  destination validation through the backend
# ----------------------------------------------------------------------------

@pytest.mark.parametrize(
    "dest, why",
    [
        ("", "empty"),
        ("0.0.0.0", "unspecified"),
        ("127.0.0.1", "loopback"),
        (SRC_IP, "own address"),
        ("::1", "not IPv4"),
        ("fd00::5", "not IPv4"),
        ("not-an-ip", "not an IP address"),
        ("10.201.0.5", "outside allow-listed"),
        ("8.8.8.8", "outside allow-listed"),
        ("224.0.0.1", "multicast"),
        ("169.254.1.1", "link-local"),
    ],
)
def test_backend_rejects_bad_destinations(dest, why):
    k = new_kernel()
    rec = make_record(dest=dest)
    rec = new_backend(k).apply(rec, token_for(rec, NS))
    assert rec.status == S.FAILED and "destination rejected" in rec.notes
    assert why in rec.notes
    assert k.tc_mutations() == []


def test_backend_with_no_allowed_subnet_rejects_everything():
    k = new_kernel()
    rec = make_record()
    rec = new_backend(k, allowed_subnets=[]).apply(rec, token_for(rec, NS))
    assert rec.status == S.FAILED and "fail closed" in rec.notes
    assert k.tc_mutations() == []


def test_control_must_differ_from_destination_and_be_present_and_valid():
    k = new_kernel()
    b = new_backend(k)
    same = make_record(control=TARGET_IP)
    assert b.apply(same, token_for(same, NS)).status == S.FAILED
    none = make_record(control="")
    assert b.apply(none, token_for(none, NS)).status == S.FAILED
    bad = make_record(control="0.0.0.0")
    assert b.apply(bad, token_for(bad, NS)).status == S.FAILED
    assert k.tc_mutations() == []


def test_zero_latency_probe_refused_because_unverifiable():
    k = new_kernel()
    rec = _apply(new_backend(k), latency_ms=0.0)
    assert rec.status == S.FAILED and k.tc_mutations() == []


# ----------------------------------------------------------------------------
# host namespace refusal
# ----------------------------------------------------------------------------

class TestNamespaceIsolation:
    @pytest.mark.parametrize("kw", [
        {"container_pid": 1}, {"container_pid": 0},
        {"sandbox_namespace": "host"}, {"sandbox_namespace": "default"},
        {"netns_path": "/proc/1/ns/net"}, {"netns_path": "/proc/self/ns/net"},
    ])
    def test_constructor_refuses_host_targets(self, kw):
        with pytest.raises(ValueError):
            new_backend(new_kernel(), **{"sandbox_namespace": None, **kw})

    def test_no_namespace_at_all_refused(self):
        b = new_backend(new_kernel(), sandbox_namespace=None, namespace_label="x")
        with pytest.raises(ValueError):
            b._wrap_ns(["tc"])

    def test_target_netns_with_host_inode_is_refused_at_apply(self):
        k = new_kernel()

        def runner(argv, t=10.0):
            res = k(argv, t)
            if argv[0] == "stat":
                res.stdout = HOST_INODE + "\n"
            return res

        rec = make_record()
        b = new_backend(k, runner=runner)
        with pytest.raises(ValueError, match="Host network namespace"):
            b.apply(rec, token_for(rec, NS, backend=b))
        assert k.tc_mutations() == []


# ----------------------------------------------------------------------------
# token enforcement at the backend
# ----------------------------------------------------------------------------

class TestTokenEnforcement:
    def _expect_refused(self, b, k, rec, tok):
        with pytest.raises(AuthorizationError):
            b.apply(rec, tok)
        assert k.log == [] or k.tc_mutations() == []
        assert k.tc_mutations() == []

    def test_no_token(self):
        k = new_kernel()
        self._expect_refused(new_backend(k), k, make_record(), None)

    def test_forged_token_signature(self):
        k = new_kernel()
        rec = make_record()
        good = token_for(rec, NS)
        forged = AuthorizationToken(**{**good.__dict__, "signature": "0" * 64})
        self._expect_refused(new_backend(k), k, rec, forged)

    def test_tampered_token_fields(self):
        k = new_kernel()
        rec = make_record()
        good = token_for(rec, NS)
        tampered = AuthorizationToken(**{**good.__dict__, "latency_ms": 1.0})
        self._expect_refused(new_backend(k), k, rec, tampered)

    def test_token_for_other_record(self):
        k = new_kernel()
        a, c = make_record(), make_record(dest="10.200.0.8")
        self._expect_refused(new_backend(k), k, c, token_for(a, NS))

    def test_token_for_other_namespace(self):
        k = new_kernel()
        rec = make_record()
        self._expect_refused(new_backend(k), k, rec, token_for(rec, "rift-eval-other"))

    def test_expired_token(self):
        k = new_kernel()
        rec = make_record()
        tok = token_for(rec, NS, validity_s=1.0, now=1000.0)
        self._expect_refused(new_backend(k), k, rec, tok)

    def test_reused_token(self):
        k = new_kernel()
        b = new_backend(k)
        rec = make_record()
        tok = token_for(rec, NS)
        b.apply(rec, tok)
        b.rollback(rec)
        n = len(k.tc_mutations())
        with pytest.raises(AuthorizationError, match="already used"):
            b.apply(rec, tok)
        assert len(k.tc_mutations()) == n

    def test_token_cannot_be_minted_from_denied_assessment(self):
        from src.rift.intervention.authorization import mint_token
        with pytest.raises(AuthorizationError):
            mint_token(denied_assessment(), make_record(), "lc", NS, 60.0, netns_id="1", budget_id="b")
        with pytest.raises(AuthorizationError):
            mint_token(None, make_record(), "lc", NS, 60.0, netns_id="1", budget_id="b")

    def test_dry_run_backend_also_requires_token(self):
        from src.rift.intervention.backends.dry_run import DryRunBackend
        with pytest.raises(AuthorizationError):
            DryRunBackend().apply(make_record(), None)


class TestTokenBindingP1b:
    """H3: token bound to (netns id, device, destination, latency, TTL, budget id), HMAC, single use, expiry."""

    def _refused(self, k, b, rec, tok, match):
        with pytest.raises(AuthorizationError, match=match):
            b.apply(rec, tok)
        assert k.tc_mutations() == []
        assert not any(e["label"].startswith(("show:", "add:", "del:")) for e in k.log), \
            "no tc command may run before the token is verified"

    def test_wrong_destination(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b)
        rec.destination_ip = "10.200.0.9"                      # record changed after authorisation
        self._refused(k, b, rec, tok, "destination_ip mismatch")

    def test_wrong_device(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b)
        rec.interface = "eth1"
        self._refused(k, b, rec, tok, "interface mismatch")

    def test_wrong_latency(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b)
        rec.latency_ms = 500.0
        self._refused(k, b, rec, tok, "latency_ms mismatch")

    def test_wrong_ttl(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b, max_lifetime_s=30.0)
        rec.ttl_s = 3600.0                                     # attempt to extend the rule lifetime
        self._refused(k, b, rec, tok, "max_lifetime_s mismatch")

    def test_wrong_budget_id(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b, budget_id="inc-1")
        rec.budget_id = "inc-2"
        self._refused(k, b, rec, tok, "budget_id mismatch")

    def test_wrong_netns_identifier(self):
        """Token minted for another namespace inode is refused although the label matches."""
        k = new_kernel(); b = new_backend(k)
        rec = make_record()
        tok = token_for(rec, NS, backend=b)
        other = AuthorizationToken(**{**tok.__dict__, "netns_id": "999"})   # tampered => signature fails
        self._refused(k, b, rec, other, "signature invalid")
        # correctly signed for a different inode (mint with a different netns id)
        from src.rift.intervention.authorization import mint_token
        rec2 = make_record()
        rec2.budget_id, rec2.ttl_s = "b", 60.0
        tok2 = mint_token(approved_assessment(), rec2, "lc", NS, 60.0, netns_id="999", budget_id="b")
        self._refused(k, b, rec2, tok2, "netns_id mismatch")

    def test_failed_verification_does_not_consume_token(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b)
        rec.ttl_s = 1.0
        with pytest.raises(AuthorizationError):
            b.apply(rec, tok)
        rec.ttl_s = tok.max_lifetime_s
        b.apply(rec, tok)
        assert rec.status == S.APPLIED

    def test_replay_is_refused_before_any_tc_command(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b)
        b.apply(rec, tok); b.rollback(rec)
        mark = k.mark()
        with pytest.raises(AuthorizationError, match="already used"):
            b.apply(rec, tok)
        assert not any(e["label"].startswith(("show:", "add:", "del:")) for e in k.log[mark:])

    def test_expired_token_refused_before_any_tc_command(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b, validity_s=1.0, now=1000.0)
        self._refused(k, b, rec, tok, "expired")

    def test_tampered_signature_and_fields(self):
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b)
        for field, val in (("budget_id", "x"), ("max_lifetime_s", 1e9), ("issuer_pid", 1), ("netns_id", "1"),
                           ("interface", "eth9"), ("expires_at", tok.expires_at + 1e6)):
            bad = AuthorizationToken(**{**tok.__dict__, field: val})
            self._refused(k, b, rec, bad, "signature invalid")

    def test_token_minted_by_another_process_is_refused(self):
        import json, subprocess, sys, os
        k = new_kernel(); b = new_backend(k)
        rec = make_record()
        rec.budget_id, rec.ttl_s = "inc-test", 60.0
        code = (
            "import json,sys;sys.path.insert(0,%r);"
            "from tests.support.tokens import make_record, approved_assessment;"
            "from src.rift.intervention.authorization import mint_token;"
            "r=make_record();r.record_id=%r;r.budget_id='inc-test';r.ttl_s=60.0;"
            "t=mint_token(approved_assessment(),r,'lc',%r,60.0,netns_id=%r,budget_id='inc-test');"
            "print(json.dumps(t.__dict__))"
        ) % (os.getcwd(), rec.record_id, NS, b.netns_identifier())
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
        foreign = AuthorizationToken(**json.loads(out))
        assert foreign.issuer_pid != os.getpid()
        self._refused(k, b, rec, foreign, "signature invalid")     # different per-process HMAC key

    def test_correctly_signed_token_with_foreign_pid_is_refused(self):
        """Simulates a forked child that inherited the key: pid binding still refuses."""
        import src.rift.intervention.authorization as A
        k = new_kernel(); b = new_backend(k)
        rec = make_record(); tok = token_for(rec, NS, backend=b)
        f = {x: getattr(tok, x) for x in tok.__dataclass_fields__ if x != "signature"}
        f["issuer_pid"] = f["issuer_pid"] + 1
        forged = AuthorizationToken(signature=A._sign(f), **f)
        self._refused(k, b, rec, forged, "another process")


# ----------------------------------------------------------------------------
# 1g  measured verification
# ----------------------------------------------------------------------------

class TestMeasuredVerification:
    def test_target_vs_control_measured_pass(self):
        k = new_kernel()
        b = new_backend(k)
        rec = b.verify(_apply(b))
        assert rec.status == S.VERIFIED
        m = rec.measurement
        assert abs(m["added_target_ms"] - 100.0) <= 20.0
        assert abs(m["delta_control_ms"]) <= 5.0
        assert rec.precision_check_pass is True and rec.isolation_verified is True
        assert set(m["samples"]) == {"target_pre", "target_post", "control_pre", "control_post"}

    def test_ineffective_rule_fails_verification(self):
        k = new_kernel()
        b = new_backend(k)
        k.fail_on("add:u32_filter", noop=True)         # filter never installed: nothing delayed
        rec = b.verify(_apply(b))
        assert rec.status == S.CONFOUNDED and rec.precision_check_pass is False

    def test_control_destination_delay_fails_isolation(self):
        k = new_kernel()
        b = new_backend(k)
        rec = _apply(b)
        k._s["cfg"]["base_rtt_ms"][CONTROL_IP] += 40.0   # control also became slower
        rec = b.verify(rec)
        assert rec.status == S.CONFOUNDED and rec.isolation_verified is False
        assert "control destination delta" in rec.notes

    def test_wrong_magnitude_fails(self):
        k = new_kernel()
        b = new_backend(k)
        rec = _apply(b)
        k._s["devs"]["eth0"]["qdisc"][-1]["options"]["delay"]["delay"] = 0.03   # 30 ms, not 100 ms
        rec = b.verify(rec)
        assert rec.status == S.CONFOUNDED and rec.precision_check_pass is False

    def test_unmeasurable_is_failure_never_pass(self):
        k = new_kernel()
        b = new_backend(k)
        rec = _apply(b)
        k._s["cfg"]["unreachable"].append(TARGET_IP)
        rec = b.verify(rec)
        assert rec.status == S.CONFOUNDED and rec.precision_check_pass is False

    def test_baseline_unreachable_refuses_before_any_mutation(self):
        k = new_kernel(base_rtt_ms={CONTROL_IP: 1.0})      # target never answers
        rec = _apply(new_backend(k))
        assert rec.status == S.FAILED and "baseline RTT measurement failed" in rec.notes
        assert k.tc_mutations() == []

    # ---- P1b/H4: ICMP and TCP-connect must both measure the delay and agree ----

    def test_icmp_and_tcp_agree_verified_and_both_recorded(self):
        k = new_kernel(); b = new_backend(k)
        rec = b.verify(_apply(b))
        assert rec.status == S.VERIFIED
        assert rec.measurement["dual"]["passed"] is True
        assert abs(rec.measurement["tcp"]["added_target_ms"] - 100.0) <= 20.0
        assert any(e["label"] == "tcp" for e in k.log) and any(e["label"] == "ping" for e in k.log)

    def test_icmp_blocked_after_apply_is_failure(self):
        k = new_kernel(); b = new_backend(k)
        rec = _apply(b)
        k._s["cfg"]["unreachable"] += [TARGET_IP, CONTROL_IP]          # ICMP dropped, TCP still answers
        rec = b.verify(rec)
        assert rec.status == S.CONFOUNDED and rec.precision_check_pass is False
        assert "ICMP measurement unavailable" in rec.notes

    def test_tcp_blocked_after_apply_is_failure(self):
        k = new_kernel(); b = new_backend(k)
        rec = _apply(b)
        k._s["cfg"]["tcp_unreachable"] = [TARGET_IP, CONTROL_IP]       # ICMP answers, TCP filtered
        rec = b.verify(rec)
        assert rec.status == S.CONFOUNDED and rec.precision_check_pass is False
        assert "TCP measurement unavailable" in rec.notes

    def test_methods_disagree_is_failure(self):
        k = new_kernel(); b = new_backend(k)
        rec = _apply(b)
        k._s["cfg"]["tcp_bias_ms"] = {TARGET_IP: -35.0}                # TCP sees only ~65 ms, ICMP ~100 ms
        rec = b.verify(rec)
        assert rec.status == S.CONFOUNDED
        assert "disagree" in rec.notes or "TCP verdict failed" in rec.notes

    def test_tcp_blocked_at_baseline_refuses_before_any_mutation(self):
        k = new_kernel(); k._s["cfg"]["tcp_unreachable"] = [TARGET_IP]
        rec = _apply(new_backend(k))
        assert rec.status == S.FAILED and "baseline RTT measurement failed" in rec.notes
        assert k.tc_mutations() == []

    def test_backend_without_tcp_port_refuses_to_apply(self):
        k = new_kernel(); b = new_backend(k, tcp_port=None)
        rec = _apply(b)
        assert rec.status == S.FAILED and "tcp_port is required" in rec.notes
        assert k.tc_mutations() == []

    def test_verify_without_apply_does_not_pass(self):
        k = new_kernel()
        rec = new_backend(k).verify(make_record())
        assert rec.status != S.VERIFIED and rec.precision_check_pass is None
