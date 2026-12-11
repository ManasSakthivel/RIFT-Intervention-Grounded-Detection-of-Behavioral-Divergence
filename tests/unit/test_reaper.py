"""Preflight / reaper: only rift-signature rules in rift-eval-* namespaces are touched."""
from __future__ import annotations

import copy
import json

import pytest

from src.rift.intervention import reaper
from src.rift.intervention.command_runner import CommandResult
from src.rift.intervention.reaper import find_rift_rules, preflight, reap
from src.rift.intervention.tc_plan import build_apply_steps
from tests.support.fake_tc import FakeKernel, default_root, foreign_htb_root


class Router:
    """Multi-namespace CommandRunner: one FakeKernel per namespace."""

    def __init__(self, kernels, extra_ns=()):
        self.kernels = kernels
        self.extra_ns = list(extra_ns)
        self.calls = []

    def __call__(self, argv, timeout_s=10.0):
        argv = list(argv)
        self.calls.append(argv)
        if argv == ["ip", "netns", "list"]:
            names = list(self.kernels) + self.extra_ns
            return CommandResult(0, "".join(f"{n} (id: {i})\n" for i, n in enumerate(names)))
        if argv[:3] == ["ip", "netns", "exec"] and argv[3] in self.kernels:
            return self.kernels[argv[3]](argv, timeout_s)
        return CommandResult(1, "", f"router: unexpected {argv}")

    def mutations(self, ns):
        return self.kernels[ns].tc_mutations()


def apply_rift(kernel, ns="x", dev="eth0", ip="10.0.0.2"):
    for s in build_apply_steps(dev, ip, 100.0, 5.0, 0.0):
        r = kernel(["ip", "netns", "exec", ns] + list(s.argv))
        assert r.returncode == 0, r.stderr


def kernels(*names, **kw):
    return {n: FakeKernel(**kw) for n in names}


def test_preflight_clean_with_default_state():
    r = Router(kernels("rift-eval-a", "rift-eval-b"))
    rep = preflight(r)
    assert rep.clean and rep.exit_code == 0 and rep.dirty_devices == []
    assert [f.device for f in rep.findings] == ["eth0", "eth0"]      # lo skipped


def test_preflight_dirty_with_rift_rules():
    ks = kernels("rift-eval-a")
    apply_rift(ks["rift-eval-a"], "rift-eval-a")
    rep = preflight(Router(ks))
    assert not rep.clean and rep.exit_code == 1
    assert rep.dirty_devices == ["rift-eval-a/eth0"]
    f = rep.findings[0]
    assert f.rift_root and len(f.rift_netem) == 1 and len(f.rift_filters) == 2
    assert f.foreign == []


def test_preflight_foreign_is_informational_only():
    ks = kernels("rift-eval-a", initial_qdisc=[foreign_htb_root()])
    r = Router(ks)
    rep = preflight(r)
    assert rep.clean and rep.exit_code == 0
    assert rep.foreign_devices == ["rift-eval-a/eth0"]
    assert r.mutations("rift-eval-a") == []


def test_only_rift_eval_namespaces_are_inspected():
    ks = kernels("rift-eval-a", "prod", "rift-evalx", "rift-eval-")
    apply_rift(ks["prod"], "prod")
    r = Router(ks, extra_ns=["default"])
    rep = preflight(r)
    assert rep.clean                                   # dirty 'prod' is out of scope
    touched = {c[3] for c in r.calls if c[:3] == ["ip", "netns", "exec"]}
    assert touched == {"rift-eval-a"}
    assert set(rep.ignored_namespaces) >= {"prod", "rift-evalx", "rift-eval-", "default"}
    # find_rift_rules itself also refuses to look outside the prefix
    r2 = Router(ks)
    assert find_rift_rules(["prod"], r2) == [] and r2.calls == []


def test_reap_never_runs_in_foreign_namespace():
    ks = kernels("rift-eval-a", "prod")
    apply_rift(ks["rift-eval-a"], "rift-eval-a")
    apply_rift(ks["prod"], "prod")
    prod_before = copy.deepcopy(ks["prod"].state())
    r = Router(ks)
    res = reap(r)
    assert res.ok and res.reaped == ["rift-eval-a/eth0"]
    assert ks["prod"].state() == prod_before
    assert ks["prod"].tc_mutation_labels() == ["add:root_prio", "add:netem", "add:u32_filter"]
    assert all(c[3] != "prod" for c in r.calls if c[:3] == ["ip", "netns", "exec"])


def test_reap_restores_pre_rift_snapshot():
    ks = kernels("rift-eval-a")
    k = ks["rift-eval-a"]
    pre = k.state()
    apply_rift(k, "rift-eval-a")
    assert k.state() != pre
    res = reap(Router(ks))
    assert res.ok and res.exit_code == 0 and res.after.clean
    assert k.state() == pre                            # equality with pre-rift snapshot
    assert k.tc_mutation_labels()[-1] == "del:root_prio"


