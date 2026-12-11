# artifacts/recovery_p1 — P1 live-path safety evidence

Every file below states what produced it. Nothing here was hand-written or edited after generation
except the README files and the first-line headers of the two `.log` files in `mac_unit/`.

| Folder | Produced by | OS / kernel | Is it kernel evidence? |
|---|---|---|---|
| `mac_unit/` | `PYTHONPATH=. python3 -m pytest tests -q -p no:cacheprovider -W ignore -rsxX` | macOS (Darwin 25.6.0 arm64), Python 3.9.6, pytest 8.4.2 | No. Unit tests use a fake `tc` (`tests/support/fake_tc.py`). `linux_netns` tests are SKIPPED here. |
| `mac_fake_kernel/` | `PYTHONPATH=. python3 -m tests.support.gen_fake_kernel_evidence artifacts/recovery_p1/mac_fake_kernel` | macOS Darwin 25.6.0 arm64, Python 3.9.6 | **No.** Real ProbeExecutor/backend/watchdog code driven against the FAKE kernel. RTTs are synthesised by the fake. Shows command sequences, state handling and verdict arithmetic only. |
| `linux_netns/` | `make test-linux-netns` inside a privileged podman container (`Containerfile.used`, `run_in_container.sh.used`) on the podman-machine VM | Linux 7.0.11-200.fc44.aarch64 (Fedora CoreOS VM kernel), container userland Fedora, Python 3.15.2, iproute2 7.0.0 | Yes, for that kernel and that container/veth/bridge topology only (see its README). |

Names of all namespaces created by the Linux tests are `rift-eval-*`, created inside the container's own network namespace.
Nothing was run on the macOS host network or any default namespace.
