"""TTL watchdog: a detached helper that removes the RIFT netem rule if the controller dies.

MECHANISM (and why)
-------------------
``arm()`` spawns this very file as a *separate Python process* in a new session
(``start_new_session=True``) before any tc command is applied.  The helper:

1. writes an ``ARMED`` line to its log (the launcher refuses to proceed until it
   sees it -> fail closed),
2. polls every 0.1 s for a *disarm file* until an absolute wall-clock deadline
   (``deadline_epoch`` = arm time + TTL + margin),
3. on disarm: exits without touching tc,
4. on deadline: runs the same ``ip netns exec`` / ``nsenter`` wrapper as the
   backend and, ONLY if the device's root qdisc is exactly the RIFT prio root
   (kind prio, handle 1:, bands 3, priomap all 2), runs
   ``tc qdisc del dev <dev> root handle 1:``; a foreign root is never touched.
   It then re-reads ``tc -j qdisc show`` to verify and retries up to 3 times.

Why this and not ``sleep && tc del`` in a shell (what ``watchdog.py`` did): the
helper is stdlib-only Python, verifies before deleting, never deletes a foreign
qdisc, verifies after deleting and leaves a JSON-lines trace.  Why not
systemd/``at``: they are not available inside minimal containers/netns
testbeds.  Because it is its own session and process-group leader, it survives
``SIGKILL`` of the controller (and ``killpg`` of the controller's group); it
does NOT survive loss of the host/VM itself or SIGKILL aimed at the helper.

This module must stay importable/runnable without the ``rift`` package.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT_HANDLE = "1:"
NUM_BANDS = 3
DEFAULT_BAND = 3
_TICK_S = 0.1

Runner = Callable[[Sequence[str]], Tuple[int, str, str]]


class WatchdogError(RuntimeError):
    pass


def _log(path: str, event: str, **kw: Any) -> None:
    with open(path, "a") as f:
        f.write(json.dumps({"t": time.time(), "event": event, **kw}, sort_keys=True) + "\n")


def _opt(entry: Dict[str, Any], key: str) -> Any:
    opts = entry.get("options")
    if isinstance(opts, dict) and key in opts:
        return opts[key]
    return entry.get(key)


def _is_rift_root(entry: Dict[str, Any]) -> bool:
    pm = _opt(entry, "priomap")
    return bool(
        entry.get("root") is True
        and entry.get("kind") == "prio"
        and entry.get("handle") == ROOT_HANDLE
        and _opt(entry, "bands") == NUM_BANDS
        and isinstance(pm, list)
        and len(pm) == 16
        and all(int(v) == DEFAULT_BAND - 1 for v in pm)
    )


def _subprocess_runner(argv: Sequence[str]) -> Tuple[int, str, str]:
    try:
        p = subprocess.run(list(argv), capture_output=True, timeout=10, check=False)
        return p.returncode, p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
    except Exception as exc:  # noqa: BLE001
        return 127, "", str(exc)


def cleanup(spec: Dict[str, Any], run: Runner, log_path: str, sleep: Callable[[float], None] = time.sleep) -> bool:
    """Remove the RIFT root qdisc if (and only if) it is present. True on success."""
    wrap: List[str] = list(spec["wrap"])
    dev: str = spec["dev"]
    tc = spec.get("tc_bin", "tc")

    def show() -> Optional[List[Dict[str, Any]]]:
        rc, out, err = run(wrap + [tc, "-j", "qdisc", "show", "dev", dev])
        if rc != 0:
            _log(log_path, "show_failed", rc=rc, stderr=err)
            return None
        try:
            data = json.loads(out or "[]")
        except ValueError:
            _log(log_path, "show_unparsable", stdout=out)
            return None
        return data if isinstance(data, list) else None

    for attempt in range(1, int(spec.get("retries", 3)) + 1):
        state = show()
        if state is not None:
            roots = [q for q in state if q.get("root") is True]
            if not any(_is_rift_root(q) for q in roots):
                _log(log_path, "no_rift_root", attempt=attempt, roots=roots)
                return True
            rc, out, err = run(wrap + [tc, "qdisc", "del", "dev", dev, "root", "handle", ROOT_HANDLE])
            _log(log_path, "del_root", attempt=attempt, rc=rc, stderr=err)
            if rc == 0:
                continue          # re-read immediately to confirm the root is gone
        if attempt < int(spec.get("retries", 3)):
            sleep(1.0)
    state = show()
    ok = state is not None and not any(_is_rift_root(q) for q in state if q.get("root") is True)
    _log(log_path, "cleanup_result", ok=ok, state=state)
    return ok


def watch(spec: Dict[str, Any], run: Runner = _subprocess_runner,
          now: Callable[[], float] = time.time,
          sleep: Callable[[float], None] = time.sleep) -> str:
    """Main loop. Returns 'DISARMED', 'CLEANED' or 'CLEANUP_FAILED'."""
    log_path = spec["log_file"]
    _log(log_path, "ARMED", pid=os.getpid(), deadline_epoch=spec["deadline_epoch"],
         dev=spec["dev"], wrap=spec["wrap"])
    while now() < spec["deadline_epoch"]:
        if os.path.exists(spec["disarm_file"]):
            _log(log_path, "DISARMED")
            return "DISARMED"
        sleep(_TICK_S)
    if os.path.exists(spec["disarm_file"]):
        _log(log_path, "DISARMED")
        return "DISARMED"
    _log(log_path, "EXPIRED", late_s=now() - spec["deadline_epoch"])
    ok = cleanup(spec, run, log_path)
    _log(log_path, "CLEANED" if ok else "CLEANUP_FAILED")
    return "CLEANED" if ok else "CLEANUP_FAILED"


class WatchdogHandle:
    def __init__(self, proc, spec: Dict[str, Any]):
        self.proc, self.spec = proc, spec

    @property
    def pid(self) -> int:
        return self.proc.pid

    @property
    def log_path(self) -> str:
        return self.spec["log_file"]

    def read_log(self) -> List[Dict[str, Any]]:
        try:
            with open(self.log_path) as f:
                return [json.loads(line) for line in f if line.strip()]
        except FileNotFoundError:
            return []

    def disarm(self, wait_s: float = 3.0) -> bool:
        """Signal the helper to exit without touching tc. True if it exited."""
        open(self.spec["disarm_file"], "w").close()
        t0 = time.time()
        while time.time() - t0 < wait_s:
            if self.proc.poll() is not None:
                return True
            time.sleep(0.05)
        return self.proc.poll() is not None


def arm(
    wrap: Sequence[str],
    dev: str,
    ttl_s: float,
    state_dir: Optional[str] = None,
    tc_bin: str = "tc",
    armed_timeout_s: float = 5.0,
    python: Optional[str] = None,
) -> WatchdogHandle:
    """Start the detached helper; raise WatchdogError unless it reports ARMED."""
    if ttl_s <= 0:
        raise WatchdogError("ttl_s must be > 0")
    sd = state_dir or tempfile.mkdtemp(prefix="rift-wd-")
    os.makedirs(sd, exist_ok=True)
    spec = {
        "wrap": list(wrap),
        "dev": dev,
        "tc_bin": tc_bin,
        "deadline_epoch": time.time() + ttl_s,
        "disarm_file": os.path.join(sd, f"disarm-{os.getpid()}-{time.time_ns()}"),
        "log_file": os.path.join(sd, f"watchdog-{os.getpid()}-{time.time_ns()}.jsonl"),
        "retries": 3,
    }
    try:
        proc = subprocess.Popen(
            [python or sys.executable, os.path.abspath(__file__), "--spec", json.dumps(spec)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except Exception as exc:  # noqa: BLE001
        raise WatchdogError(f"cannot start watchdog: {exc}") from exc
    handle = WatchdogHandle(proc, spec)
    t0 = time.time()
    while time.time() - t0 < armed_timeout_s:
        if any(e.get("event") == "ARMED" for e in handle.read_log()):
            return handle
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass
    raise WatchdogError("watchdog did not report ARMED (fail closed)")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    args = ap.parse_args(argv)
    result = watch(json.loads(args.spec))
    return 0 if result in ("DISARMED", "CLEANED") else 1


if __name__ == "__main__":
    sys.exit(main())