def test_reap_removes_rift_but_leaves_other_devices_untouched():
    k = FakeKernel(devices=("eth0", "eth1"))
    k.set_state("eth1", [foreign_htb_root()])
    apply_rift(k, "rift-eval-a", dev="eth0")
    eth1 = k.state("eth1")
    res = reap(Router({"rift-eval-a": k}))
    assert res.ok and k.state("eth1") == eth1
    assert k.state("eth0")["qdisc"] == [default_root()]
    dels = [m for m in k.tc_mutations() if m[1:3] == ["qdisc", "del"]]
    assert dels == [["tc", "qdisc", "del", "dev", "eth0", "root", "handle", "1:"]]


@pytest.mark.parametrize("opts", [
    {"bands": 3, "priomap": [0] * 16, "multiqueue": False},           # same kind/handle, other priomap
    {"bands": 4, "priomap": [2] * 16, "multiqueue": False},           # other band count
    {"bands": 3, "priomap": [2] * 15 + [1], "multiqueue": False},     # almost-signature
])
def test_reap_refuses_foreign_root_with_same_kind_and_handle(opts):
    foreign = {"kind": "prio", "handle": "1:", "root": True, "refcnt": 2, "options": opts}
    ks = kernels("rift-eval-a", initial_qdisc=[foreign])
    k = ks["rift-eval-a"]
    before = k.state()
    assert preflight(Router(ks)).clean                 # not a rift rule -> not dirty
    res = reap(Router(ks))
    assert k.tc_mutations() == []                      # never issued a delete
    assert k.state() == before
    assert not preflight(Router(ks)).findings[0].rift_root
    assert res.reaped == [] and res.ok                 # nothing of RIFT's to remove


def test_reap_refuses_when_foreign_objects_hang_under_rift_root():
    ks = kernels("rift-eval-a")
    k = ks["rift-eval-a"]
    apply_rift(k, "rift-eval-a")
    st = k.state()
    st["qdisc"].append({"kind": "tbf", "handle": "30:", "parent": "1:3", "refcnt": 1, "options": {}})
    k.set_state("eth0", st["qdisc"], st["filter"])
    n_mut = len(k.tc_mutations())
    res = reap(Router(ks))
    assert not res.ok and "rift-eval-a/eth0" in res.refused
    assert len(k.tc_mutations()) == n_mut              # no delete issued


def test_reap_fails_closed_when_delete_is_ineffective():
    ks = kernels("rift-eval-a")
    k = ks["rift-eval-a"]
    apply_rift(k, "rift-eval-a")
    k.fail_on("del:root_prio", noop=True)              # rc 0 but state unchanged
    res = reap(Router(ks))
    assert not res.ok and res.exit_code == 1 and not res.after.clean


def test_reap_reports_delete_failure():
    ks = kernels("rift-eval-a")
    apply_rift(ks["rift-eval-a"], "rift-eval-a")
    ks["rift-eval-a"].fail_on("del:root_prio")
    res = reap(Router(ks))
    assert not res.ok and any("root-qdisc removal failed" in e for e in res.errors)


def test_unreadable_state_is_dirty():
    ks = kernels("rift-eval-a")
    ks["rift-eval-a"].fail_on("show:qdisc", persist=True)
    rep = preflight(Router(ks))
    assert not rep.clean and rep.errors


def test_netns_list_failure_is_dirty():
    rep = preflight(lambda argv, t=10.0: CommandResult(1, "", "boom"))
    assert not rep.clean and rep.errors


def test_cli_prefix_locked_and_exit_codes(capsys):
    ks = kernels("rift-eval-a")
    assert reaper.preflight_main(["--namespace-prefix", "prod-"], runner=Router(ks)) == 1
    assert reaper.reap_main(["--namespace-prefix", ""], runner=Router(ks)) == 1
    assert "refused" in capsys.readouterr().err
    assert reaper.preflight_main([], runner=Router(ks)) == 0
    apply_rift(ks["rift-eval-a"], "rift-eval-a")
    assert reaper.preflight_main(["--json"], runner=Router(ks)) == 1
    out = capsys.readouterr().out
    assert json.loads(out[out.index("{"):])["clean"] is False
    assert reaper.reap_main([], runner=Router(ks)) == 0
    assert reaper.preflight_main([], runner=Router(ks)) == 0


def test_cli_non_linux_default_runner_fails_closed(monkeypatch, capsys):
    monkeypatch.setattr("sys.platform", "darwin")
    assert reaper.preflight_main([]) == 1
    assert "Linux" in capsys.readouterr().err
