"""Preflight scan and reaper for leftover RIFT tc rules.

Scope is deliberately narrow:

* only network namespaces whose name starts with ``rift-eval-`` are ever
  inspected or modified (the host namespace and any other namespace are never
  touched, the prefix is not configurable);
* only rules carrying the RIFT signature are deleted: root qdisc ``prio`` with
  handle ``1:``, 3 bands, priomap all ``2`` (``tc_plan.is_rift_root``), its
  netem child (handle ``10:``/``20:`` under ``1:1``/``1:2``) and the u32 filter
  (prio 1, flowid ``1:1``/``1:2``).  Deleting the root removes the whole tree;
* anything else (a foreign root qdisc - even one of kind ``prio`` handle ``1:``
  with different parameters - foreign filters, ingress qdiscs, ...) is only
  REPORTED, never modified.  If foreign objects hang below the RIFT root, the
  device is refused rather than deleted.

State is always re-read after a mutation; success is never inferred from
return codes.  Anything unreadable fails closed (reported dirty / not ok).
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.rift.intervention.command_runner import CommandRunner
from src.rift.intervention.tc_plan import (
    DEFAULT_ROOT_HANDLE,
    DEFAULT_ROOT_KINDS,
    FILTER_PRIO,
    ROOT_HANDLE,
    TcState,
    TcStateError,
    build_apply_steps,
    is_default_root,
    is_rift_root,
    make_state,
    netem_handle,
    parse_tc_json,
    preflight_problem,
    root_entries,
    states_equal,
)

NAMESPACE_PREFIX = "rift-eval-"
_NETEM_BANDS = (1, 2)
_RIFT_CLASSES = tuple(f"{ROOT_HANDLE}{b}" for b in _NETEM_BANDS)
_CMD_TIMEOUT_S = 10.0


class ReaperError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Namespace selection
# --------------------------------------------------------------------------

def require_prefix(prefix: str) -> str:
    if prefix != NAMESPACE_PREFIX:
        raise ValueError(
            f"namespace prefix {prefix!r} refused: only {NAMESPACE_PREFIX!r} is allowed"
        )
    return prefix


def partition_namespaces(names: Sequence[str]) -> Tuple[List[str], List[str]]:
    """(accepted ``rift-eval-*`` names, ignored names)."""
    ok = [n for n in names if n.startswith(NAMESPACE_PREFIX) and len(n) > len(NAMESPACE_PREFIX)
          and "/" not in n and not any(c.isspace() for c in n)]
    return ok, [n for n in names if n not in ok]


def list_namespaces(runner: CommandRunner) -> List[str]:
    """All namespace names reported by ``ip netns list`` (unfiltered)."""
    res = runner(["ip", "netns", "list"], _CMD_TIMEOUT_S)
    if res.returncode != 0:
        raise ReaperError(f"`ip netns list` failed rc={res.returncode}: {res.stderr.strip()!r}")
    names: List[str] = []
    for line in res.stdout.splitlines():
        parts = line.split()
        if parts:
            names.append(parts[0])
    return names


def _ns(ns: str, argv: Sequence[str]) -> List[str]:
    return ["ip", "netns", "exec", ns] + list(argv)


def _list_devices(runner: CommandRunner, ns: str) -> List[str]:
    res = runner(_ns(ns, ["ip", "-j", "link", "show"]), _CMD_TIMEOUT_S)
    if res.returncode != 0:
        raise ReaperError(f"ip link show in {ns} failed rc={res.returncode}: {res.stderr.strip()!r}")
    try:
        data = json.loads(res.stdout or "[]")
    except ValueError as exc:
        raise ReaperError(f"ip -j link show in {ns}: not JSON ({exc})") from exc
    if not isinstance(data, list):
        raise ReaperError(f"ip -j link show in {ns}: unexpected JSON shape")
    return [d["ifname"] for d in data if isinstance(d, dict) and d.get("ifname") and d["ifname"] != "lo"]


def _read_state(runner: CommandRunner, ns: str, dev: str) -> TcState:
    q = runner(_ns(ns, ["tc", "-j", "qdisc", "show", "dev", dev]), _CMD_TIMEOUT_S)
    if q.returncode != 0:
        raise ReaperError(f"tc qdisc show {ns}/{dev} failed rc={q.returncode}: {q.stderr.strip()!r}")
    f = runner(_ns(ns, ["tc", "-j", "filter", "show", "dev", dev]), _CMD_TIMEOUT_S)
    if f.returncode != 0:
        raise ReaperError(f"tc filter show {ns}/{dev} failed rc={f.returncode}: {f.stderr.strip()!r}")
    try:
        return make_state(parse_tc_json(q.stdout, "qdisc"), parse_tc_json(f.stdout, "filter"))
    except TcStateError as exc:
        raise ReaperError(str(exc)) from exc


# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------

@dataclass
class DeviceFinding:
    namespace: str
    device: str
    state: Optional[TcState] = None
    rift_root: bool = False
    rift_netem: List[Dict[str, Any]] = field(default_factory=list)
    rift_filters: List[Dict[str, Any]] = field(default_factory=list)
    foreign: List[Dict[str, Any]] = field(default_factory=list)          # informational
    foreign_under_rift_root: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def key(self) -> str:
        return f"{self.namespace}/{self.device}"

    @property
    def has_rift_rules(self) -> bool:
        return self.rift_root

    def to_dict(self) -> Dict[str, Any]:
        return {
            "namespace": self.namespace, "device": self.device,
            "rift_root": self.rift_root,
            "rift_netem": self.rift_netem, "rift_filters": self.rift_filters,
            "foreign": self.foreign,
            "foreign_under_rift_root": self.foreign_under_rift_root,
            "error": self.error,
        }


def _is_rift_netem(q: Dict[str, Any]) -> bool:
    return any(
        q.get("kind") == "netem"
        and q.get("parent") == f"{ROOT_HANDLE}{b}"
        and q.get("handle") == netem_handle(b)
        for b in _NETEM_BANDS
    )


def _is_rift_filter(f: Dict[str, Any]) -> bool:
    if f.get("kind") != "u32" or str(f.get("pref")) != FILTER_PRIO:
        return False
    parent = f.get("parent")
    if parent is not None and parent != ROOT_HANDLE:
        return False
    opts = f.get("options")
    flow = opts.get("flowid") if isinstance(opts, dict) else None
    return flow is None or flow in _RIFT_CLASSES


def classify_state(namespace: str, device: str, state: TcState) -> DeviceFinding:
    roots = root_entries(state)
    rift = len(roots) == 1 and is_rift_root(roots[0])
    fd = DeviceFinding(namespace, device, state=state, rift_root=rift)
    for q in state.qdisc:
        if q.get("root") is True:
            if rift and is_rift_root(q):
                continue
            if is_default_root(q):
                continue
            fd.foreign.append(q)
            continue
        parent = str(q.get("parent", ""))
        if rift and parent.startswith(ROOT_HANDLE):
            if _is_rift_netem(q):
                fd.rift_netem.append(q)
            elif q.get("kind") == "pfifo_fast" and q.get("handle") == DEFAULT_ROOT_HANDLE:
                pass                      # default child of a RIFT band
            else:
                fd.foreign_under_rift_root.append(q)
                fd.foreign.append(q)
            continue
        if q.get("kind") in DEFAULT_ROOT_KINDS and q.get("handle") == DEFAULT_ROOT_HANDLE:
            continue                      # kernel-default child (e.g. mq per-queue)
        fd.foreign.append(q)
    for f in state.filt:
        if rift and _is_rift_filter(f):
            fd.rift_filters.append(f)
        else:
            fd.foreign.append(f)
            if rift and f.get("parent") in (None, ROOT_HANDLE):
                fd.foreign_under_rift_root.append(f)
    return fd


def find_rift_rules(namespaces: Sequence[str], runner: CommandRunner) -> List[DeviceFinding]:
    """Scan ``rift-eval-*`` namespaces (names outside the prefix are skipped).

    Read-only.  A device whose state cannot be read yields a finding with
    ``error`` set (callers must treat that as unverified / dirty).
    """
    accepted, _ = partition_namespaces(namespaces)
    findings: List[DeviceFinding] = []
    for ns in accepted:
        try:
            devices = _list_devices(runner, ns)
        except ReaperError as exc:
            findings.append(DeviceFinding(ns, "*", error=str(exc)))
            continue
        for dev in devices:
            try:
                findings.append(classify_state(ns, dev, _read_state(runner, ns, dev)))
            except ReaperError as exc:
                findings.append(DeviceFinding(ns, dev, error=str(exc)))
    return findings


# --------------------------------------------------------------------------
# Preflight
# --------------------------------------------------------------------------

@dataclass
class PreflightReport:
    clean: bool
    findings: List[DeviceFinding]
    ignored_namespaces: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 0 if self.clean else 1

    @property
    def dirty_devices(self) -> List[str]:
        return [f.key for f in self.findings if f.rift_root or f.error]

    @property
    def foreign_devices(self) -> List[str]:
        return [f.key for f in self.findings if f.foreign]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "clean": self.clean,
            "dirty_devices": self.dirty_devices,
            "foreign_devices_informational": self.foreign_devices,
            "ignored_namespaces": self.ignored_namespaces,
            "errors": self.errors,
            "findings": [f.to_dict() for f in self.findings],
        }


def preflight(runner: CommandRunner, namespaces: Optional[Sequence[str]] = None) -> PreflightReport:
    """Clean iff no RIFT-signature rules (and nothing unreadable) in ``rift-eval-*`` namespaces.

    Foreign qdiscs are reported but never make the report dirty.
    """
    errors: List[str] = []
    try:
        names = list(namespaces) if namespaces is not None else list_namespaces(runner)
    except ReaperError as exc:
        return PreflightReport(False, [], [], [str(exc)])
    accepted, ignored = partition_namespaces(names)
    findings = find_rift_rules(accepted, runner)
    errors.extend(f"{f.key}: {f.error}" for f in findings if f.error)
    dirty = any(f.rift_root or f.error for f in findings)
    return PreflightReport(not dirty, findings, ignored, errors)


# --------------------------------------------------------------------------
# Reap
# --------------------------------------------------------------------------

@dataclass
class ReapResult:
    ok: bool
    reaped: List[str] = field(default_factory=list)
    refused: Dict[str, str] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    before: Optional[PreflightReport] = None
    after: Optional[PreflightReport] = None

    @property
    def exit_code(self) -> int:
        return 0 if self.ok else 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok, "reaped": self.reaped, "refused": self.refused,
            "errors": self.errors,
            "before": self.before.to_dict() if self.before else None,
            "after": self.after.to_dict() if self.after else None,
        }


def reap(runner: CommandRunner, namespaces: Optional[Sequence[str]] = None) -> ReapResult:
    """Delete ONLY RIFT-signature rules, then re-read and verify.

    Verified means: no RIFT root remains, every reaped device is back to a
    kernel-default state (no filters, default root), every other device is
    byte-for-byte unchanged, and no read failed.
    """
    before = preflight(runner, namespaces)
    res = ReapResult(ok=False, before=before)
    if before.errors:
        res.errors.extend(before.errors)
    snapshot = {f.key: f.state for f in before.findings if f.state is not None}

    for f in before.findings:
        if f.error or not f.rift_root:
            continue
        # Re-verify the signature on the state we are about to act on.
        if f.state is None or len(root_entries(f.state)) != 1 or not is_rift_root(root_entries(f.state)[0]):
            res.refused[f.key] = "root qdisc does not carry the RIFT signature"
            continue
        if f.foreign_under_rift_root:
            res.refused[f.key] = (
                f"{len(f.foreign_under_rift_root)} foreign object(s) below the RIFT root; "
                "deleting the root would remove them"
            )
            continue
        # The delete argv is built only in tc_plan (single source of mutating commands).
        root_del = build_apply_steps(f.device, "0.0.0.0", 0.0, 0.0, 0.0)[0].undo_argv
        d = runner(_ns(f.namespace, root_del), _CMD_TIMEOUT_S)
        if d.returncode != 0:
            res.errors.append(f"{f.key}: root-qdisc removal failed rc={d.returncode}: {d.stderr.strip()!r}")
        else:
            res.reaped.append(f.key)

    after = preflight(runner, namespaces)
    res.after = after
    res.errors.extend(e for e in after.errors if e not in res.errors)
    after_by_key = {f.key: f for f in after.findings}
    for key in res.reaped:
        fa = after_by_key.get(key)
        if fa is None or fa.state is None:
            res.errors.append(f"{key}: state unreadable after reap")
        elif fa.rift_root or preflight_problem(fa.state) is not None:
            res.errors.append(f"{key}: not restored to kernel-default state after reap")
    for key, st in snapshot.items():
        if key in res.reaped:
            continue
        fa = after_by_key.get(key)
        if fa is None or fa.state is None or not states_equal(st, fa.state):
            res.errors.append(f"{key}: state changed although it was not reaped")
    res.ok = (
        not res.errors
        and not res.refused
        and after.clean
    )
    return res


# --------------------------------------------------------------------------
# CLI helpers (scripts/rift_preflight.py, scripts/rift_reap.py)
# --------------------------------------------------------------------------

def _parser(prog: str, desc: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=prog, description=desc)
    p.add_argument("--namespace-prefix", default=NAMESPACE_PREFIX,
                   help=f"fixed to {NAMESPACE_PREFIX!r}; any other value is refused")
    p.add_argument("--json", action="store_true", help="print machine-readable JSON")
    return p


def _default_runner() -> CommandRunner:
    from src.rift.intervention.command_runner import SubprocessRunner
    return SubprocessRunner()


def _run_cli(prog: str, desc: str, action: str, argv: Optional[Sequence[str]],
             runner: Optional[CommandRunner]) -> int:
    args = _parser(prog, desc).parse_args(list(argv) if argv is not None else None)
    try:
        require_prefix(args.namespace_prefix)
    except ValueError as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 1
    try:
        run = runner or _default_runner()
        result = preflight(run) if action == "preflight" else reap(run)
    except RuntimeError as exc:           # e.g. non-Linux SubprocessRunner
        print(f"{prog}: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result.to_dict(), indent=2, sort_keys=True, default=str))
    elif action == "preflight":
        print(f"preflight: {'CLEAN' if result.clean else 'DIRTY'}")
        for k in result.dirty_devices:
            print(f"  rift rules / unreadable: {k}")
        for k in result.foreign_devices:
            print(f"  foreign qdisc/filter (informational, untouched): {k}")
        for e in result.errors:
            print(f"  error: {e}")
    else:
        print(f"reap: {'OK' if result.ok else 'FAILED'}")
        for k in result.reaped:
            print(f"  reaped: {k}")
        for k, why in result.refused.items():
            print(f"  refused: {k}: {why}")
        for e in result.errors:
            print(f"  error: {e}")
    return result.exit_code


def preflight_main(argv: Optional[Sequence[str]] = None, runner: Optional[CommandRunner] = None) -> int:
    return _run_cli("rift-preflight", "Report leftover RIFT tc rules in rift-eval-* namespaces.",
                    "preflight", argv, runner)


def reap_main(argv: Optional[Sequence[str]] = None, runner: Optional[CommandRunner] = None) -> int:
    return _run_cli("rift-reap", "Remove ONLY RIFT-signature tc rules from rift-eval-* namespaces.",
                    "reap", argv, runner)
