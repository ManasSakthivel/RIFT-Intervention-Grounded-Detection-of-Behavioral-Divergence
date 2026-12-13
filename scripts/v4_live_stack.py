#!/usr/bin/env python3
"""Bring the riftv4 Online Boutique stack up/down and register everything in ledger/started.txt.

  v4_live_stack.py up [--dry-run]     compose up -d, wait for frontend, register containers
  v4_live_stack.py down [--dry-run]   compose down (ledger entries are KEPT; lead cleans up)
  v4_live_stack.py status

Only podman is used (podman-compose from /root/testproj/venvs/pc). Network riftv4-net is external.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import v4_live_collect as C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPOSE_FILE = os.path.join(ROOT, "deploy", "podman-compose.v4.yaml")
PC = "/root/testproj/venvs/pc/bin/podman-compose"
LEDGER = "/root/testproj/ledger/started.txt"
PROJECT = "riftv4"


def ledger_entries(path: str = LEDGER):
    try:
        with open(path) as f:
            return {ln.strip() for ln in f if ln.strip()}
    except OSError:
        return set()


def register(kind: str, names, path: str = LEDGER):
    have = ledger_entries(path)
    new = [f"{kind} {n}" for n in names if f"{kind} {n}" not in have]
    if new:
        with open(path, "a") as f:
            f.write("\n".join(new) + "\n")
    return new


def labelled(runner=C.run_cmd, kind: str = "container"):
    if kind == "container":
        cmd = ["podman", "ps", "-a", "--filter", "label=rift-v4=1", "--format", "{{.Names}}"]
    else:
        cmd = ["podman", "pod", "ps", "--filter", "label=rift-v4=1", "--format", "{{.Name}}"]
    r = runner(cmd)
    return [x for x in r.stdout.decode().split() if x.startswith(C.PREFIX)] if r.returncode == 0 else []


def up(runner=C.run_cmd, ledger: str = LEDGER, wait_s: float = 240, sleep=time.sleep,
       probe=C.http_probe) -> dict:
    r = runner([PC, "-p", PROJECT, "-f", COMPOSE_FILE, "up", "-d"], timeout=900)
    # register BEFORE checking rc so partially started containers are never orphaned from the ledger
    new = register("container", labelled(runner), ledger)
    if r.returncode != 0:
        raise RuntimeError("compose up failed: " + r.stderr.decode(errors="replace")[-500:])
    info = C.inspect_containers(runner)
    deadline = time.time() + wait_s
    ready = False
    while time.time() < deadline:
        info = C.inspect_containers(runner)
        fe = info.get("frontend")
        if fe and fe["ip"] and all(i["running"] for i in info.values()) and \
                probe(fe["ip"], "/")[1] == 200:
            ready = True
            break
        sleep(3)
    return {"registered": new, "ready": ready, "services": sorted(info)}


def down(runner=C.run_cmd) -> int:
    return runner([PC, "-p", PROJECT, "-f", COMPOSE_FILE, "down"], timeout=300).returncode


def verify_limits(runner=C.run_cmd, reader=C.read_file) -> dict:
    """Check the compose deploy limits actually landed in cpu.max / memory.max."""
    out = {}
    for svc, i in C.inspect_containers(runner).items():
        d = C.cgroup_dir(i["id"], reader)
        out[svc] = {"cpu.max": (reader(d + "/cpu.max") or "").strip() if d else None,
                    "memory.max": (reader(d + "/memory.max") or "").strip() if d else None}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["up", "down", "status"])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.dry_run:
        print("DRY RUN:", PC, "-p", PROJECT, "-f", COMPOSE_FILE, a.cmd)
        return 0
    if a.cmd == "up":
        print(up())
        print(verify_limits())
    elif a.cmd == "down":
        return down()
    else:
        print(C.inspect_containers())
        print(verify_limits())
    return 0


if __name__ == "__main__":
    sys.exit(main())
