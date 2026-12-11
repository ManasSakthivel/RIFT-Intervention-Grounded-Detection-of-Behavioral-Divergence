"""Injectable command runner for the live probe path.

Every external command issued by the live backend (tc, ip, ping, stat, ...)
goes through a ``CommandRunner``.  Production uses ``SubprocessRunner``;
unit tests inject a fake runner so exact command sequences can be asserted
without a Linux kernel.

``TranscriptRunner`` wraps any runner and records (argv, rc, stdout, stderr)
for every call; the transcript is what the recovery artifacts are built from.
"""
from __future__ import annotations

import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Sequence


@dataclass
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


# A runner is any callable (argv, timeout_s) -> CommandResult.
CommandRunner = Callable[[Sequence[str], float], CommandResult]

LINUX_ONLY_WARNING = (
    "SubprocessRunner requires Linux (tc/ip netns are Linux-only). "
    "Use an injected fake runner for unit tests."
)


class SubprocessRunner:
    """Runs argv lists with subprocess.run. Never uses a shell."""

    def __init__(self, require_linux: bool = True):
        self.require_linux = require_linux

    def __call__(self, argv: Sequence[str], timeout_s: float = 10.0) -> CommandResult:
        if self.require_linux and not sys.platform.startswith("linux"):
            raise RuntimeError(LINUX_ONLY_WARNING)
        try:
            proc = subprocess.run(
                list(argv), capture_output=True, timeout=timeout_s, check=False
            )
        except subprocess.TimeoutExpired:
            return CommandResult(124, "", "timeout")
        except FileNotFoundError as exc:
            return CommandResult(127, "", f"command not found: {exc}")
        return CommandResult(
            proc.returncode,
            proc.stdout.decode(errors="replace"),
            proc.stderr.decode(errors="replace"),
        )


@dataclass
class TranscriptRunner:
    """Records every command passed through ``inner``."""

    inner: CommandRunner
    entries: List[Dict] = field(default_factory=list)

    def __call__(self, argv: Sequence[str], timeout_s: float = 10.0) -> CommandResult:
        t0 = time.time()
        res = self.inner(argv, timeout_s)
        self.entries.append(
            {
                "t": t0,
                "argv": list(argv),
                "returncode": res.returncode,
                "stdout": res.stdout,
                "stderr": res.stderr,
            }
        )
        return res
