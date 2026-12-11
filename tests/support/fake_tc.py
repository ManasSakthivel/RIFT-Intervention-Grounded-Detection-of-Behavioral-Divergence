"""Stateful fake of the Linux ``tc`` / ``ip`` / ``ping`` / ``stat`` command surface.

This is a TEST DOUBLE.  It models just enough of the kernel qdisc tree to check
command sequences, state snapshots/restores and failure handling on macOS.  It
is NOT evidence of how a real kernel behaves; that is what the ``linux_netns``
integration tests are for.

JSON shapes follow real ``tc -j`` output as far as known (qdisc-specific fields
nested under ``"options"``, default root = ``noqueue`` with handle ``0:``).

The kernel can be used in-process (it is a ``CommandRunner``) or persisted in a
JSON file (``state_path``) and driven by ``tests/support/fake_tc_cli.py`` so that
a *separate process* (the TTL watchdog helper, a controller that gets SIGKILLed)
sees the same state.
"""
from __future__ import annotations

import copy
import fcntl
import json
import os
import random
import re
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence

from src.rift.intervention.command_runner import CommandResult

HOST_INODE = "4026531840"
DEFAULT_ROOT = {"kind": "noqueue", "handle": "0:", "root": True, "refcnt": 2, "options": {}}


def default_root() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_ROOT)


def foreign_htb_root() -> Dict[str, Any]:
    return {"kind": "htb", "handle": "5:", "root": True, "refcnt": 2,
            "options": {"r2q": 10, "default": "0x30", "direct_packets_stat": 0}}


@dataclass
class Fault:
    label: str                       # e.g. "add:netem", "del:root_prio", "ping", "show:qdisc"
    rc: int = 2
    stderr: str = "RTNETLINK answers: Operation not permitted"
    times: int = 1                   # how many matching calls fail
    skip: int = 0                    # let this many matching calls succeed first
    noop: bool = False               # rc 0 but do NOT change state (silently ineffective)
    persist: bool = False            # never exhausted


def classify(tc: Sequence[str]) -> str:
    """Label a (unwrapped) command for fault injection and sequence assertions."""
    a = list(tc)
    if a[:1] == ["stat"]:
        return "stat"
    if a[:1] == ["ping"]:
        return "ping"
    if a[:2] == ["python3", "-c"] or a[:2] == ["python", "-c"]:
        return "tcp"          # TCP-connect sampler helper (delay_measurement._TCP_CONNECT_SCRIPT)
    if a[:1] == ["ip"]:
        return "ip"
    if a[:1] != ["tc"]:
        return "other"
    rest = [x for x in a[1:] if x != "-j"]
    obj, verb = (rest + ["", ""])[:2]
    if verb == "show":
        return f"show:{obj}"
    if obj == "qdisc" and verb == "add":
        return "add:root_prio" if "root" in rest else "add:netem"
    if obj == "qdisc" and verb == "del":
        return "del:root_prio" if "root" in rest else "del:netem"
    if obj == "filter" and verb == "add":
        return "add:u32_filter"
    if obj == "filter" and verb == "del":
        return "del:u32_filter"
    return "tc:other"


