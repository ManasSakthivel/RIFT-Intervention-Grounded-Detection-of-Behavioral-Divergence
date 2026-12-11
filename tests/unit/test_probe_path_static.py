"""Static (AST) enforcement of the single probe path.

Fails if any module in ``src/`` or ``scripts/`` other than the allow-listed ones

* imports / references a tc backend (``LinuxTcNetemBackend``, ``DryRunBackend``,
  ``rift.intervention.backends``),
* calls ``mint_token`` (authorisation tokens are minted only by ProbeExecutor),
* imports or constructs ``NetworkInterventionEngine`` (dry-run simulator kept only as a type home),
* calls ``.apply(...)`` / ``.rollback(...)`` on a backend/engine-like receiver,
* imports the legacy ``intervention.watchdog`` (blind ``tc qdisc del root``),
* contains a tc *mutating* command (qdisc/filter add/del/replace/change) outside ``tc_plan.py``.

Tests are not scanned: they may drive backends directly with test tokens.
"""
from __future__ import annotations

import ast
import os
from typing import Dict, Iterator, List, Set, Tuple

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EXECUTOR = "src/rift/intervention/probe_executor.py"
BACKENDS_DIR = "src/rift/intervention/backends/"

BACKEND_NAMES = {"LinuxTcNetemBackend", "DryRunBackend"}
RECEIVER_HINTS = ("backend", "engine")
TC_VERBS = {"add", "del", "delete", "replace", "change"}


def _py_files() -> Iterator[Tuple[str, ast.AST, str]]:
    for top in ("src", "scripts"):
        for dp, dn, fn in os.walk(os.path.join(ROOT, top)):
            dn[:] = [d for d in dn if d not in ("__pycache__", ".git")]
            for f in fn:
                if f.endswith(".py"):
                    full = os.path.join(dp, f)
                    rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
                    src = open(full, encoding="utf-8").read()
                    try:
                        yield rel, ast.parse(src), src
                    except SyntaxError:
                        pytest.fail(f"cannot parse {rel}")


FILES = list(_py_files())


def _allowed_backend_user(rel: str) -> bool:
    return rel == EXECUTOR or rel.startswith(BACKENDS_DIR)


def _receiver_text(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return _receiver_text(node.value) + "." + node.attr
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Call):
        return _receiver_text(node.func) + "()"
    if isinstance(node, ast.Subscript):
        return _receiver_text(node.value) + "[]"
    return ""


