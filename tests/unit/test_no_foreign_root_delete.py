"""Static verification that no unverified tc root-qdisc deletion exists (H2).

Asserts:
1. The legacy blind watchdog module `src/rift/intervention/watchdog.py` and its
   test `tests/unit/test_watchdog_remediation.py` are completely removed.
2. No module under `src/`, `scripts/`, or `harness/` contains a tc root-qdisc delete
   command (`qdisc del ... root` or argv containing 'qdisc', 'del'/'delete', 'root')
   except the signature-verified modules:
     - src/rift/intervention/tc_plan.py
     - src/rift/intervention/ttl_watchdog.py
     - src/rift/intervention/backends/linux_tc_netem.py
     - src/rift/intervention/reaper.py (stream C)
"""
from __future__ import annotations

import ast
import os
import re
from typing import Iterator, List, Set, Tuple

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

ALLOWED_MODULES: Set[str] = {
    "src/rift/intervention/tc_plan.py",
    "src/rift/intervention/ttl_watchdog.py",
    "src/rift/intervention/backends/linux_tc_netem.py",
    "src/rift/intervention/reaper.py",
}

ROOT_DEL_PATTERN = re.compile(r"qdisc\s+(?:del|delete)\b.*?\broot\b", re.IGNORECASE)


def _py_files() -> Iterator[Tuple[str, ast.AST, str]]:
    for top in ("src", "scripts", "harness"):
        top_dir = os.path.join(ROOT, top)
        if not os.path.exists(top_dir):
            continue
        for dp, dn, fn in os.walk(top_dir):
            dn[:] = [d for d in dn if d not in ("__pycache__", ".git")]
            for f in fn:
                if f.endswith(".py"):
                    full = os.path.join(dp, f)
                    rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
                    with open(full, encoding="utf-8") as fh:
                        src = fh.read()
                    try:
                        yield rel, ast.parse(src), src
                    except SyntaxError:
                        pytest.fail(f"cannot parse {rel}")


def test_legacy_watchdog_files_are_deleted():
    """Legacy blind watchdog files must not exist."""
    legacy_watchdog = os.path.join(ROOT, "src/rift/intervention/watchdog.py")
    legacy_test = os.path.join(ROOT, "tests/unit/test_watchdog_remediation.py")
    assert not os.path.exists(legacy_watchdog), f"Legacy file must be removed: {legacy_watchdog}"
    assert not os.path.exists(legacy_test), f"Legacy test must be removed: {legacy_test}"


def _find_root_delete_violations(rel: str, tree: ast.AST) -> List[str]:
    violations: List[str] = []
    for node in ast.walk(tree):
        # 1. Check list / tuple literals for argv commands: ['tc', 'qdisc', ..., 'del', ..., 'root']
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            vals = [
                e.value for e in node.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            ]
            vals_lower = [v.lower() for v in vals]
            if "qdisc" in vals_lower and ("del" in vals_lower or "delete" in vals_lower) and "root" in vals_lower:
                violations.append(f"{rel}:{node.lineno} argv {vals}")

        # 2. Check string literals and formatted strings
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if ROOT_DEL_PATTERN.search(node.value):
                violations.append(f"{rel}:{node.lineno} str {node.value!r}")
        elif isinstance(node, ast.JoinedStr):
            # Check joined string templates
            text_parts = [
                v.value for v in node.values
                if isinstance(v, ast.Constant) and isinstance(v.value, str)
            ]
            combined = " ".join(text_parts)
            if ROOT_DEL_PATTERN.search(combined):
                violations.append(f"{rel}:{node.lineno} f-str {combined!r}")

    return violations


def test_no_unverified_tc_root_qdisc_delete():
    """No module under src/, scripts/, harness/ may contain root qdisc delete outside allowlist."""
    offenders: List[str] = []
    for rel, tree, _ in _py_files():
        if rel in ALLOWED_MODULES:
            continue
        hits = _find_root_delete_violations(rel, tree)
        if hits:
            offenders.extend(hits)

    assert offenders == [], (
        "Found unauthorized tc root-qdisc deletion command(s) outside verified modules:\n"
        + "\n".join(offenders)
    )
