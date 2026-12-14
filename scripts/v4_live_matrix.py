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
  memory         : podman update --memory <0.92*current>; restored to the original limit.
                   (0.85x made the frontend HTTP probe time out for recommendation in the pilot -> safety abort;
                   0.92x is the mildest squeeze that still pressures the working set. Changed before any confirmatory data.)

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
from src.rift.attribution_v4 import live_arms as LA  # noqa: E402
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
    "memory": {"mem_factor": 0.92, "floor_bytes": 40 * 2 ** 20},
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
# --arms timeline: pre -> fault on -> observe (phase "fault") -> <=k_probe x (base, probe on, probe off) -> probes verified
# rolled back -> fault rolled back -> post.  A (observational v4) is computed online on pre+observe only to pick the candidates.
ARMS_TIMING = {"pre_s": 26.0, "fault_s": 28.0, "post_s": 8.0, "base_s": 6.0, "on_s": 30.0, "off_s": 4.0, "k_probe": 3,
               "probe_during_check_s": 2.0, "online_compute_s": 15.0}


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
    extra = 0.0
    if "k_probe" in t:
        extra = t["k_probe"] * (t["base_s"] + t["on_s"] + t["off_s"]) + t["online_compute_s"]
    return n_runs * (t["pre_s"] + t["fault_s"] + t["post_s"] + t["gap_s"] * 1.25 + t["overhead_s"] + extra)


def config_hash(seed, reps, null_frac, timing, fault_params=None) -> str:
    fp = FAULT_PARAMS if fault_params is None else fault_params
    return hashlib.sha256(json.dumps([seed, reps, null_frac, timing, fp], sort_keys=True).encode()).hexdigest()[:12]


SMOKE_SET = ["latency:productcatalog", "cpu:currency", "loss:cart", "latency:payment", "memory:recommendation", "none:checkout"]


def select_runs(matrix: List[dict], spec: str) -> List[dict]:
    """First unused run of the matrix for each fault:target in `spec` (target may be omitted for none)."""
    pool, picked = list(matrix), []
    for item in spec.split(","):
        f, _, s = item.partition(":")
        for r in pool:
            if r["fault"] == f and (not s or r["target"] == s):
                picked.append(r)
                pool.remove(r)
                break
        else:
            raise SystemExit(f"no run in the matrix for {item}")
    return picked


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


