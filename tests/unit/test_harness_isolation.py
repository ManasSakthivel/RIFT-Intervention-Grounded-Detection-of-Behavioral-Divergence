"""Static enforcement of harness isolation (H9).

AST-scans all modules under src/rift/** and scripts/stage4_intervention_orchestrator.py
and verifies:
1. No module imports harness.*
2. No module contains 'stress-ng' or 'kubectl' strings (constants, docstrings, or raw tokens).
"""
from __future__ import annotations

import ast
import os
from typing import Iterator, List, Tuple

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

FORBIDDEN_STRINGS = {"stress-ng", "kubectl"}


def _scanned_files() -> Iterator[Tuple[str, ast.AST, str]]:
    src_rift = os.path.join(ROOT, "src", "rift")
    for dp, dn, fn in os.walk(src_rift):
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

    orchestrator = os.path.join(ROOT, "scripts", "stage4_intervention_orchestrator.py")
    if os.path.exists(orchestrator):
        rel = os.path.relpath(orchestrator, ROOT).replace(os.sep, "/")
        with open(orchestrator, encoding="utf-8") as fh:
            src = fh.read()
        try:
            yield rel, ast.parse(src), src
        except SyntaxError:
            pytest.fail(f"cannot parse {rel}")


def test_no_harness_imports_in_runtime():
    """No module in src/rift/** or orchestrator script may import from harness.*."""
    offenders: List[str] = []
    for rel, tree, _ in _scanned_files():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("harness"):
                        offenders.append(f"{rel}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith("harness"):
                    offenders.append(f"{rel}:{node.lineno} from {mod} import ...")

    assert offenders == [], (
        "Runtime/orchestrator files import sealed harness modules:\n"
        + "\n".join(offenders)
    )


def test_no_stressng_or_kubectl_in_runtime():
    """No module in src/rift/** or orchestrator script may contain stress-ng or kubectl strings."""
    offenders: List[str] = []
    for rel, tree, src in _scanned_files():
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val_lower = node.value.lower()
                for forbidden in FORBIDDEN_STRINGS:
                    if forbidden in val_lower:
                        offenders.append(f"{rel}:{node.lineno} string contains {forbidden!r}")
            elif isinstance(node, ast.JoinedStr):
                parts = [
                    v.value.lower() for v in node.values
                    if isinstance(v, ast.Constant) and isinstance(v.value, str)
                ]
                combined = " ".join(parts)
                for forbidden in FORBIDDEN_STRINGS:
                    if forbidden in combined:
                        offenders.append(f"{rel}:{node.lineno} f-string contains {forbidden!r}")

    assert offenders == [], (
        "Found forbidden harness strings ('stress-ng' or 'kubectl') in runtime:\n"
        + "\n".join(offenders)
    )
