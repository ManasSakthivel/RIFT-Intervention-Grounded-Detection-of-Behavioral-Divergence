"""tc qdisc design, command plans and state comparison for per-destination netem.

DESIGN (one device, one probe at a time)
----------------------------------------
Previous design (defective)::

    tc qdisc add dev D root handle 1: prio priomap 0*16
    tc qdisc add dev D parent 1:1 handle 1: netem ...     # handle collides with root
    tc filter ...

``priomap 0*16`` sent EVERY unclassified packet to band 1 (the netem band) and
the netem handle equalled the root handle, so all egress traffic could be
delayed.

Current design::

    tc qdisc add dev D root handle 1: prio bands 3 priomap 2 2 2 2 2 2 2 2 2 2 2 2 2 2 2 2
    tc qdisc add dev D parent 1:1 handle 10: netem delay <lat>ms <jit>ms distribution normal loss <p>%
    tc filter add dev D parent 1: protocol ip prio 1 u32 match ip dst <ip>/32 flowid 1:1

* ``priomap`` values are 0-based band numbers; ``2`` selects the third band,
  class ``1:3``.  All priorities therefore map to ``1:3`` which keeps its
  default child qdisc (no netem).
* netem lives under ``1:1`` with the unique non-root handle ``10:``.
* Only packets matched by the u32 filter (destination ``<ip>/32``) are
  classified into ``1:1``.

Teardown (reverse order)::

    tc filter del dev D parent 1: protocol ip prio 1
    tc qdisc  del dev D parent 1:1 handle 10:
    tc qdisc  del dev D root handle 1:

Deleting the root restores the kernel default root qdisc, which is exactly the
state the pre-flight snapshot recorded (the pre-flight refuses to run unless
the existing root is a kernel default).  Success is never assumed from return
codes: the state is re-read (``tc -j qdisc show`` / ``tc -j filter show``) and
compared with the snapshot.

The netem band is selected by ``record.tc_handle`` ("1:" or "2:"): the netem
class is ``1:<band>`` and its handle is ``<band>0:``.  Band 3 is the default
plain band and is rejected.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT_HANDLE = "1:"
NUM_BANDS = 3
DEFAULT_BAND = 3                      # class 1:3, plain band, never has netem
PRIOMAP_VALUE = str(DEFAULT_BAND - 1)  # priomap entries are 0-based band numbers
FILTER_PRIO = "1"

# Root qdisc kinds the kernel installs by itself (handle "0:" in tc -j output).
DEFAULT_ROOT_KINDS = frozenset(
    {"noqueue", "pfifo_fast", "mq", "fq_codel", "fq", "pfifo"}
)
DEFAULT_ROOT_HANDLE = "0:"


class TcStateError(RuntimeError):
    """tc output could not be parsed / state is not as required."""


@dataclass(frozen=True)
class Step:
    name: str
    argv: Tuple[str, ...]
    undo_argv: Tuple[str, ...]


def netem_band(tc_handle: str) -> int:
    band = int(str(tc_handle).rstrip(":"))
    if band == DEFAULT_BAND or band < 1 or band >= NUM_BANDS + 1:
        raise ValueError(
            f"netem band {band} is invalid: bands 1..{NUM_BANDS - 1} may carry netem; "
            f"band {DEFAULT_BAND} is the default plain band."
        )
    return band


def netem_handle(band: int) -> str:
    return f"{band}0:"


def build_apply_steps(
    iface: str,
    destination_ip: str,
    latency_ms: float,
    jitter_ms: float,
    packet_loss_pct: float,
    tc_handle: str = "1:",
) -> List[Step]:
    band = netem_band(tc_handle)
    nh = netem_handle(band)
    cls = f"{ROOT_HANDLE}{band}"
    return [
        Step(
            "root_prio",
            ("tc", "qdisc", "add", "dev", iface, "root", "handle", ROOT_HANDLE,
             "prio", "bands", str(NUM_BANDS), "priomap",
             *([PRIOMAP_VALUE] * 16)),
            ("tc", "qdisc", "del", "dev", iface, "root", "handle", ROOT_HANDLE),
        ),
        Step(
            "netem",
            ("tc", "qdisc", "add", "dev", iface, "parent", cls, "handle", nh,
             "netem", "delay", f"{latency_ms:.1f}ms", f"{jitter_ms:.1f}ms",
             "distribution", "normal", "loss", f"{packet_loss_pct:.2f}%"),
            ("tc", "qdisc", "del", "dev", iface, "parent", cls, "handle", nh),
        ),
        Step(
            "u32_filter",
            ("tc", "filter", "add", "dev", iface, "parent", ROOT_HANDLE,
             "protocol", "ip", "prio", FILTER_PRIO, "u32",
             "match", "ip", "dst", f"{destination_ip}/32", "flowid", cls),
            ("tc", "filter", "del", "dev", iface, "parent", ROOT_HANDLE,
             "protocol", "ip", "prio", FILTER_PRIO),
        ),
    ]


def build_rollback_cmds(steps: Sequence[Step]) -> List[Tuple[str, ...]]:
    """Undo commands in reverse application order."""
    return [s.undo_argv for s in reversed(list(steps))]


def snapshot_cmds(iface: str) -> List[Tuple[str, ...]]:
    return [
        ("tc", "-j", "qdisc", "show", "dev", iface),
        ("tc", "-j", "filter", "show", "dev", iface),
    ]


# --------------------------------------------------------------------------
# State parsing / comparison
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class TcState:
    qdisc: Tuple[Dict[str, Any], ...]
    filt: Tuple[Dict[str, Any], ...]

    def to_dict(self) -> Dict[str, Any]:
        return {"qdisc": list(self.qdisc), "filter": list(self.filt)}


def parse_tc_json(stdout: str, what: str) -> List[Dict[str, Any]]:
    text = (stdout or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise TcStateError(f"tc {what}: output is not JSON ({exc}); `tc -j` unsupported?") from exc
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        raise TcStateError(f"tc {what}: unexpected JSON shape {type(data).__name__}")
    return data


def _canon(items: Sequence[Dict[str, Any]]) -> Tuple[Dict[str, Any], ...]:
    return tuple(sorted(items, key=lambda d: json.dumps(d, sort_keys=True)))


def make_state(qdisc_json: Sequence[Dict[str, Any]], filter_json: Sequence[Dict[str, Any]]) -> TcState:
    return TcState(_canon(qdisc_json), _canon(filter_json))


def states_equal(a: TcState, b: TcState) -> bool:
    return json.dumps(a.to_dict(), sort_keys=True) == json.dumps(b.to_dict(), sort_keys=True)


def root_entries(state: TcState) -> List[Dict[str, Any]]:
    return [q for q in state.qdisc if q.get("root") is True]


def is_default_root(entry: Dict[str, Any]) -> bool:
    return (
        entry.get("kind") in DEFAULT_ROOT_KINDS
        and entry.get("handle") == DEFAULT_ROOT_HANDLE
    )


def preflight_problem(state: TcState) -> Optional[str]:
    """Return a refusal reason if the device is not in a kernel-default state."""
    roots = root_entries(state)
    if len(roots) != 1:
        return f"expected exactly one root qdisc, found {len(roots)}: {roots}"
    root = roots[0]
    if not is_default_root(root):
        return (
            f"non-default root qdisc present (kind={root.get('kind')!r}, "
            f"handle={root.get('handle')!r}); refusing to touch a qdisc this "
            "executor did not create"
        )
    if state.filt:
        return f"device already has {len(state.filt)} tc filter(s); refusing"
    return None


def qdisc_option(entry: Dict[str, Any], key: str) -> Any:
    """Qdisc-specific value; iproute2 nests these under ``"options"`` in ``tc -j`` output."""
    opts = entry.get("options")
    if isinstance(opts, dict) and key in opts:
        return opts[key]
    return entry.get(key)


def is_rift_root(entry: Dict[str, Any]) -> bool:
    """True iff ``entry`` is the root prio qdisc described in the module docstring."""
    pm = qdisc_option(entry, "priomap")
    return (
        entry.get("root") is True
        and entry.get("kind") == "prio"
        and entry.get("handle") == ROOT_HANDLE
        and qdisc_option(entry, "bands") == NUM_BANDS
        and isinstance(pm, list)
        and len(pm) == 16
        and all(int(v) == DEFAULT_BAND - 1 for v in pm)
    )


def find_netem(state: TcState, band: int) -> Optional[Dict[str, Any]]:
    for q in state.qdisc:
        if (
            q.get("kind") == "netem"
            and q.get("parent") == f"{ROOT_HANDLE}{band}"
            and q.get("handle") == netem_handle(band)
        ):
            return q
    return None


def applied_structure_problem(state: TcState, band: int) -> Optional[str]:
    """Check that the live qdisc tree has the intended shape."""
    roots = root_entries(state)
    if len(roots) != 1 or not is_rift_root(roots[0]):
        return f"root qdisc is not the RIFT prio root: {roots}"
    if find_netem(state, band) is None:
        return f"no netem qdisc with parent {ROOT_HANDLE}{band} handle {netem_handle(band)}"
    others = [
        q for q in state.qdisc
        if q.get("kind") == "netem" and q.get("handle") != netem_handle(band)
    ]
    if others:
        return f"unexpected additional netem qdisc(s): {others}"
    return None