def declared_limits(compose_path: str) -> Dict[str, dict]:
    """service -> expected cgroup {cpu.max, memory.max} from the compose deploy.limits (container_name riftv4-<svc>)."""
    import yaml
    out = {}
    for spec in yaml.safe_load(open(compose_path))["services"].values():
        lim = spec["deploy"]["resources"]["limits"]
        mem = lim["memory"]
        mult = {"K": 2 ** 10, "M": 2 ** 20, "G": 2 ** 30}[mem[-1].upper()]
        out[spec["container_name"][len(C.PREFIX):]] = {"cpu.max": f"{int(round(float(lim['cpus']) * 100000))} 100000",
                                                       "memory.max": str(int(mem[:-1]) * mult)}
    return out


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
        self._backends: Dict[int, object] = {}   # ONE backend per netns: fault and probes share `_active` (S-5 sibling logic)
        self.active_fault: Optional[dict] = None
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

    # --- probes under a persistent fault
    def tc_show_norm(self, svc: str) -> str:
        """`tc qdisc show` of svc with the volatile refcnt tokens removed (exact-equality rollback check)."""
        out = []
        for ln in self.tc_show(svc).splitlines():
            tok = ln.split()
            for volatile in ("refcnt", "seed"):      # refcnt varies with filters; netem re-draws its RNG seed on every change
                if volatile in tok:
                    i = tok.index(volatile)
                    tok = tok[:i] + tok[i + 2:]
            out.append(" ".join(tok))
        return "\n".join(sorted(out))

    def snapshot_state(self) -> Dict[str, dict]:
        """tc state of every container with a netns tree + cgroup limits; taken right after the fault is on, compared after probes."""
        snap = {}
        for s in self.info:
            d = {"limits": {k: v for k, v in self.read_limits(s).items() if k != "memory.current"}}
            if s in TARGETS or s == "frontend":
                d["tc"] = self.tc_show_norm(s)
            snap[s] = d
        return snap

    def diff_state(self, snap: Dict[str, dict]) -> List[str]:
        now = self.snapshot_state()
        return [f"{s}: {snap[s]} != {now[s]}" for s in snap if snap[s] != now[s]]

    def _tc_change(self, svc: str, band: int, lat: float, jit: float, loss: float):
        r = self.runner(["nsenter", "-t", str(self.info[svc]["pid"]), "-n", "tc", "qdisc", "change", "dev", "eth0",
                         "parent", f"1:{band}", "handle", f"{band + 10}:", "netem", "delay", f"{lat:.1f}ms",
                         f"{jit:.1f}ms", "distribution", "normal", "loss", f"{loss:.2f}%"])
        if r.returncode != 0:
            raise RuntimeError(f"tc qdisc change failed for {svc} band {band}: {r.stderr!r}")

    def _netem_records(self, run_id: str, svc: str, lat: float, jit: float, loss: float) -> list:
        return [NetworkInterventionRecord(
            record_id=f"{run_id}-{svc}-{caller}", source_service=svc, destination_service=caller,
            destination_ip=self.info[caller]["ip"], interface="eth0", latency_ms=lat, jitter_ms=jit,
            packet_loss_pct=loss, tc_handle=f"{band}:", tc_parent="1:")
            for band, caller in enumerate(CALLERS[svc], start=1)]

    def probe_apply(self, x: str, run_id: str, cumulative_ed: float, duration_s: float,
                    latency_ms: float = LA.PROBE_LATENCY_MS, jitter_ms: float = LA.PROBE_JITTER_MS) -> dict:
        """+latency_ms on x's egress toward each of its callers while the incident fault stays on.  Same code path for every
        candidate (the arm cannot tell whether x is the faulted service): fresh netem tree on a clean x, or `tc qdisc change`
        adding latency_ms to the existing netem children when a latency/loss fault is installed on x."""
        self.gate({"run_id": run_id, "fault": "latency", "target": x}, cumulative_ed, duration_s)
        st = {"service": x, "before": self.tc_show_norm(x), "mode": None}
        af = self.active_fault
        if af and af.get("target") == x and "records" in af:
            p = af["params"]
            st.update(mode="change", n_bands=len(af["records"]), orig=(p["latency_ms"], p["jitter_ms"], p["loss_pct"]))
            for band in range(1, st["n_bands"] + 1):
                self._tc_change(x, band, p["latency_ms"] + latency_ms, p["jitter_ms"], p["loss_pct"])
            return st
        be = self.backend_for(x)
        recs = self._netem_records(f"{run_id}-probe", x, latency_ms, jitter_ms, 0.0)
        st.update(mode="fresh", backend=be, records=recs)
        for rec in recs:
            be.apply(rec)
            if rec.status != NetworkInterventionStatus.APPLIED:
                st["apply_error"] = rec.notes
                return st
            be.verify(rec)
            if rec.status != NetworkInterventionStatus.VERIFIED:
                st["apply_error"] = rec.notes
                return st
        return st

    def probe_revert(self, st: dict) -> None:
        """Undo a probe and verify x's tc state equals the snapshot taken just before it (the fault, if any, stays untouched)."""
        x, ok = st["service"], True
        if st["mode"] == "change":
            lat, jit, loss = st["orig"]
            for band in range(1, st["n_bands"] + 1):
                self._tc_change(x, band, lat, jit, loss)
        else:
            be = st["backend"]
            for rec in st["records"]:
                if rec.status in (NetworkInterventionStatus.PENDING, NetworkInterventionStatus.FAILED):
                    continue
                be.rollback(rec)
                post = self.safety.assess_post_rollback(rec.status == NetworkInterventionStatus.ROLLED_BACK, rec,
                                                        list(getattr(be, "_active", {}).values()))
                if post.decision == SafetyDecision.SAFE_ABORT:
                    ok = False
            if "records" in st and self.tc_show_norm(x) != st["before"] and "prio" not in st["before"]:
                self.runner(["nsenter", "-t", str(self.info[x]["pid"]), "-n", "tc", "qdisc", "del", "dev", "eth0", "root"])
        if not ok or self.tc_show_norm(x) != st["before"]:
            self.safety.activate_kill_switch()
            raise RollbackError(f"probe rollback on {x} failed or tc state != pre-probe state")

    # --- apply / revert
    def backend_for(self, svc: str):
        pid = self.info[svc]["pid"]
        if pid not in self._backends:
            self._backends[pid] = self.backend_factory(pid)
        return self._backends[pid]

    def gate(self, run: dict, cumulative_ed: float = 0.0, duration_s: Optional[float] = None) -> None:
        f, svc = run["fault"], run["target"]
        itype = {"latency": "LATENCY", "loss": "PACKET_LOSS", "cpu": "RESOURCE", "memory": "RESOURCE"}[f]
        cand = InterventionCandidate(service_id=svc, variable=f, intervention_type=itype,
                                     target_value=0.0, nominal_value=0.0)
        fs = float(duration_s if duration_s is not None else run.get("fault_s", TIMING["fault_s"]))
        cost = InterventionCost(candidate=cand, blast_radius=0.05, sla_impact=0.005,
                                execution_duration_s=fs, rollback_cost=0.05, eig=0.0,
                                eig_normalized=0.0, safety_compliance=1.0, cost_composite=0.1,
                                utility=0.0, authorized=True, authorization_level="AUTONOMOUS")
        a = self.safety.assess_pre_intervention(cand, cost, NAMESPACE, cumulative_ed=cumulative_ed)
        if a.decision not in (SafetyDecision.APPROVED_AUTONOMOUS, SafetyDecision.APPROVED_SUPERVISED):
            raise SafetyDenied(f"{a.decision.value} {a.hard_stop_reason}")

    def apply(self, run: dict) -> dict:
        f, svc, p = run["fault"], run["target"], run["params"]
        self.gate(run)
        state = {"fault": f, "target": svc, "params": dict(p)}
        self.active_fault = state
        if f in ("latency", "loss"):
            be = self.backend_for(svc)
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
        self.active_fault = None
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
                 log=print, probe=C.http_probe, arms: bool = False, cost_table: Optional[dict] = None, abstainer=None,
                 declared: Optional[Dict[str, dict]] = None):
        self.declared = declared
        self.runs, self.outdir, self.runner, self.reader, self.info = runs, outdir, runner, reader, info
        self.arms = arms
        self.timing = {**TIMING, **(ARMS_TIMING if arms else {}), **(timing or {})}
        self.cost_table, self.abstainer = cost_table, abstainer
        self.sleep, self.clock, self.log = sleep, clock, log
        self.max_load_per_core = max_load_per_core
        self.safety = SafetyController(approved_namespaces=[NAMESPACE], approved_targets=set(TARGETS),
                                       t_budget=self.fault_total_s() * 2)
        self.injector = FaultInjector(runner, info, self.safety, reader)
        self.collector_factory = collector_factory or (
            lambda path, rid: C.Collector(path, rid, info, self.timing["interval_s"], reader=reader, probe=probe))
        self.manifest_path = os.path.join(outdir, "manifest.json")
        self.meta: dict = {}

    def fault_total_s(self) -> float:
        t = self.timing
        if not self.arms:
            return t["fault_s"]
        return t["fault_s"] + t["k_probe"] * (t["base_s"] + t["on_s"] + t["off_s"])

    def write_manifest(self):
        os.makedirs(self.outdir, exist_ok=True)
        tmp = self.manifest_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"meta": self.meta, "runs": self.runs}, f, indent=1, default=str)
        os.replace(tmp, self.manifest_path)

    def _phase(self, col: C.Collector, name: str, dur: float, during=None, check_every_s: Optional[float] = None):
        col.phase = name
        n = max(1, math.ceil(dur / self.timing["interval_s"]))
        every = max(1, round((check_every_s or self.timing["during_check_s"]) / self.timing["interval_s"]))
        t0 = self.clock()
        for i in range(n):
            col.tick()
            if during and i and i % every == 0 and not during(i * self.timing["interval_s"]):
                return False
            self.sleep(max(0.0, t0 + (i + 1) * self.timing["interval_s"] - self.clock()))
        return True

    def execute_run(self, run: dict) -> None:
        t = self.timing
        run["fault_s"] = self.fault_total_s()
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
                elif self.arms:
                    self.arms_phase(run, col, state, csv_path)
            if state is not None:
                run["t_fault_off"] = time.time()
            self.injector.revert(state)      # raises RollbackError (kill switch set) on any residue
            run["t_rollback_done"] = time.time()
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

    def arms_phase(self, run: dict, col: C.Collector, state: Optional[dict], csv_path: str) -> None:
        """Observe window done: A online -> cost-aware top-K plan -> probes (base/on/off each) while the fault stays on -> verify
        that everything except the incident fault is back (tc state + limits == snapshot taken right after the fault)."""
        t = self.timing
        run["probes"] = []
        snap = self.injector.snapshot_state()
        try:
            df = LA.load_run(csv_path)
            a = LA.observational(df, self.abstainer)
            plan = LA.plan_probes(a, self.cost_table, int(t["k_probe"]))
        except Exception as e:  # noqa: BLE001  (A failing = no candidates = no probes; B falls back to A)
            run["arms_online"] = {"error": repr(e)}
            return
        run["arms_online"] = {k: a.get(k) for k in ("ranking", "answered", "predicted", "fci", "error")}
        run["probe_plan"] = plan
        thr = LA.slo_threshold(df)
        plen = t["base_s"] + t["on_s"] + t["off_s"]
        for i, x in enumerate(plan["order"]):
            p = {"service": x, "control": plan["controls"].get(x), "ran": False, "aborted": False}
            run["probes"].append(p)
            cum = t["fault_s"] + i * plen
            self._phase(col, f"probe:{x}:base", t["base_s"])
            try:
                pst = self.injector.probe_apply(x, run["run_id"], cum + t["base_s"], t["on_s"])
            except SafetyDenied as e:
                p["denied"] = str(e)
                break
            p["t_on"], p["mode"], p["ran"] = time.time(), pst["mode"], True
            if pst.get("apply_error"):
                p["apply_error"] = pst["apply_error"]
            consec = [0]

            def during(elapsed, col=col, consec=consec):
                breach = (col.last_probe_status < 200 or col.last_probe_status >= 400 or col.last_probe_ms > thr)
                consec[0] = consec[0] + 1 if breach else 0
                a2 = self.safety.assess_during_intervention({}, col.last_probe_error_rate, elapsed)
                return consec[0] < 3 and a2.decision != SafetyDecision.SAFE_ABORT
            ok = True
            if not pst.get("apply_error"):
                ok = self._phase(col, f"probe:{x}:on", t["on_s"], during, t["probe_during_check_s"])
            t_rb0 = time.time()
            self.injector.probe_revert(pst)   # RollbackError -> kill switch + abort of the matrix (propagates)
            p["t_off"], p["rollback_s"] = time.time(), time.time() - t_rb0
            self._phase(col, f"probe:{x}:off", t["off_s"])
            if not ok:
                p["aborted"] = True
                run["probe_aborted"] = True
                break
        bad = self.injector.diff_state(snap)
        if bad:
            self.safety.activate_kill_switch()
            raise RollbackError("state after probes != state after fault on: " + "; ".join(bad))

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
        if self.declared:
            bad = [f"{s}: {self.injector.baseline[s]} != declared {d}" for s, d in self.declared.items()
                   if s in self.injector.baseline and self.injector.baseline[s] != d]
            if bad:       # a previous aborted run left a limit changed: the "baseline" would be a faulted state
                self.log("cgroup limits differ from the compose-declared limits (leftover fault?): " + "; ".join(bad))
                self.meta["refused"] = "limits_not_declared"
                self.write_manifest()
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

    def __init__(self, fail_root_del: bool = False, host_qdisc_drift: bool = False, dynamic: bool = False):
        self.dynamic = dynamic   # True: counters grow with noise (needed for the arms: constant columns carry no signal)
        self.svcs = [s for s in C.SERVICES]
        self.id = {s: f"id{n:02d}" for n, s in enumerate(self.svcs)}
        self.pid = {s: 1000 + n for n, s in enumerate(self.svcs)}
        self.ip = {s: f"10.89.0.{10 + n}" for n, s in enumerate(self.svcs)}
        self.cpu = {s: 25000 for s in self.svcs}
        self.mem = {s: 128 * 2 ** 20 for s in self.svcs}
        self.tc = {s: {"root": False, "bands": {}} for s in self.svcs}
        self.log: List[List[str]] = []
        self._rng = random.Random(0)
        self._cnt = {s: {"cpu": 0, "rx": 0, "tx": 0} for s in self.svcs}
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
                    f"qdisc netem {b + 10}: parent 1:{b} limit 1000 " + " ".join(st["bands"][b][st["bands"][b].index("delay"):]) + f" seed {self._rng.getrandbits(40)}\n"
                    for b in sorted(st["bands"])))
            if tc[:2] == ["qdisc", "add"]:
                if "prio" in tc:
                    if st["root"]:
                        return C.Result(2, b"", b"RTNETLINK answers: File exists")
                    st["root"] = True
                elif "netem" in tc:
                    st["bands"][int(tc[tc.index("parent") + 1].split(":")[1])] = tc
                return ok()
            if tc[:2] == ["qdisc", "change"]:
                b = int(tc[tc.index("parent") + 1].split(":")[1])
                if b not in st["bands"]:
                    return C.Result(2, b"", b"Error: Cannot find specified qdisc on specified device.")
                st["bands"][b] = tc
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
                    if self.dynamic:
                        self._cnt[s]["cpu"] += int(20000 * (1 + 0.3 * self._rng.random()))
                    else:
                        self._cnt[s]["cpu"] = 12345
                    return f"usage_usec {self._cnt[s]['cpu']}\nnr_throttled 0\nthrottled_usec 0\n"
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
                c = self._cnt[s]
                if self.dynamic:
                    c["rx"] += int(50 * (1 + 0.5 * self._rng.random()))
                    c["tx"] += int(40 * (1 + 0.5 * self._rng.random()))
                else:
                    c["rx"], c["tx"] = 1, 1
                return ("Inter-|   Receive\n face |bytes\n  eth0: %d %d 0 0 0 0 0 0 %d %d 0 0 0 0 0 0\n"
                        % (c["rx"] * 100, c["rx"], c["tx"] * 100, c["tx"]))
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
    ap.add_argument("--arms", action="store_true", help="add the probe phase (diagnosis arms A/B) to every run's timeline")
    ap.add_argument("--smoke", action="store_true", help="smoke set (<=6 runs, seed 1004, tagged smoke, out/smoke, never confirmatory)")
    ap.add_argument("--only", default=None, help="comma list fault:target (or none:target) -> exactly those runs, in that order")
    ap.add_argument("--tag", default=None, help="non-confirmatory tag (e.g. live_dev): run ids prefixed, rows refused by the confirmatory analysis")
    ap.add_argument("--subdir", default=None, help="output sub-directory under --out (default depends on mode)")
    ap.add_argument("--costs", default=os.path.join(ROOT, "artifacts", "v4", "costs", "measured_costs.json"))
    a = ap.parse_args(argv)

    if a.smoke:
        a.seed, a.reps = 1004, 2
    matrix = generate_matrix(a.seed, a.reps, a.null_frac)
    if a.smoke and not a.only:
        a.only = ",".join(SMOKE_SET)
    if a.only:
        matrix = select_runs(matrix, a.only)
    if a.smoke:
        a.tag = "smoke"
    if a.tag:
        for r in matrix:
            r["run_id"] = a.tag + "-" + r["run_id"]
            r["smoke"] = True
            r["tag"] = a.tag
    outdir = os.path.join(a.out, a.subdir or ("smoke" if a.smoke else "pilot" if a.pilot else ("dryrun" if a.dry_run else "matrix")))
    if a.pilot:
        matrix = pilot_runs(matrix)
    if a.max_runs:
        matrix = matrix[:a.max_runs]
    meta = {"seed": a.seed, "reps": a.reps, "null_frac": a.null_frac, "timing": TIMING,
            "config": config_hash(a.seed, a.reps, a.null_frac, {**TIMING, **(ARMS_TIMING if a.arms else {})}),
            "n_runs": len(matrix), "eta_s": eta_s(len(matrix), ARMS_TIMING if a.arms else None), "namespace": NAMESPACE,
            "arms": a.arms, "smoke": bool(a.smoke or a.tag), "tag": a.tag, "fault_params": FAULT_PARAMS, "arms_timing": ARMS_TIMING if a.arms else None,
            "frozen_arms_config": LA.FROZEN_ID if a.arms else None, "namespace_note": "smoke runs are excluded from confirmatory data", "mode": [k for k in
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
    table = None
    if a.arms:
        from src.rift.attribution_v4 import costs as COSTS
        table = COSTS.load_cost_table(a.costs)
        meta["cost_table"] = {"path": a.costs, "n_entries": len(table.get("entries", []))}
    m = Matrix(matrix, outdir, runner, reader, info, sleep=sleep, max_load_per_core=a.max_load_per_core,
               probe=(lambda ip, path: (5.0, 200)) if a.dry_run else C.http_probe, arms=a.arms, cost_table=table,
               declared=None if a.dry_run else declared_limits(os.path.join(ROOT, "deploy", "podman-compose.v4.yaml")))
    m.meta = meta
    return m.run_all(force_load=a.force_load or a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
