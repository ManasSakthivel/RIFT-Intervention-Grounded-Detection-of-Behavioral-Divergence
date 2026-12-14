#!/usr/bin/env python3
"""RIFT v4 Phase 5 live metric collector (Online Boutique on podman, rootful, cgroup v2).

Metric channel choice (no Prometheus / no OTel collector in the v4 stack):
  * per-container cgroup v2 stats read directly from /sys/fs/cgroup (cpu.stat usage_usec,
    nr_throttled, throttled_usec; memory.current; memory.events oom_kill). Cheap, no podman
    exec, independent of the fault mechanism (podman update / tc), and nr_throttled is the
    independent check that a CPU fault really bites.
  * per-container network counters from /proc/<pid>/net/dev (eth0 rx/tx bytes, packets, drops).
  * end-to-end latency/error via an HTTP probe from the host to the frontend bridge IP
    (rows with service=_probe). The loadgenerator (locust) keeps generating background load.
Sampling is at a fixed interval on a monotonic schedule; one CSV per run with a phase column.
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional

PREFIX = "riftv4-"
NETWORK = "riftv4-net"
SERVICES = ["frontend", "productcatalog", "currency", "cart", "redis-cart", "checkout",
            "shipping", "payment", "email", "recommendation", "loadgen"]
PROBE_PATHS = ["/", "/product/OLJCESPC7Z", "/cart"]
FIELDS = ["t", "run_id", "phase", "service", "cpu_usage_usec", "nr_throttled", "throttled_usec",
          "mem_bytes", "oom_kill", "rx_bytes", "tx_bytes", "rx_packets", "tx_packets",
          "rx_drop", "tx_drop", "probe_path", "probe_ms", "probe_status"]
CGROUP_ROOT = "/sys/fs/cgroup"


class Result:
    def __init__(self, returncode=0, stdout=b"", stderr=b""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def run_cmd(cmd: List[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)


def read_file(path: str) -> Optional[str]:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def cname(service: str) -> str:
    return PREFIX + service


def inspect_containers(runner=run_cmd, services=None) -> Dict[str, dict]:
    """Return {service: {id, pid, ip, running}} from `podman inspect`."""
    names = [cname(s) for s in (services or SERVICES)]
    r = runner(["podman", "inspect"] + names)
    out: Dict[str, dict] = {}
    if r.returncode != 0 and not r.stdout:
        return out
    for c in json.loads(r.stdout.decode() or "[]"):
        name = c["Name"].lstrip("/")
        nets = c.get("NetworkSettings", {}).get("Networks", {})
        out[name[len(PREFIX):]] = {
            "id": c["Id"], "pid": c["State"].get("Pid", 0),
            "running": bool(c["State"].get("Running")),
            "ip": (nets.get(NETWORK) or {}).get("IPAddress", ""),
        }
    return out


def cgroup_dir(cid: str, reader=read_file, root: str = CGROUP_ROOT) -> Optional[str]:
    for p in (f"{root}/machine.slice/libpod-{cid}.scope/container",
              f"{root}/machine.slice/libpod-{cid}.scope"):
        if reader(p + "/cpu.stat") is not None:
            return p
    return None


def _kv(text: Optional[str]) -> Dict[str, int]:
    d = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("-").isdigit():
            d[parts[0]] = int(parts[1])
    return d


def read_netdev(pid: int, reader=read_file, iface: str = "eth0") -> Dict[str, int]:
    for line in (reader(f"/proc/{pid}/net/dev") or "").splitlines():
        if line.strip().startswith(iface + ":"):
            f = line.split(":", 1)[1].split()
            return {"rx_bytes": int(f[0]), "rx_packets": int(f[1]), "rx_drop": int(f[3]),
                    "tx_bytes": int(f[8]), "tx_packets": int(f[9]), "tx_drop": int(f[11])}
    return {}


def read_cgroup_stats(cdir: str, reader=read_file) -> Dict[str, int]:
    cpu = _kv(reader(cdir + "/cpu.stat"))
    ev = _kv(reader(cdir + "/memory.events"))
    mem = (reader(cdir + "/memory.current") or "").strip()
    return {"cpu_usage_usec": cpu.get("usage_usec"), "nr_throttled": cpu.get("nr_throttled"),
            "throttled_usec": cpu.get("throttled_usec"), "oom_kill": ev.get("oom_kill"),
            "mem_bytes": int(mem) if mem.isdigit() else None}


def http_probe(ip: str, path: str, timeout: float = 5.0, port: int = 8080):
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(f"http://{ip}:{port}{path}", timeout=timeout) as r:
            r.read(256)
            status = r.status
    except urllib.error.HTTPError as e:
        status = e.code
    except Exception:
        status = 0
    return (time.monotonic() - t0) * 1000.0, status


class Collector:
    """Fixed-interval sampler; start() spawns a thread, stop() joins it."""

    def __init__(self, csv_path: str, run_id: str, info: Dict[str, dict], interval_s: float = 2.0,
                 reader: Callable = read_file, probe: Callable = http_probe,
                 clock: Callable = time.monotonic, sleep: Callable = time.sleep):
        self.csv_path, self.run_id, self.info = csv_path, run_id, info
        self.interval_s, self.reader, self.probe = interval_s, reader, probe
        self.clock, self.sleep = clock, sleep
        self.phase = "pre"
        self.last_probe_error_rate = 0.0
        self.last_probe_ms = 0.0
        self.last_probe_status = 200
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._cg = {s: cgroup_dir(i["id"], reader) for s, i in info.items()}
        self._probe_i = 0
        self.rows_written = 0

    def sample_once(self) -> List[dict]:
        t = time.time()
        rows = []
        for svc, i in self.info.items():
            row = {"t": t, "run_id": self.run_id, "phase": self.phase, "service": svc}
            if self._cg.get(svc):
                row.update(read_cgroup_stats(self._cg[svc], self.reader))
            if i.get("pid"):
                row.update(read_netdev(i["pid"], self.reader))
            rows.append(row)
        fe = self.info.get("frontend", {})
        if fe.get("ip"):
            path = PROBE_PATHS[self._probe_i % len(PROBE_PATHS)]
            self._probe_i += 1
            ms, st = self.probe(fe["ip"], path)
            self.last_probe_ms, self.last_probe_status = ms, st
            rows.append({"t": t, "run_id": self.run_id, "phase": self.phase, "service": "_probe",
                         "probe_path": path, "probe_ms": round(ms, 2), "probe_status": st})
            ok = 1.0 if (200 <= st < 400) else 0.0
            self.last_probe_error_rate = 0.7 * self.last_probe_error_rate + 0.3 * (1 - ok)
        return rows

    def _loop(self, writer, f):
        nxt = self.clock()
        while not self._stop.is_set():
            for row in self.sample_once():
                writer.writerow(row)
                self.rows_written += 1
            f.flush()
            nxt += self.interval_s
            delay = nxt - self.clock()
            if delay > 0:
                self._stop.wait(delay) if self.sleep is time.sleep else self.sleep(delay)

    def open(self):
        os.makedirs(os.path.dirname(self.csv_path) or ".", exist_ok=True)
        self._f = open(self.csv_path, "w", newline="")
        self._w = csv.DictWriter(self._f, fieldnames=FIELDS, restval="")
        self._w.writeheader()

    def tick(self):
        """Sample once and write (used by the single-threaded matrix executor)."""
        for row in self.sample_once():
            self._w.writerow(row)
            self.rows_written += 1
        self._f.flush()

    def close(self):
        self._f.close()

    def start(self):
        self.open()
        self._thread = threading.Thread(target=self._loop, args=(self._w, self._f), daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=30)
        self.close()


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Standalone collector: sample the riftv4 stack.")
    ap.add_argument("--out", required=True)
    ap.add_argument("--duration", type=float, default=30)
    ap.add_argument("--interval", type=float, default=2.0)
    a = ap.parse_args(argv)
    info = inspect_containers()
    if not info:
        print("no riftv4 containers found", file=sys.stderr)
        return 2
    c = Collector(a.out, "adhoc", info, a.interval)
    c.start()
    time.sleep(a.duration)
    c.stop()
    print(f"wrote {c.rows_written} rows to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
