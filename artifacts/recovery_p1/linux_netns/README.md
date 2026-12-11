# linux_netns — REAL-KERNEL RUN (executed)

Status: **RUN**. 10 tests, 10 passed, on the final run (`pytest_linux_netns.log`, `environment.txt`).

Environment (see `environment.txt`): Linux 7.0.11-200.fc44.aarch64 (podman machine VM kernel), privileged
Fedora container (uid 0), Python 3.15.2, iproute2 7.0.0. Topology: namespaces `rift-eval-src`, `rift-eval-tgt`,
`rift-eval-ctl`, bridge namespace `rift-eval-br`, veth pairs, one /24 (10.200.0.0/24). The container itself is
the sandbox: it has its own network namespace, so the host (macOS) network was untouched.

Files
- `pytest_linux_netns.log`          — the `make test-linux-netns` output of the final run (10 passed).
- `pytest_run2_full_container_output.log` — same run, as captured from the container (includes make exit status).
- `pytest_run1_FAILED_pre_fix.log`  — the FIRST run: 9 passed, 1 failed (SIGKILL test). Cause: after the watchdog's
  `del_root` succeeded, `ttl_watchdog.cleanup` slept 1 s before re-reading state, and the test only waited 0.5 s for the
  final `CLEANED` log line. State had already been restored 0.10 s after the deadline in that run. Fixed by
  re-reading immediately after a successful delete (`src/rift/intervention/ttl_watchdog.py`) and by polling for the final
  log line in the test. No check was loosened. Kept for transparency.
- `rtt_target_vs_control.json`, `tc_snapshots_target_vs_control.json`, `tc_transcript_target_vs_control.json` — defect 1g / 1a.
- `cycles_200_summary.json`         — 200 apply/rollback cycles, parsed-JSON and raw-JSON equality per cycle.
- `injected_failure_*.json`         — mid-sequence failure injected on a real kernel (wrapper that fails one tc call), undo + state equality.
- `sigkill_watchdog_trace.json`     — controller SIGKILLed; watchdog helper restored the device within TTL+margin.
- `foreign_qdisc_preserved.json`    — pre-existing `tbf` root: apply REFUSED, qdisc and state unchanged.
- `executor_happy_path.json`, `slo_guard_abort_trace.json` — ProbeExecutor on the real kernel (success path; SLO breach abort with verified rollback).
- `Containerfile.used`, `run_in_container.sh.used` — exact image recipe and runner. Reproduce: build the image, then
  `podman run --rm --privileged -v "$PWD":/src:ro -v "$PWD/artifacts/recovery_p1/linux_netns":/out <image> bash run_in_container.sh`.

Limits: one kernel (7.0.11 aarch64), one qdisc configuration, ICMP RTT as the delay measurement, a single bridge
segment. This is not a statement about other kernels, a real Kubernetes CNI, or production traffic.
