#!/usr/bin/env python3
"""RIFT v4 Phase 5 live fault matrix (H-C) on the riftv4 Online Boutique stack.

Generates a seeded, randomized (fault x target x repetition) matrix with idle gaps, executes it
(or dry-runs it against an emulator), and writes a manifest + one metrics CSV per run.

Fault mechanisms (all reversible, all verified after every run):
  latency / loss : tc netem via LinuxTcNetemBackend, INSIDE the target container's netns
                   (nsenter -t <pid> -n), per-destination on the target's egress toward each of
                   its callers (prio band 1..3 per caller; every target has <=3 callers).
                   Gated by SafetyController (namespace rift-eval-riftv4, approved targets).
                   The host netns is never touched; backend refuses pid<=1.
  cpu            : podman update --cpus <x>   (cgroup cpu.max), restored to the original quota.
  memory         : podman update --memory <0.85*current>; restored to the original limit.

Control design (for CID / environmental drift):
  (a) concurrent untreated control: every run names a `control_service` that is causally
      unrelated to the target (neither ancestor nor descendant in the call graph); its metrics
      are in the same CSV, so drift = control change pre->fault is subtracted from the target.
  (b) null windows: a fixed fraction of runs apply NO fault (arm="null") with an identical
      timeline, giving the false-positive / drift distribution of the whole pipeline.

Safety: host qdisc snapshot (non-veth interfaces) asserted unchanged at start and end; after every
run, every container's tc state and cgroup limits are checked against the baseline; any failure
activates the SafetyController kill switch, runs emergency cleanup and aborts the matrix.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
import time
from typing import Callable, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import v4_live_collect as C  # noqa: E402
from src.rift.intervention.backends.linux_tc_netem import LinuxTcNetemBackend  # noqa: E402
from src.rift.intervention.network_intervention import (  # noqa: E402
    NetworkInterventionRecord, NetworkInterventionStatus)
from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost  # noqa: E402
from src.rift.safety.safety import SafetyController, SafetyDecision  # noqa: E402

NAMESPACE = "rift-eval-riftv4"
TARGETS = ["productcatalog", "currency", "cart", "checkout", "shipping", "payment", "email",
           "recommendation"]
FAULTS = ["latency", "loss", "cpu", "memory"]
FAULT_PARAMS = {
    "latency": {"latency_ms": 200.0, "jitter_ms": 20.0, "loss_pct": 0.0},
    "loss": {"latency_ms": 1.0, "jitter_ms": 0.5, "loss_pct": 20.0},
    "cpu": {"cpus": 0.05},
    "memory": {"mem_factor": 0.85, "floor_bytes": 40 * 2 ** 20},
}
# who calls whom (callers of X = services whose egress to X is slowed when X is faulted)
CALLERS = {
    "productcatalog": ["frontend", "checkout", "recommendation"],
    "currency": ["frontend", "checkout"],
    "cart": ["frontend", "checkout"],
    "checkout": ["frontend"],
    "shipping": ["frontend", "checkout"],
    "payment": ["checkout"],
    "email": ["checkout"],
    "recommendation": ["frontend"],
}
DOWNSTREAM = {  # direct callees
    "frontend": ["productcatalog", "currency", "cart", "recommendation", "shipping", "checkout"],
    "checkout": ["productcatalog", "shipping", "payment", "email", "currency", "cart"],
    "recommendation": ["productcatalog"],
    "cart": ["redis-cart"],
}
TIMING = {"pre_s": 20.0, "fault_s": 45.0, "post_s": 20.0, "gap_s": 15.0, "interval_s": 2.0,
          "during_check_s": 5.0, "overhead_s": 6.0}


def descendants(s: str) -> set:
    out, stack = set(), [s]
    while stack:
        for d in DOWNSTREAM.get(stack.pop(), []):
            if d not in out:
                out.add(d)
                stack.append(d)
    return out


def related(a: str, b: str) -> bool:
    return b in descendants(a) or a in descendants(b)


def control_candidates(target: str) -> List[str]:
    return [t for t in TARGETS if t != target and not related(target, t)]


# ----------------------------------------------------------------------------- matrix generation
def generate_matrix(seed: int = 4, reps: int = 4, null_frac: float = 0.125,
                    timing: Optional[dict] = None) -> List[dict]:
    """Blocked randomization: every repetition is a block containing every (fault,target) cell
    once plus null windows, shuffled; consecutive runs never share a target when avoidable."""
    rng = random.Random(seed)
    t = dict(TIMING, **(timing or {}))
    runs: List[dict] = []
    cells = [(f, s) for f in FAULTS for s in TARGETS]
    n_null = max(1, round(null_frac * len(cells)))
    prev_target = None
    for rep in range(reps):
        block = [("none", rng.choice(TARGETS)) for _ in range(n_null)] + cells
        for _ in range(500):
            rng.shuffle(block)
            if all(block[i][1] != block[i + 1][1] for i in range(len(block) - 1)) and block[0][1] != prev_target:
                break
        for fault, svc in block:
            arm = "null" if fault == "none" else "treated"
            runs.append({
                "run_id": f"r{len(runs):04d}", "rep": rep, "arm": arm, "fault": fault,
                "target": svc, "control_service": rng.choice(control_candidates(svc)),
                "params": FAULT_PARAMS.get(fault, {}),
                "gap_s": round(t["gap_s"] * (1 + rng.random() * 0.5), 1),
                "status": "pending",
            })
        prev_target = block[-1][1]
    return runs


def eta_s(n_runs: int, timing: Optional[dict] = None) -> float:
    t = dict(TIMING, **(timing or {}))
    return n_runs * (t["pre_s"] + t["fault_s"] + t["post_s"] + t["gap_s"] * 1.25 + t["overhead_s"])


def config_hash(seed, reps, null_frac, timing) -> str:
    return hashlib.sha256(json.dumps([seed, reps, null_frac, timing], sort_keys=True).encode()).hexdigest()[:12]


def pilot_runs(matrix: List[dict]) -> List[dict]:
    """<=6 runs: latency@productcatalog, loss@currency, cpu@currency, memory@recommendation, null x2 (first matching in matrix order)."""
    want = [("latency", "productcatalog"), ("loss", "currency"), ("cpu", "currency"),
            ("memory", "recommendation"), ("none", None), ("none", None)]
    pool, picked = list(matrix), []
    for f, s in want:
        for r in pool:
            if r["fault"] == f and (s is None or r["target"] == s):
                picked.append(r)
                pool.remove(r)
                break
    return picked


# ----------------------------------------------------------------------------- host helpers
_SKIP_DEV = ("veth", "podman", "cni", "br-", "docker")


def host_qdisc_snapshot(runner) -> List[str]:
    """Normalized `tc qdisc show` lines for non-container interfaces (host eth0/eth1/lo)."""
    r = runner(["tc", "qdisc", "show"])
    lines = []
    for ln in r.stdout.decode(errors="replace").splitlines():
        tok = ln.split()
        dev = tok[tok.index("dev") + 1] if "dev" in tok else ""
        if dev.startswith(_SKIP_DEV):
            continue
        if "refcnt" in tok:
            i = tok.index("refcnt")
            tok = tok[:i] + tok[i + 2:]
        lines.append(" ".join(tok))
    return sorted(lines)


def host_load(reader=C.read_file, sleep=time.sleep, window_s: float = 1.0) -> dict:
    la = (reader("/proc/loadavg") or "0 0 0").split()
    ncpu = max(1, sum(1 for ln in (reader("/proc/stat") or "").splitlines() if ln.startswith("cpu") and ln[3:4].isdigit())) or 1

    def cpu():
        f = (reader("/proc/stat") or "cpu 0 0 0 0 0 0 0 0").splitlines()[0].split()[1:]
        v = [int(x) for x in f]
        return sum(v), v[3] + (v[4] if len(v) > 4 else 0)
    t0, i0 = cpu()
    sleep(window_s)
    t1, i1 = cpu()
    busy = 1.0 - (i1 - i0) / (t1 - t0) if t1 > t0 else None
    return {"load1": float(la[0]), "load5": float(la[1]), "load15": float(la[2]),
            "ncpu": ncpu, "cpu_busy": None if busy is None else round(busy, 3)}


# ----------------------------------------------------------------------------- injector
class RollbackError(RuntimeError):
    pass


class SafetyDenied(RuntimeError):
    pass


def parse_cpu_max(s: str):
    q, p = s.split()
    return None if q == "max" else int(q) / int(p)


class FaultInjector:
    def __init__(self, runner, info: Dict[str, dict], safety: SafetyController,
                 reader=C.read_file, backend_factory: Optional[Callable] = None):
        self.runner, self.info, self.safety, self.reader = runner, info, safety, reader
        self.backend_factory = backend_factory or (
            lambda pid: LinuxTcNetemBackend(container_pid=pid, runner=runner))
        self.baseline = self.read_limits_all()

    # --- state readers
    def cdir(self, svc: str) -> str:
        d = C.cgroup_dir(self.info[svc]["id"], self.reader)
        if d is None:
            raise RuntimeError(f"no cgroup dir for {svc}")
        return d

    def read_limits(self, svc: str) -> dict:
        d = self.cdir(svc)
        return {"cpu.max": (self.reader(d + "/cpu.max") or "").strip(),
                "memory.max": (self.reader(d + "/memory.max") or "").strip(),
                "memory.current": (self.reader(d + "/memory.current") or "").strip()}

    def read_limits_all(self) -> Dict[str, dict]:
        return {s: {k: v for k, v in self.read_limits(s).items() if k != "memory.current"}
                for s in self.info}

    def tc_show(self, svc: str) -> str:
        pid = self.info[svc]["pid"]
        r = self.runner(["nsenter", "-t", str(pid), "-n", "tc", "qdisc", "show", "dev", "eth0"])
        if r.returncode != 0:
            raise RollbackError(f"tc qdisc show failed for {svc}: {r.stderr!r}")
        return r.stdout.decode(errors="replace")

    def tc_clean(self, svc: str) -> bool:
        out = self.tc_show(svc)
        return "prio" not in out and "netem" not in out

    def verify_all_clean(self) -> List[str]:
        """Return list of problems (empty == every container back at baseline)."""
        bad = []
        for s in self.info:
            if s in TARGETS or s == "frontend":
                try:
                    if not self.tc_clean(s):
                        bad.append(f"{s}: tc qdisc not clean")
                except RollbackError as e:
                    bad.append(str(e))
            cur = {k: v for k, v in self.read_limits(s).items() if k != "memory.current"}
            if cur != self.baseline[s]:
                bad.append(f"{s}: limits {cur} != baseline {self.baseline[s]}")
        return bad

    def emergency_cleanup(self) -> None:
        for s, i in self.info.items():
            if i["pid"] > 1:
                self.runner(["nsenter", "-t", str(i["pid"]), "-n", "tc", "qdisc", "del", "dev",
                             "eth0", "root"])
            b = self.baseline.get(s, {})
            cpus = parse_cpu_max(b["cpu.max"]) if b.get("cpu.max") else None
            if cpus and b.get("memory.max", "max") != "max":
                self._podman_update(s, cpus, int(b["memory.max"]))

    # --- podman update
    def _podman_update(self, svc: str, cpus: float, mem_bytes: int):
        r = self.runner(["podman", "update", "--cpus", f"{cpus:g}", "--memory", f"{mem_bytes}b",
                         "--memory-swap", f"{mem_bytes}b", C.cname(svc)])
        if r.returncode != 0:
            raise RuntimeError(f"podman update failed: {r.stderr!r}")

    # --- apply / revert
    def gate(self, run: dict) -> None:
        f, svc = run["fault"], run["target"]
        itype = {"latency": "LATENCY", "loss": "PACKET_LOSS", "cpu": "RESOURCE", "memory": "RESOURCE"}[f]
        cand = InterventionCandidate(service_id=svc, variable=f, intervention_type=itype,
                                     target_value=0.0, nominal_value=0.0)
        fs = float(run.get("fault_s", TIMING["fault_s"]))
        cost = InterventionCost(candidate=cand, blast_radius=0.05, sla_impact=0.005,
                                execution_duration_s=fs, rollback_cost=0.05, eig=0.0,
                                eig_normalized=0.0, safety_compliance=1.0, cost_composite=0.1,
                                utility=0.0, authorized=True, authorization_level="AUTONOMOUS")
        a = self.safety.assess_pre_intervention(cand, cost, NAMESPACE, cumulative_ed=0.0)
        if a.decision not in (SafetyDecision.APPROVED_AUTONOMOUS, SafetyDecision.APPROVED_SUPERVISED):
            raise SafetyDenied(f"{a.decision.value} {a.hard_stop_reason}")

    def apply(self, run: dict) -> dict:
        f, svc, p = run["fault"], run["target"], run["params"]
        self.gate(run)
        state = {"fault": f, "target": svc}
        if f in ("latency", "loss"):
            pid = self.info[svc]["pid"]
            be = self.backend_factory(pid)
            recs = []
            for band, caller in enumerate(CALLERS[svc], start=1):
                rec = NetworkInterventionRecord(
                    record_id=f"{run['run_id']}-{svc}-{caller}", source_service=svc,
                    destination_service=caller, destination_ip=self.info[caller]["ip"],
                    interface="eth0", latency_ms=p["latency_ms"], jitter_ms=p["jitter_ms"],
                    packet_loss_pct=p["loss_pct"], tc_handle=f"{band}:", tc_parent="1:",
                    # prio_band is validated by the dataclass of the network layer where present
                )
                recs.append(rec)
            state.update(backend=be, records=recs)
            for rec in recs:
                be.apply(rec)
                if rec.status != NetworkInterventionStatus.APPLIED:
                    state["apply_error"] = rec.notes
                    return state
                be.verify(rec)
                if rec.status != NetworkInterventionStatus.VERIFIED:
                    state["apply_error"] = rec.notes
                    return state
        else:
            base = self.baseline[svc]
            cpus0, mem0 = parse_cpu_max(base["cpu.max"]), int(base["memory.max"])
            state["orig"] = (cpus0, mem0)
            if f == "cpu":
                self._podman_update(svc, p["cpus"], mem0)
            else:
                cur = int(self.read_limits(svc)["memory.current"] or mem0)
                new = max(int(p["floor_bytes"]), int(cur * p["mem_factor"]))
                state["mem_target"] = new
                self._podman_update(svc, cpus0, new)
        return state

    def revert(self, state: Optional[dict]) -> None:
        """Roll back whatever `apply` did, then verify the container is at baseline."""
        if not state:
            return
        svc = state["target"]
        ok = True
        if "records" in state:
            be = state["backend"]
            for rec in state["records"]:
                if rec.status in (NetworkInterventionStatus.PENDING, NetworkInterventionStatus.FAILED):
                    continue
                be.rollback(rec)
                post = self.safety.assess_post_rollback(
                    rec.status == NetworkInterventionStatus.ROLLED_BACK, rec,
                    list(getattr(be, "_active", {}).values()))
                state.setdefault("rollback_notes", []).append(rec.notes)
                if post.decision == SafetyDecision.SAFE_ABORT:
                    ok = False
                    self.last_rollback_notes = rec.notes
            # partial-apply leftovers (e.g. root prio installed but later command failed)
            self.runner(["nsenter", "-t", str(self.info[svc]["pid"]), "-n", "tc", "qdisc", "del",
                         "dev", "eth0", "root"]) if not self.tc_clean(svc) else None
        elif "orig" in state:
            cpus0, mem0 = state["orig"]
            self._podman_update(svc, cpus0, mem0)
        bad = self.verify_all_clean()
        if bad or not ok:
            self.safety.activate_kill_switch()
            raise RollbackError("; ".join(bad) or "backend rollback reported failure: "
                                + " | ".join(n for n in state.get("rollback_notes", []) if n))


# ----------------------------------------------------------------------------- executor
class Matrix:
    def __init__(self, runs, outdir, runner, reader, info, collector_factory=None, timing=None,
                 sleep=time.sleep, clock=time.monotonic, max_load_per_core: float = 0.75,
                 log=print, probe=C.http_probe):
        self.runs, self.outdir, self.runner, self.reader, self.info = runs, outdir, runner, reader, info
        self.timing = dict(TIMING, **(timing or {}))
        self.sleep, self.clock, self.log = sleep, clock, log
        self.max_load_per_core = max_load_per_core
        self.safety = SafetyController(approved_namespaces=[NAMESPACE], approved_targets=set(TARGETS),
                                       t_budget=self.timing["fault_s"] * 2)
        self.injector = FaultInjector(runner, info, self.safety, reader)
        self.collector_factory = collector_factory or (
            lambda path, rid: C.Collector(path, rid, info, self.timing["interval_s"], reader=reader, probe=probe))
        self.manifest_path = os.path.join(outdir, "manifest.json")
        self.meta: dict = {}

    def write_manifest(self):
        os.makedirs(self.outdir, exist_ok=True)
        tmp = self.manifest_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"meta": self.meta, "runs": self.runs}, f, indent=1, default=str)
        os.replace(tmp, self.manifest_path)

    def _phase(self, col: C.Collector, name: str, dur: float, during=None):
        col.phase = name
        n = max(1, math.ceil(dur / self.timing["interval_s"]))
        every = max(1, round(self.timing["during_check_s"] / self.timing["interval_s"]))
        t0 = self.clock()
        for i in range(n):
            col.tick()
            if during and i and i % every == 0 and not during(i * self.timing["interval_s"]):
                return False
            self.sleep(max(0.0, t0 + (i + 1) * self.timing["interval_s"] - self.clock()))
        return True

    def execute_run(self, run: dict) -> None:
        t = self.timing
        run["fault_s"] = t["fault_s"]
        run["host_load_before"] = host_load(self.reader, self.sleep)
        run["load_high"] = run["host_load_before"]["load1"] / run["host_load_before"]["ncpu"] > self.max_load_per_core
        csv_path = os.path.join(self.outdir, "runs", run["run_id"] + ".csv")
        col = self.collector_factory(csv_path, run["run_id"])
        col.open()
        state = None
        aborted = False
        run["t_start"] = time.time()
        try:
            self._phase(col, "pre", t["pre_s"])
            if run["arm"] == "treated":
                state = self.injector.apply(run)
                run["t_fault_on"] = time.time()
                if state.get("apply_error"):
                    run["status"] = "apply_failed"
                    run["notes"] = state["apply_error"]
            if run["status"] != "apply_failed":
                def during(elapsed):
                    if run["arm"] != "treated":
                        return True
                    a = self.safety.assess_during_intervention({}, col.last_probe_error_rate, elapsed)
                    return a.decision != SafetyDecision.SAFE_ABORT
                if not self._phase(col, "fault", t["fault_s"], during):
                    aborted = True
                    run["status"] = "safety_aborted"
            if state is not None:
                run["t_fault_off"] = time.time()
            self.injector.revert(state)      # raises RollbackError (kill switch set) on any residue
            run["rollback_verified"] = True
            self._phase(col, "post", t["post_s"])
            if run["status"] == "pending":
                run["status"] = "done"
        finally:
            col.close()
            run["t_end"] = time.time()
        run["host_load_after"] = host_load(self.reader, self.sleep)
        run["metrics_csv"] = os.path.relpath(csv_path, self.outdir)
        run["aborted_early"] = aborted

    def run_all(self, force_load: bool = False) -> int:
        before = host_qdisc_snapshot(self.runner)
        self.meta["host_qdisc_before"] = before
        gate = host_load(self.reader, self.sleep)
        self.meta["host_load_start"] = gate
        if gate["load1"] / gate["ncpu"] > self.max_load_per_core and not force_load:
            self.log(f"host busy (load1={gate['load1']} ncpu={gate['ncpu']}); refusing (use --force-load)")
            self.meta["refused"] = "host_busy"
            self.write_manifest()
            return 4
        if self.injector.verify_all_clean():
            self.log("baseline not clean at start: " + str(self.injector.verify_all_clean()))
            return 5
        rc = 0
        for run in self.runs:
            if run["status"] == "done":
                continue
            self.log(f"{run['run_id']} {run['arm']} {run['fault']} {run['target']} ctl={run['control_service']}")
            try:
                self.execute_run(run)
            except Exception as e:  # kill switch: stop everything, restore, record
                self.log(f"FAILURE in {run['run_id']}: {e!r}; kill switch + cleanup")
                self.safety.activate_kill_switch()
                run["status"] = "killed"
                run["notes"] = repr(e)
                try:
                    self.injector.emergency_cleanup()
                    run["cleanup_clean"] = not self.injector.verify_all_clean()
                except Exception as e2:
                    run["cleanup_clean"] = False
                    run["notes"] += f" | cleanup error {e2!r}"
                self.write_manifest()
                rc = 3
                break
            self.write_manifest()
            if run["status"] == "done" or run["status"].endswith("_failed") or run["status"] == "safety_aborted":
                self.sleep(run["gap_s"])
        after = host_qdisc_snapshot(self.runner)
        self.meta["host_qdisc_after"] = after
        self.meta["host_qdisc_unchanged"] = before == after
        self.write_manifest()
        if before != after:
            self.log("HOST QDISC CHANGED: " + str(set(before) ^ set(after)))
            rc = rc or 6
        return rc


# ----------------------------------------------------------------------------- dry-run emulator
class DryRunEnv:
    """Stateful fake of podman/tc/cgroup for dry runs and unit tests (no real side effects)."""

    def __init__(self, fail_root_del: bool = False, host_qdisc_drift: bool = False):
        self.svcs = [s for s in C.SERVICES]
        self.id = {s: f"id{n:02d}" for n, s in enumerate(self.svcs)}
        self.pid = {s: 1000 + n for n, s in enumerate(self.svcs)}
        self.ip = {s: f"10.89.0.{10 + n}" for n, s in enumerate(self.svcs)}
        self.cpu = {s: 25000 for s in self.svcs}
        self.mem = {s: 128 * 2 ** 20 for s in self.svcs}
        self.tc = {s: {"root": False, "bands": {}} for s in self.svcs}
        self.log: List[List[str]] = []
        self.fail_root_del, self.host_qdisc_drift = fail_root_del, host_qdisc_drift
        self.host_calls = 0
        self.tick = 0

    def _s(self, pid):
        return next(s for s, p in self.pid.items() if p == int(pid))

    def runner(self, cmd, timeout=30):
        self.log.append(list(cmd))
        ok = lambda out="": C.Result(0, out.encode())  # noqa: E731
        if cmd[0] == "podman" and cmd[1] == "inspect":
            data = []
            for n in cmd[2:]:
                s = n[len(C.PREFIX):]
                data.append({"Name": "/" + n, "Id": self.id[s], "State": {"Pid": self.pid[s], "Running": True},
                             "NetworkSettings": {"Networks": {C.NETWORK: {"IPAddress": self.ip[s]}}}})
            return ok(json.dumps(data))
        if cmd[0] == "podman" and cmd[1] == "update":
            s = cmd[-1][len(C.PREFIX):]
            self.cpu[s] = int(float(cmd[cmd.index("--cpus") + 1]) * 100000)
            self.mem[s] = int(cmd[cmd.index("--memory") + 1].rstrip("b"))
            return ok()
        if cmd[0] == "tc":  # host tc
            self.host_calls += 1
            extra = "qdisc netem 8001: dev eth0 root delay 5ms\n" if self.host_qdisc_drift and self.host_calls > 1 else ""
            return ok("qdisc fq_codel 0: dev eth0 root refcnt 2 limit 10240p\nqdisc noqueue 0: dev lo root refcnt 2\n"
                      "qdisc noqueue 0: dev veth0 root refcnt 2\n" + extra)
        if cmd[0] == "nsenter":
            s = self._s(cmd[2])
            tc = cmd[cmd.index("tc") + 1:]
            st = self.tc[s]
            if tc[:2] == ["qdisc", "show"]:
                if not st["root"]:
                    return ok("qdisc noqueue 0: root refcnt 2\n")
                return ok("qdisc prio 1: root refcnt 2 bands 3\n" + "".join(
                    f"qdisc netem {b + 10}: parent 1:{b} limit 1000\n" for b in st["bands"]))
            if tc[:2] == ["qdisc", "add"]:
                if "prio" in tc:
                    if st["root"]:
                        return C.Result(2, b"", b"RTNETLINK answers: File exists")
                    st["root"] = True
                elif "netem" in tc:
                    st["bands"][int(tc[tc.index("parent") + 1].split(":")[1])] = tc
                return ok()
            if tc[:2] == ["qdisc", "del"]:
                if "root" in tc:
                    if self.fail_root_del:
                        return C.Result(2, b"", b"cannot delete")
                    st["root"], st["bands"] = False, {}
                else:
                    st["bands"].pop(int(tc[tc.index("parent") + 1].split(":")[1]), None)
                return ok()
            return ok()
        return ok()

    def reader(self, path):
        if path == "/proc/loadavg":
            return "0.10 0.10 0.10 1/100 1\n"
        if path == "/proc/stat":
            self.tick += 1
            return "cpu 1 0 1 %d 0 0 0 0\n" % (100 * self.tick) + "".join(f"cpu{i} 1 0 1 1 0 0 0 0\n" for i in range(16))
        for s, i in self.id.items():
            base = f"{C.CGROUP_ROOT}/machine.slice/libpod-{i}.scope/container"
            if path.startswith(base):
                f = path[len(base) + 1:]
                if f == "cpu.stat":
                    return "usage_usec 12345\nnr_throttled 0\nthrottled_usec 0\n"
                if f == "memory.events":
                    return "oom_kill 0\n"
                if f == "memory.current":
                    return str(self.mem[s] // 2) + "\n"
                if f == "cpu.max":
                    return f"{self.cpu[s]} 100000\n"
                if f == "memory.max":
                    return f"{self.mem[s]}\n"
        for s, p in self.pid.items():
            if path == f"/proc/{p}/net/dev":
                return ("Inter-|   Receive\n face |bytes\n  eth0: 100 2 0 0 0 0 0 0 200 3 0 0 0 0 0 0\n")
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate-only", action="store_true")
    mode.add_argument("--dry-run", action="store_true", help="execute against the emulator, no sleeps")
    mode.add_argument("--pilot", action="store_true", help="<=6 real runs (stack must be up)")
    mode.add_argument("--execute", action="store_true", help="full real matrix (stack must be up)")
    ap.add_argument("--seed", type=int, default=4)
    ap.add_argument("--reps", type=int, default=4)
    ap.add_argument("--null-frac", type=float, default=0.125)
    ap.add_argument("--out", default=os.path.join(ROOT, "artifacts", "v4", "live"))
    ap.add_argument("--force-load", action="store_true")
    ap.add_argument("--max-load-per-core", type=float, default=0.75)
    ap.add_argument("--max-runs", type=int, default=None)
    a = ap.parse_args(argv)

    matrix = generate_matrix(a.seed, a.reps, a.null_frac)
    outdir = os.path.join(a.out, "pilot" if a.pilot else ("dryrun" if a.dry_run else "matrix"))
    if a.pilot:
        matrix = pilot_runs(matrix)
    if a.max_runs:
        matrix = matrix[:a.max_runs]
    meta = {"seed": a.seed, "reps": a.reps, "null_frac": a.null_frac, "timing": TIMING,
            "config": config_hash(a.seed, a.reps, a.null_frac, TIMING), "n_runs": len(matrix),
            "eta_s": eta_s(len(matrix)), "namespace": NAMESPACE, "mode": [k for k in
            ("generate_only", "dry_run", "pilot", "execute") if getattr(a, k)][0]}
    if a.generate_only:
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "matrix.json"), "w") as f:
            json.dump({"meta": meta, "runs": matrix}, f, indent=1)
        print(f"{len(matrix)} runs, ETA {meta['eta_s'] / 3600:.2f} h -> {outdir}/matrix.json")
        return 0
    if a.dry_run:
        env = DryRunEnv()
        runner, reader, sleep = env.runner, env.reader, (lambda s: None)
    else:
        runner, reader, sleep = C.run_cmd, C.read_file, time.sleep
    info = C.inspect_containers(runner)
    if not all(s in info and info[s]["running"] for s in C.SERVICES):
        print("stack not fully running; start it with scripts/v4_live_stack.py up", file=sys.stderr)
        return 2
    m = Matrix(matrix, outdir, runner, reader, info, sleep=sleep, max_load_per_core=a.max_load_per_core,
               probe=(lambda ip, path: (5.0, 200)) if a.dry_run else C.http_probe)
    m.meta = meta
    return m.run_all(force_load=a.force_load or a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
