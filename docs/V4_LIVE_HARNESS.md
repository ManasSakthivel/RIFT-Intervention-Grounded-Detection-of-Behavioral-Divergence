# V4 live harness (Phase 5, H-C)

Files: deploy/podman-compose.v4.yaml, scripts/v4_live_{stack,collect,matrix}.py, scripts/v4_power.py,
tests/unit/test_v4_live.py.

Workflow: `v4_live_stack.py up` -> `v4_live_matrix.py --pilot` -> `v4_power.py --pilot-dir artifacts/v4/live/pilot`
-> `v4_live_matrix.py --execute --reps <power.json target>` -> `v4_live_stack.py down` (ledger entries stay).
Every execute refuses to start if host load1/ncpu > 0.75 (override --force-load, recorded in the manifest).

Metrics: cgroup v2 stats + /proc/<pid>/net/dev per container, HTTP probe on frontend (no Prometheus/OTel);
2 s fixed interval, one CSV per run with phase pre/fault/post. Faults: tc netem (latency 200 ms, loss 20%)
in the target netns on egress toward each caller (<=3 prio bands), via LinuxTcNetemBackend gated by
SafetyController; CPU 0.05 cores and memory 0.92x current via `podman update`. Rollback verified after each
run (qdisc clean, cpu.max/memory.max == baseline); failure => kill switch, emergency cleanup, abort (rc 3).
Control: concurrent causally-unrelated control service per run + null windows (12.5%).

Untested on real hardware (validate in the pilot): u32/prio tree on a real container pair (cls_u32, sch_prio
autoload), loss fault with 1 ms delay parameters, podman update --memory-swap semantics, memory fault OOM risk,
compose deploy.limits landing in cgroups (stack `up` prints cpu.max/memory.max).
power.json written without pilot data uses prior scenario (delta .15, psi .35); re-run with pilot outcomes.

## Diagnosis arms on live incidents (added before the prereg tag; frozen with it)

Files: `src/rift/attribution_v4/live_arms.py` (adapter, arms, fixed rule), `scripts/v4_live_arms.py` (`costs`, `diagnose`),
`scripts/v4_live_analyze.py`, `scripts/v4_live_matrix.py --arms`, `tests/unit/test_v4_live_arms.py`.

Memory fault factor is now **0.92** (was 0.85): at 0.85x the frontend probe timed out for `recommendation` in the pilot
(safety abort, run r0019). One live run at 0.92x (`artifacts/v4/live/memcheck`) completed with rollback verified.
`config_hash` now includes FAULT_PARAMS (old and new memory runs cannot share a config id).

Timeline with `--arms` (fault persists during the probes): pre 30 s -> fault on -> observe 30 s (CSV phase `fault`) -> arm A computed
online on pre+observe only -> up to K=3 probes, each: base 8 s (`probe:<svc>:base`) -> +50 ms latency on the candidate's egress to its
callers 16 s (`:on`, first 4 s discarded as settling) -> rollback + exact tc-state check -> recover 6 s (`:off`) -> all probes done:
tc state and cgroup limits of every container must equal the snapshot taken right after the fault went on -> fault rollback and
verification (as before) -> post 10 s.  Null windows get the identical timeline (no fault, probes on A's candidates).
Probe on the faulted service (netem fault): `tc qdisc change` adds 50 ms to the existing netem children (fresh netem trees would
conflict with the fault's prio bands and a second backend would delete the fault's root qdisc); reverting restores the fault's own
parameters.  One backend per netns is shared by fault and probes.  The mode is never given to the arms (probe log whitelist).
Safety: every probe is gated by SafetyController (cumulative ED vs t_budget = 2 x planned fault duration), 3 consecutive end-to-end probe
samples beyond max(1.5 p95, p95 + 250 ms) of the OBSERVE window (or non-2xx) abort the probe and the remaining probes; any rollback
failure trips the kill switch and aborts the matrix.

Arms: A observational frozen v4 (config `k10_topo1_wt1_wa0.3_wd0_C0.1`, frozen calibrated abstainer; live adapter: per-interval rates of the
cgroup/net counters, per-service max |z| on the 2 s grid, incident rebased to 100, live names mapped to the OB topology names; hypothesis space =
the 8 approved targets for ALL arms); B interventional (rule in the live_arms docstring: pool = A's ranking then remaining services by anomaly score,
K=3 ordered by EIG/measured cost, control per candidate = unrelated service outside the pool with the lowest anomaly, DiD of relative rx-packet rate via
`drift.control_arm_effect`, S = 1/rank + fraction of observed services responding, answer iff A answers or evidence >= 2/3); C always abstain; D
B0-EARLIEST and BARO (RCAEval, `/root/testproj/py311`).  Scoring: correct = predicted root == injected target (null windows: any answer is wrong);
`unsafe` = probe-phase SLO breach / rollback failure / wrong answer (`unsafe_exec` = the first two only); utility = correct - 2 wrong - 0.05 n_do.
Smoke runs (`--smoke`, `artifacts/v4/live/smoke`, tag `smoke`) are refused by the confirmatory analysis.