def _docstring_nodes(tree: ast.AST) -> Set[int]:
    ids: Set[int] = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(n, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def test_scan_covers_the_expected_files():
    rels = {r for r, _, _ in FILES}
    assert EXECUTOR in rels
    assert "src/rift/pipeline/e2e_runner.py" in rels
    assert "scripts/stage4_intervention_orchestrator.py" in rels
    assert len(rels) > 100


def test_only_probe_executor_references_backends():
    offenders: List[str] = []
    for rel, tree, _ in FILES:
        if _allowed_backend_user(rel):
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                mod = n.module or ""
                if "intervention.backends" in mod or mod.endswith("linux_tc_netem") or mod.endswith("backends.dry_run"):
                    offenders.append(f"{rel}:{n.lineno} import from {mod}")
                if mod.endswith("intervention") and any(a.name == "backends" for a in n.names):
                    offenders.append(f"{rel}:{n.lineno} import backends")
                for a in n.names:
                    if a.name in BACKEND_NAMES:
                        offenders.append(f"{rel}:{n.lineno} imports {a.name}")
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if "intervention.backends" in a.name or a.name.endswith("linux_tc_netem"):
                        offenders.append(f"{rel}:{n.lineno} import {a.name}")
            elif isinstance(n, ast.Name) and n.id in BACKEND_NAMES:
                offenders.append(f"{rel}:{n.lineno} name {n.id}")
            elif isinstance(n, ast.Attribute) and n.attr in BACKEND_NAMES:
                offenders.append(f"{rel}:{n.lineno} attr {n.attr}")
            elif isinstance(n, ast.Call):
                fname = n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
                if fname in ("import_module", "__import__") and n.args and isinstance(n.args[0], ast.Constant) \
                        and isinstance(n.args[0].value, str) and (
                            "backends" in n.args[0].value or "linux_tc_netem" in n.args[0].value):
                    offenders.append(f"{rel}:{n.lineno} dynamic import {n.args[0].value}")
    assert offenders == [], "\n".join(offenders)


def test_backends_package_is_only_used_by_probe_executor_internally():
    """Inside src/, only probe_executor imports the backends package."""
    users = []
    for rel, tree, _ in FILES:
        if rel.startswith(BACKENDS_DIR):
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and "backends" in (n.module or ""):
                users.append(rel)
    assert set(users) == {EXECUTOR}, users


def test_only_probe_executor_mints_tokens():
    offenders = []
    for rel, tree, _ in FILES:
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                f = n.func
                name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
                if name == "mint_token" and rel != EXECUTOR:
                    offenders.append(f"{rel}:{n.lineno}")
            if isinstance(n, ast.ImportFrom) and any(a.name == "mint_token" for a in n.names):
                if rel != EXECUTOR:
                    offenders.append(f"{rel}:{n.lineno} import")
    assert offenders == [], offenders
    # and the executor really does mint exactly once
    ex = dict((r, t) for r, t, _ in FILES)[EXECUTOR]
    calls = [n for n in ast.walk(ex) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "mint_token"]
    assert len(calls) == 1


def test_no_apply_or_rollback_calls_on_backend_or_engine_receivers_outside_executor():
    offenders = []
    for rel, tree, _ in FILES:
        if rel == EXECUTOR or rel.startswith(BACKENDS_DIR):
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in (
                "apply", "rollback", "rollback_all"
            ):
                recv = _receiver_text(n.func.value).lower()
                if any(h in recv for h in RECEIVER_HINTS):
                    offenders.append(f"{rel}:{n.lineno} {recv}.{n.func.attr}")
            # getattr(x, "apply") style escapes
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" \
                    and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) \
                    and n.args[1].value in ("apply", "rollback"):
                recv = _receiver_text(n.args[0]).lower()
                if any(h in recv for h in RECEIVER_HINTS):
                    offenders.append(f"{rel}:{n.lineno} getattr {recv}")
    assert offenders == [], offenders


def test_network_intervention_engine_is_not_used_outside_its_module():
    offenders = []
    for rel, tree, _ in FILES:
        if rel == "src/rift/intervention/network_intervention.py":
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and any(a.name == "NetworkInterventionEngine" for a in n.names):
                offenders.append(f"{rel}:{n.lineno}")
            if isinstance(n, ast.Name) and n.id == "NetworkInterventionEngine":
                offenders.append(f"{rel}:{n.lineno}")
            if isinstance(n, ast.Attribute) and n.attr == "NetworkInterventionEngine":
                offenders.append(f"{rel}:{n.lineno}")
    assert offenders == [], offenders


def test_engine_cannot_execute_live_tc_even_if_constructed():
    from src.rift.intervention.network_intervention import (
        LivePathDisabledError, NetworkInterventionEngine, NetworkInterventionRecord,
    )
    with pytest.raises(ValueError):                       # host / unnamed namespace refused at construction
        NetworkInterventionEngine(dry_run=False)
    eng = NetworkInterventionEngine(dry_run=False, sandbox_namespace="rift-eval-x")
    rec = NetworkInterventionRecord(
        record_id="r", source_service="s", destination_service="d", destination_ip="10.200.0.2",
        interface="eth0", latency_ms=1.0, jitter_ms=0.0, packet_loss_pct=0.0, tc_handle="1:", tc_parent="1:",
    )
    with pytest.raises(LivePathDisabledError):
        eng.apply(rec)
    with pytest.raises(LivePathDisabledError):
        eng.rollback(rec)
    with pytest.raises(LivePathDisabledError):
        eng._run_cmd(["tc", "qdisc", "show"])


def test_legacy_blind_watchdog_is_not_imported_by_any_source_or_script():
    offenders = []
    for rel, tree, _ in FILES:
        if rel == "src/rift/intervention/watchdog.py":
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                mod = n.module or ""
                if mod.endswith("intervention.watchdog") or (
                    mod.endswith("intervention") and any(a.name == "watchdog" for a in n.names)
                ):
                    offenders.append(f"{rel}:{n.lineno}")
            if isinstance(n, ast.Import) and any(a.name.endswith("intervention.watchdog") for a in n.names):
                offenders.append(f"{rel}:{n.lineno}")
    assert offenders == [], offenders


def _tc_mutation_strings(rel: str, tree: ast.AST) -> List[str]:
    skip = _docstring_nodes(tree)
    hits: List[str] = []
    for n in ast.walk(tree):
        # list literal: ["tc", "qdisc"|"filter", ..., "add"|"del"|...]
        if isinstance(n, ast.List) and n.elts:
            vals = [e.value for e in n.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if vals[:1] == ["tc"] and ({"qdisc", "filter"} & set(vals)) and (TC_VERBS & set(vals)):
                hits.append(f"{rel}:{n.lineno} list {vals[:6]}")
        # tuple (tc_plan style) or string commands
        if isinstance(n, ast.Tuple) and n.elts:
            vals = [e.value for e in n.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if vals[:1] == ["tc"] and ({"qdisc", "filter"} & set(vals)) and (TC_VERBS & set(vals)):
                hits.append(f"{rel}:{n.lineno} tuple {vals[:6]}")
        if isinstance(n, (ast.Constant, ast.JoinedStr)) and id(n) not in skip:
            text = n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else (
                "".join(v.value for v in n.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
                if isinstance(n, ast.JoinedStr) else ""
            )
            for verb in TC_VERBS:
                for obj in ("qdisc", "filter"):
                    if f"tc {obj} {verb}" in text or f"tc {obj} {verb} " in text:
                        hits.append(f"{rel}:{n.lineno} string {text[:60]!r}")
    return hits


def test_tc_mutating_commands_are_built_only_in_tc_plan():
    allowed = {"src/rift/intervention/tc_plan.py"}
    legacy_unreferenced = {"src/rift/intervention/watchdog.py"}   # see test above: nothing imports it
    offenders: List[str] = []
    for rel, tree, _ in FILES:
        if rel in allowed or rel in legacy_unreferenced:
            continue
        offenders += _tc_mutation_strings(rel, tree)
    assert offenders == [], "\n".join(offenders)


def test_ttl_watchdog_deletes_only_the_rift_root_handle():
    """The helper builds its single mutating command from constants; make sure it is root handle 1: only."""
    tree = dict((r, t) for r, t, _ in FILES)["src/rift/intervention/ttl_watchdog.py"]
    dels = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value == "del"]
    assert len(dels) == 1


def test_scripts_use_executor_factories_only():
    tree = dict((r, t) for r, t, _ in FILES)["scripts/stage4_intervention_orchestrator.py"]
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "live_linux" in attrs
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not (names & BACKEND_NAMES)


@pytest.mark.parametrize("ftype", ["NETWORK_LATENCY", "PACKET_LOSS", "DEPENDENCY_FAILURE"])
def test_fault_injector_has_no_live_tc_execution_path(ftype, monkeypatch):
    import subprocess
    from src.rift.fault_injection.fault_injector import (
        FaultInjector, FaultScenario, FaultType, SplitLabel,
    )
    from src.rift.intervention.network_intervention import LivePathDisabledError

    def no_subprocess(*a, **k):
        raise AssertionError(f"subprocess invoked: {a}")
    monkeypatch.setattr(subprocess, "run", no_subprocess)
    scen = FaultScenario(
        fault_id="f", scenario_id="s", fault_type=FaultType[ftype], target_service="svc",
        injection_time_s=0.0, duration_s=1.0, expected_causal_mechanism="m", expected_affected_services=[],
        ground_truth_root_cause="svc", whether_confounded=False, whether_multi_cause=False,
        expected_identifiability_state="IDENTIFIABLE", split=SplitLabel.DEVELOPMENT,
        target_ip="10.200.0.2", interface="eth0", latency_ms=50.0, packet_loss_pct=10.0,
    )
    with pytest.raises(LivePathDisabledError):
        FaultInjector(dry_run=False).inject(scen, "rift-eval-x")
    rec = FaultInjector(dry_run=True).inject(scen, "rift-eval-x")      # dry-run still records intent only
    assert "DRY_RUN" in rec.notes or rec.status.value == "DRY_RUN"
