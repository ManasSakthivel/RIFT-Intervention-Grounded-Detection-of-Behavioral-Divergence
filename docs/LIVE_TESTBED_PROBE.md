# Live testbed feasibility probe (Phase 5, p5probe)

Host: 16 cores, 62 GB, kernel 5.14.0-570.148.1.el9_6, podman 5.8.2 rootful, cgroup v2, netavark, overlay.
Controllers available: cpuset cpu io memory hugetlb pids. Host qdiscs: eth0/eth1 fq_codel, lo noqueue.
Configured compose limits total 2.5 GiB / 4.5 cores: trivially fits.

## podman-compose
`python3 -m venv /root/testproj/venvs/pc && /root/testproj/venvs/pc/bin/pip install podman-compose`
-> podman-compose 1.6.0 (uses podman 5.8.2). No system-wide change. Note: deploy/podman-compose.yaml was not brought up (probe only).

## Images (registry pulls work, gcr.io reachable)
Pulled OK (all v0.8.1, gcr.io/google-samples/microservices-demo/): emailservice, checkoutservice, recommendationservice,
frontend, paymentservice, productcatalogservice, cartservice, loadgenerator, currencyservice, shippingservice, adservice
(sizes 29-320 MB). Also docker.io/otel/opentelemetry-collector-contrib:0.98.0 and docker.io/library/debian:bookworm-slim.
NOT yet pulled: docker.io/library/redis:alpine (pull stalled > 8 min, possibly docker.io throttling; retry) and
quay.io/prometheus/prometheus:v2.51.0 (slow, timed out at 300s; retry with longer timeout / nohup).
Redis is REQUIRED (cartservice backend). Prometheus is optional if metrics are scraped from podman/cgroup stats instead.
Lightweight subset suggestion: frontend, productcatalog, currency, cart(+redis), checkout, shipping, payment, email,
recommendation, loadgenerator (skip adservice, JVM 250 MB, frontend tolerates its absence with degraded ads; skip prometheus/otel
if traces are not needed).

## netem in an isolated container netns: WORKS
Container image has no iproute2 (debian slim), and none is needed: use host `tc` via nsenter, which is exactly what
`src/rift/intervention/backends/linux_tc_netem.py` does (`nsenter -t PID -n tc ...`; container_pid / netns_path options).
```
podman network create --label rift-v4=1 riftv4-net
podman run -d --name riftv4-probe --label rift-v4=1 --network riftv4-net --cap-add NET_ADMIN docker.io/library/debian:bookworm-slim sleep 3600
PID=$(podman inspect -f "{{.State.Pid}}" riftv4-probe)
nsenter -t $PID -n tc qdisc show dev eth0               # noqueue (default)
nsenter -t $PID -n tc qdisc add dev eth0 root netem delay 50ms   # rc=0
nsenter -t $PID -n tc qdisc show dev eth0               # netem 8001: root ... delay 50ms
nsenter -t $PID -n tc qdisc del dev eth0 root           # rc=0 ; back to noqueue
```
- sch_netem was NOT loaded before (lsmod count 0) and autoloaded on the first `tc qdisc add ... netem` (no modprobe run by us).
  Side effect: module now resident on host (refcnt 0 after delete). Harmless but a host-kernel-visible change.
- Host check: eth0, eth1, lo qdiscs identical before/after. The only diff is the new `podman1` bridge and `veth0` created
  by `riftv4-net` / the probe container (expected; veth0 disappears with the container).
- Rollback verified: root qdisc returns to `noqueue 0:`.
- Not yet tested: the u32 per-destination prio+netem+filter tree between two real containers (needs `cls_u32`, `sch_prio`
  modules; they may also autoload but unverified), and measured RTT change (no ping/iproute in image). Do this in the
  first live run with a small test pair before the real experiment.

## CPU / memory faults: WORK rootful
- `podman update --cpus 0.5 --memory 256m <c>` -> cgroup cpu.max `50000 100000`, memory.max 268435456 (read from
  /sys/fs/cgroup/machine.slice/libpod-<id>.scope/container). Re-updating works live (0.1 CPUs -> `10000 100000`; 64m -> 67108864).
- Direct write to the cgroup cpu.max also works (rootful). Throttling counters in cpu.stat (nr_throttled) are the
  independent measurement channel. (Burn test in probe was too short/loose to show throttling; not claimed.)
- Stress: run a stress container (e.g. debian + busy loop) joined to the target via `--pid`/`--cgroup-parent`, or reduce
  limits via `podman update` (preferred, reversible: restore original limits).

## Blockers for H-C
None hard. Open items: (1) pull redis:alpine and prometheus (registry slowness); (2) validate u32/prio tree on a container pair;
(3) compose file uses `deploy.resources.limits`, supported by podman-compose 1.6 but verify limits actually land in cpu.max/memory.max;
(4) compose network rift-net subnet 10.89.100.0/24 and host ports 18080/19090/18888/14317 must be free (not checked as nothing was started);
(5) the experiment network should be named riftv4-* / labelled rift-v4=1 per ledger rules, so compose names need overriding.

## Ledger
Started: images above, network riftv4-net, container riftv4-probe. Removed: container riftv4-probe (network and images kept).
