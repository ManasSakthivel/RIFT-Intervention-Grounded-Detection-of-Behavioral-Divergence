import sys
import os

# Make both `rift` and `src.rift` importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))
sys.path.insert(0, os.path.dirname(__file__))


# ---------------------------------------------------------------------------
# Recovery P1: `linux_netns` integration tests (real tc/netem in `rift-eval-*`
# network namespaces).  They are SKIPPED unless explicitly opted in AND the
# environment can run them; a skipped test is never reported as passed.
# ---------------------------------------------------------------------------
import shutil


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "linux_netns: needs Linux, root, iproute2 (ip/tc) and ping; creates rift-eval-* netns "
        "(opt in with RIFT_RUN_LINUX_NETNS=1; see `make test-linux-netns`)",
    )


def _linux_netns_skip_reason():
    if not sys.platform.startswith("linux"):
        return f"linux_netns: not Linux (platform={sys.platform})"
    if os.environ.get("RIFT_RUN_LINUX_NETNS") != "1":
        return "linux_netns: opt-in required (RIFT_RUN_LINUX_NETNS=1, use `make test-linux-netns`)"
    if os.geteuid() != 0:
        return "linux_netns: requires root"
    missing = [t for t in ("ip", "tc", "ping") if shutil.which(t) is None]
    if missing:
        return f"linux_netns: missing tools {missing}"
    return None


def pytest_collection_modifyitems(config, items):
    reason = _linux_netns_skip_reason()
    if reason is None:
        return
    import pytest
    skip = pytest.mark.skip(reason=reason)
    for item in items:
        if "linux_netns" in item.keywords:
            item.add_marker(skip)
