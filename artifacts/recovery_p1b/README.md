# artifacts/recovery_p1b — P1b hardening evidence

Nothing here is hand-edited; READMEs and `blast_radius.md` prose are written by hand, everything else is tool output.

| Path | Produced by | Environment | Kernel evidence? |
|---|---|---|---|
| `vm_environment.txt` | `uname -m; uname -r; cat /etc/os-release; id; which tc ip ping python3 ...` run first on the VM (before any test) | s390x RHEL 9.9, kernel 5.14.0-687.56.1.el9_8.s390x, uid 0 | environment only |
| `linux_s390x/` | `bash artifacts/recovery_p1b/run_linux_netns_vm.sh py39` (tests/integration/test_linux_netns.py + test_linux_netns_p1b.py) | VM above, Python 3.9.25, tc iproute2-6.17.0, 2026-12-11 | **Yes** (20 passed; 5.14 s390x) |
| `linux_py311/` | `bash artifacts/recovery_p1b/run_linux_netns_vm.sh py311` | VM above, Python 3.11.13 | **Yes** (20 passed) |
| `linux_s390x/tc_probe_raw.txt`, `tc_probe.sh` | throwaway namespace tc design probe (raw `tc -j` output on this kernel) | VM above | Yes (raw tc output) |
| `vm_post_run_check.txt` | `ip netns list`, `tc qdisc show`, `ip -br link`, leftover helper processes after ALL runs | VM above | host left in its original qdisc/link state |
| `mac_unit/pytest_full_suite_macos.log` | full suite, fake `tc` (no kernel) | macOS Darwin 25.6.0 arm64, Python 3.9.6 | No (real-kernel tests SKIPPED) |
| `blast_radius.md`, `h8_blast_radius.py`, `h8_executor_effective.{py,json}` | H8 analysis (no thresholds changed) | macOS, Python 3.9.6 | analysis only |
| `NOTES.md`, `run_linux_netns_vm.sh` | coordination notes; VM runner (uses an authenticated ssh control socket; no credential is stored in or used by any file) | — | — |

Per-test evidence JSON inside `linux_*`: `rtt_target_vs_control.json`, `tc_snapshots_*`, `tc_transcript_*`, `cycles_200_summary.json`
(200 apply/rollback cycles), `h4_*` (ICMP+TCP agree / ICMP blocked / TCP blocked), `h5_sigkill_both_then_reap.json`
(controller AND helper SIGKILLed, then `rift-reap`), `h6_real_rollback_failure.json` (device deleted mid-run),
`h7_random_sigkill_cycles.json` (50 random-SIGKILL cycles), `sigkill_watchdog_trace.json`, `slo_guard_abort_trace.json`,
`foreign_qdisc_preserved.json`, `injected_failure_*.json`, `executor_*.json`.

Host changes made on the VM (all outside the repo): kernel modules loaded (`sch_prio sch_netem cls_u32 veth bridge`),
dnf packages `python3-numpy python3.11 python3.11-numpy python3.11-pip`, two venvs and a repo copy under `/root`
(`/root/rift-venv39`, `/root/rift-venv311`, `/root/rift-p1b`, `/root/rift-art`). Namespaces created: `rift-eval-*` only, all deleted.