class FakeKernel:
    """One network namespace's tc state; a callable CommandRunner."""

    def __init__(
        self,
        state_path: Optional[str] = None,
        source_ip: str = "10.200.0.1",
        base_rtt_ms: Optional[Dict[str, float]] = None,
        devices: Sequence[str] = ("eth0",),
        initial_qdisc: Optional[List[Dict[str, Any]]] = None,
        seed: int = 7,
    ):
        self.state_path = state_path
        self.faults: List[Fault] = []
        self.log: List[Dict[str, Any]] = []        # unwrapped commands + rc
        self.raw_log: List[List[str]] = []         # as received (with ns wrappers)
        self._rng = random.Random(seed)
        if state_path and os.path.exists(state_path):
            return
        self._s: Dict[str, Any] = {
            "cfg": {"source_ip": source_ip, "base_rtt_ms": dict(base_rtt_ms or {}), "unreachable": []},
            "devs": {
                d: {"qdisc": copy.deepcopy(initial_qdisc) if initial_qdisc else [default_root()],
                    "filter": []}
                for d in devices
            },
        }
        self._save()

    # ------------------------------------------------------------ persistence
    @contextmanager
    def _locked(self) -> Iterator[None]:
        if not self.state_path:
            yield
            return
        with open(self.state_path + ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            self._load()
            try:
                yield
            finally:
                self._save()
                fcntl.flock(lk, fcntl.LOCK_UN)

    def _load(self) -> None:
        if self.state_path:
            with open(self.state_path) as f:
                self._s = json.load(f)

    def _save(self) -> None:
        if self.state_path:
            tmp = self.state_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self._s, f, sort_keys=True)
            os.replace(tmp, self.state_path)

    # ------------------------------------------------------------ test helpers
    def fail_on(self, label: str, **kw: Any) -> Fault:
        f = Fault(label=label, **kw)
        self.faults.append(f)
        return f

    def state(self, dev: str = "eth0") -> Dict[str, Any]:
        with self._locked():
            return copy.deepcopy(self._s["devs"][dev])

    def set_state(self, dev: str, qdisc: List[Dict[str, Any]], filt: Optional[List[Dict[str, Any]]] = None) -> None:
        with self._locked():
            self._s["devs"][dev] = {"qdisc": copy.deepcopy(qdisc), "filter": copy.deepcopy(filt or [])}

    def labels(self) -> List[str]:
        return [e["label"] for e in self.log]

    def tc_mutations(self) -> List[List[str]]:
        return [e["argv"] for e in self.log if e["label"].startswith(("add:", "del:"))]

    def tc_mutation_labels(self) -> List[str]:
        return [e["label"] for e in self.log if e["label"].startswith(("add:", "del:"))]

    def mark(self) -> int:
        return len(self.log)

    # ------------------------------------------------------------ runner entry
    @staticmethod
    def unwrap(argv: Sequence[str]) -> List[str]:
        a = list(argv)
        if a[:3] == ["ip", "netns", "exec"] and len(a) > 4:
            return a[4:]
        if a[:1] == ["nsenter"]:
            if len(a) > 3 and a[1] == "-t" and a[3] == "-n":
                return a[4:]
            if len(a) > 2 and a[1].startswith("--net="):
                return a[2:]
        return a

    def __call__(self, argv: Sequence[str], timeout_s: float = 10.0) -> CommandResult:
        self.raw_log.append(list(argv))
        inner = self.unwrap(argv)
        label = classify(inner)
        with self._locked():
            res = self._dispatch(inner, label)
        self.log.append({"label": label, "argv": list(inner), "rc": res.returncode, "stderr": res.stderr})
        return res

    # ------------------------------------------------------------ dispatch
    def _fault_for(self, label: str) -> Optional[Fault]:
        for f in self.faults:
            if f.label != label:
                continue
            if f.skip > 0:
                f.skip -= 1
                continue
            if f.persist or f.times > 0:
                if not f.persist:
                    f.times -= 1
                return f
        return None

    def _dispatch(self, a: List[str], label: str) -> CommandResult:
        fault = self._fault_for(label)
        if fault and not fault.noop:
            return CommandResult(fault.rc, "", fault.stderr)
        if label == "stat":
            return self._stat(a)
        if label == "ip":
            return self._ip(a)
        if label == "ping":
            return self._ping(a)
        if label == "tcp":
            return self._tcp(a)
        if label.startswith("show:"):
            return self._show(a, label)
        if label.startswith(("add:", "del:")):
            if fault and fault.noop:
                return CommandResult(0, "", "")
            return self._mutate(a, label)
        return CommandResult(1, "", f"fake_tc: unsupported command {a}")

    # ------------------------------------------------------------ read-only
    def _dev(self, a: Sequence[str]) -> Dict[str, Any]:
        d = a[a.index("dev") + 1]
        if d not in self._s["devs"]:
            raise KeyError(d)
        return self._s["devs"][d]

    def _stat(self, a: List[str]) -> CommandResult:
        path = a[-1]
        if path in ("/proc/1/ns/net", "/proc/self/ns/net"):
            return CommandResult(0, HOST_INODE + "\n")
        return CommandResult(0, str(4026532000 + (sum(map(ord, path)) % 900)) + "\n")

    def _ip(self, a: List[str]) -> CommandResult:
        if "dev" not in a and a[1:] in (["-j", "link", "show"], ["-j", "link"]):
            # additive (stream C): enumerate devices, including a loopback entry
            out = [{"ifname": "lo"}] + [{"ifname": d} for d in self._s["devs"]]
            return CommandResult(0, json.dumps(out))
        dev = a[a.index("dev") + 1]
        if dev not in self._s["devs"]:
            return CommandResult(1, "", f'Cannot find device "{dev}"')
        out = [{"ifname": dev, "addr_info": [
            {"family": "inet", "local": self._s["cfg"]["source_ip"], "prefixlen": 16}]}]
        return CommandResult(0, json.dumps(out))

    def _show(self, a: List[str], label: str) -> CommandResult:
        try:
            dev = self._dev(a)
        except KeyError:
            return CommandResult(1, "", "Cannot find device")
        key = "qdisc" if label == "show:qdisc" else "filter"
        return CommandResult(0, json.dumps(dev[key]))

    # ------------------------------------------------------------ ping model
    def _delay_for(self, dev: Dict[str, Any], dst: str) -> float:
        for f in dev["filter"]:
            opt = f.get("options")
            if opt and opt.get("match", {}).get("dst") == dst:
                flow = opt["flowid"]
                for q in dev["qdisc"]:
                    if q.get("kind") == "netem" and q.get("parent") == flow:
                        return float(q["options"]["delay"]["delay"]) * 1000.0
        return 0.0

    def _tcp(self, a: List[str]) -> CommandResult:
        """argv: python3 -c SCRIPT host port count timeout interval.  Additive (P1b/H4).

        cfg["tcp_unreachable"] (list of ips) => every attempt ERR; cfg["tcp_bias_ms"] {ip: ms}
        adds a constant to the connect time (simulates a method that disagrees with ICMP).
        """
        dst, count = a[3], int(a[5])
        cfg = self._s["cfg"]
        if dst in cfg.get("tcp_unreachable", []) or dst not in cfg["base_rtt_ms"]:
            return CommandResult(0, "ERR timeout\n" * count)
        extra = self._delay_for(self._s["devs"]["eth0"], dst) + float(cfg.get("tcp_bias_ms", {}).get(dst, 0.0))
        base = float(cfg["base_rtt_ms"][dst])
        out = [f"{base + extra + self._rng.uniform(-0.05, 0.05) * max(1.0, base):.3f}" for _ in range(count)]
        return CommandResult(0, "\n".join(out) + "\n")

    def _ping(self, a: List[str]) -> CommandResult:
        dst = a[-1]
        count = int(a[a.index("-c") + 1]) if "-c" in a else 4
        cfg = self._s["cfg"]
        if dst in cfg["unreachable"] or dst not in cfg["base_rtt_ms"]:
            return CommandResult(1, f"--- {dst} ping statistics ---\n{count} packets transmitted, 0 received\n")
        dev = self._s["devs"]["eth0"]
        extra = self._delay_for(dev, dst)
        base = float(cfg["base_rtt_ms"][dst])
        lines = [f"PING {dst} ({dst}) 56(84) bytes of data."]
        for i in range(1, count + 1):
            rtt = base + extra + self._rng.uniform(-0.05, 0.05) * max(1.0, base)
            lines.append(f"64 bytes from {dst}: icmp_seq={i} ttl=64 time={rtt:.3f} ms")
        lines.append(f"--- {dst} ping statistics ---\n{count} packets transmitted, {count} received, 0% packet loss")
        return CommandResult(0, "\n".join(lines) + "\n")

    # ------------------------------------------------------------ mutations
    def _mutate(self, a: List[str], label: str) -> CommandResult:
        try:
            dev = self._dev(a)
        except KeyError:
            return CommandResult(2, "", "Cannot find device")
        qd: List[Dict[str, Any]] = dev["qdisc"]
        err = lambda m: CommandResult(2, "", f"Error: {m}")  # noqa: E731
        root = next((q for q in qd if q.get("root") is True), None)

        if label == "add:root_prio":
            if root is not None and root.get("handle") != "0:":
                return CommandResult(2, "", "RTNETLINK answers: File exists")
            handle = a[a.index("handle") + 1]
            if a[a.index("prio") + 0] != "prio":
                return err("only prio supported by fake_tc")
            bands = int(a[a.index("bands") + 1])
            pm = [int(x) for x in a[a.index("priomap") + 1: a.index("priomap") + 17]]
            if len(pm) != 16 or any(v >= bands or v < 0 for v in pm):
                return err("invalid priomap")
            dev["qdisc"] = [{
                "kind": "prio", "handle": handle, "root": True, "refcnt": 2,
                "options": {"bands": bands, "priomap": pm, "multiqueue": False},
            }] + [
                {"kind": "pfifo_fast", "handle": "0:", "parent": f"{handle}{i}", "options": {"bands": 3}}
                for i in range(1, bands + 1)
            ]
            return CommandResult(0)

        if label == "add:netem":
            parent = a[a.index("parent") + 1]
            handle = a[a.index("handle") + 1]
            if root is None or root.get("kind") != "prio" or not self._class_exists(root, parent):
                return err("Parent Qdisc doesn't exists.")
            if any(q.get("handle") == handle and q.get("kind") != "pfifo_fast" for q in qd) or \
               (root.get("handle") == handle):
                return CommandResult(2, "", "RTNETLINK answers: File exists")
            i = a.index("delay")
            delay_ms = float(a[i + 1].rstrip("ms"))
            jitter_ms = float(a[i + 2].rstrip("ms"))
            loss = float(a[a.index("loss") + 1].rstrip("%")) if "loss" in a else 0.0
            dev["qdisc"] = [q for q in qd if q.get("parent") != parent] + [{
                "kind": "netem", "handle": handle, "parent": parent, "refcnt": 2,
                "options": {"limit": 1000,
                            "delay": {"delay": delay_ms / 1000.0, "jitter": jitter_ms / 1000.0, "correlation": 0},
                            "loss-random": {"loss": loss / 100.0, "correlation": 0}},
            }]
            return CommandResult(0)

        if label == "add:u32_filter":
            parent = a[a.index("parent") + 1]
            if root is None or root.get("handle") != parent:
                return err("Parent Qdisc doesn't exists.")
            flow = a[a.index("flowid") + 1]
            if not self._class_exists(root, flow):
                return err("Class doesn't exist.")
            dst = a[a.index("dst") + 1]
            prio = int(a[a.index("prio") + 1])
            dev["filter"].append({"protocol": "ip", "pref": prio, "kind": "u32", "chain": 0})
            dev["filter"].append({
                "protocol": "ip", "pref": prio, "kind": "u32", "chain": 0,
                "options": {"fh": "800:800", "order": 2048, "key_ht": "800", "bkt": "0",
                            "flowid": flow, "match": {"dst": dst.split("/")[0], "mask": "ffffffff"}},
            })
            return CommandResult(0)

        if label == "del:root_prio":
            handle = a[a.index("handle") + 1]
            if root is None or root.get("handle") != handle:
                return CommandResult(2, "", "Error: Cannot delete qdisc with handle of zero.")
            dev["qdisc"] = [default_root()]
            dev["filter"] = []
            return CommandResult(0)

        if label == "del:netem":
            parent = a[a.index("parent") + 1]
            handle = a[a.index("handle") + 1]
            hit = [q for q in qd if q.get("kind") == "netem" and q.get("parent") == parent
                   and q.get("handle") == handle]
            if not hit:
                return CommandResult(2, "", "Error: Cannot find specified qdisc on specified device.")
            dev["qdisc"] = [q for q in qd if q not in hit] + [
                {"kind": "pfifo_fast", "handle": "0:", "parent": parent, "options": {"bands": 3}}
            ]
            return CommandResult(0)

        if label == "del:u32_filter":
            prio = int(a[a.index("prio") + 1])
            keep = [f for f in dev["filter"] if f.get("pref") != prio]
            if len(keep) == len(dev["filter"]):
                return CommandResult(2, "", "Error: Filter with specified priority/protocol not found.")
            dev["filter"] = keep
            return CommandResult(0)

        return CommandResult(1, "", f"fake_tc: unsupported mutation {a}")

    @staticmethod
    def _class_exists(root: Dict[str, Any], classid: str) -> bool:
        pre, _, n = classid.partition(":")
        return (
            f"{pre}:" == root.get("handle") and n.isdigit() and 1 <= int(n) <= root["options"]["bands"]
        )
