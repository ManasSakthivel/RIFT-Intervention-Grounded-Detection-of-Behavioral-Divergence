# V4 live harness (Phase 5, H-C)

Files: deploy/podman-compose.v4.yaml, scripts/v4_live_{stack,collect,matrix}.py, scripts/v4_power.py,
tests/unit/test_v4_live.py.

Workflow: `v4_live_stack.py up` -> `v4_live_matrix.py --pilot` -> `v4_power.py --pilot-dir artifacts/v4/live/pilot`
-> `v4_live_matrix.py --execute --reps <power.json target>` -> `v4_live_stack.py down` (ledger entries stay).
Every execute refuses to start if host load1/ncpu > 0.75 (override --force-load, recorded in the manifest).

Metrics: cgroup v2 stats + /proc/<pid>/net/dev per container, HTTP probe on frontend (no Prometheus/OTel);
2 s fixed interval, one CSV per run with phase pre/fault/post. Faults: tc netem (latency 200 ms, loss 20%)
in the target netns on egress toward each caller (<=3 prio bands), via LinuxTcNetemBackend gated by
SafetyController; CPU 0.05 cores and memory 0.85x current via `podman update`. Rollback verified after each
run (qdisc clean, cpu.max/memory.max == baseline); failure => kill switch, emergency cleanup, abort (rc 3).
Control: concurrent causally-unrelated control service per run + null windows (12.5%).

Untested on real hardware (validate in the pilot): u32/prio tree on a real container pair (cls_u32, sch_prio
autoload), loss fault with 1 ms delay parameters, podman update --memory-swap semantics, memory fault OOM risk,
compose deploy.limits landing in cgroups (stack `up` prints cpu.max/memory.max).
power.json written without pilot data uses prior scenario (delta .15, psi .35); re-run with pilot outcomes.
