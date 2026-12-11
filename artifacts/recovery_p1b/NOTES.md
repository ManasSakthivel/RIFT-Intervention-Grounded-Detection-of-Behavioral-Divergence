# P1b hardening — shared notes for subagents (read this instead of re-reading the repo)

Repo root: /Users/manassakthivel/Desktop/FINAL PROJECTS REVIEW/RIFT-Intervention-Grounded-Detection-of-Behavioral-Divergence
Branch: recovery/p1b-hardening (from recovery/p1-live-path-safety @ f32dbb3). NEVER push to main. No history rewrite.
Do NOT commit: the orchestrator (Bob) commits. Do not `git add`/`git commit`/`git push` yourself.
Never print, log, write or commit any credential. No docs/README claim edits. No scientific-method changes.
Never weaken a check/test to make it pass; if a test must change, say why in your <=10-line report.
macOS dev: system python3 is 3.9.6 (code must be py3.9-compatible). Run tests:
  PYTHONPATH=. python3 -m pytest <paths> -q -p no:cacheprovider -W ignore
Baseline on P1 tip: 1349 passed, 25 skipped (10 are linux_netns), 1 xfailed (known stale sealed-material policy test).
Use python for in-place edits (sed -i differs on macOS). write_file MUST include `path`.

## P1 architecture (already committed)
- src/rift/intervention/probe_executor.py : ProbeExecutor = ONLY caller of backend.apply. mint_token (authorization.py) only here.
- src/rift/intervention/authorization.py : HMAC token (per-process key), single-use, expiring. verify_and_consume(token, record, ns_label).
- src/rift/intervention/backends/linux_tc_netem.py : LinuxTcNetemBackend (snapshot, foreign-root refusal, undo on partial failure, verified rollback, TTL watchdog, measured verify). Stream A (Bob) OWNS this file and authorization.py + probe_executor.py.
- src/rift/intervention/tc_plan.py (command plan, qdisc_option, state compare), ttl_watchdog.py (detached helper; deletes only rift-signature root prio 1: bands 3 priomap all 2), delay_measurement.py (PingRttMeasurer, evaluate_added_delay), command_runner.py, destination.py, budget.py, validity_checks.py, safety/slo_guard.py.
- tests/support/: fake_tc.py (FakeKernel, CommandRunner double), builders.py, tokens.py (token_for / make_record), controller_script.py, linux_controller.py, gen_fake_kernel_evidence.py.
- Real-kernel tests: tests/integration/test_linux_netns.py (marker linux_netns; gated in conftest.py by Linux+root+RIFT_RUN_LINUX_NETNS=1). `make test-linux-netns`.
- tests/unit/test_probe_path_static.py : AST/static policy tests (Stream B edits this one; others add NEW static test files instead).
- rift signature (what may be deleted by reaper/watchdog): root qdisc kind=prio handle 1: bands=3 priomap=[2]*16 (+ its children netem 10: under 1:1 and u32 filter flowid 1:1 on parent 1:).

## Streams / file ownership (do not edit files you do not own)
A (Bob): authorization.py, probe_executor.py, backends/linux_tc_netem.py, tc_plan.py, tests/unit/test_linux_backend_fake_tc.py, test_probe_executor.py, tests/support/builders.py|tokens.py
B: pipeline/e2e_runner.py (+validity), legacy watchdog.py removal, fault_injector relocation (harness/faults/), tests/unit/test_probe_path_static.py, test_e2e_probe_gating.py, NEW tests
C: delay_measurement.py (TCP connect measurer, agreement rule), NEW src/rift/intervention/reaper.py + CLI entry points `rift-preflight` / `rift-reap` (scripts/ + pyproject console_scripts if present), NEW unit tests (tests/unit/test_tcp_measurement.py, test_reaper.py). Do NOT edit linux_tc_netem.py; Bob wires measurers into the backend.
D: Linux VM (s390x) setup + execution, artifacts/recovery_p1b/linux_*; owns tests/integration/test_linux_netns_p1b.py (NEW real-kernel tests) only after A/C APIs land.
E: H8 blast-radius analysis only (read-only on src), writes artifacts/recovery_p1b/blast_radius.md.

## Linux VM (never print/store credentials)
Helper: /tmp/vm.sh <remote command>   (ssh multiplexed connection already authenticated; no password needed)
VM: s390x, RHEL 9.9, kernel 5.14.0-687.56.1.el9_8.s390x, python3.9.25, tc/ip/ping present, 1 CPU, 1.7GB RAM. No netns exist at start.
Only operate inside namespaces named rift-eval-*; never touch default netns, enc1/enc4, or existing qdiscs.
Archive environment: artifacts/recovery_p1b/vm_environment.txt (done).
