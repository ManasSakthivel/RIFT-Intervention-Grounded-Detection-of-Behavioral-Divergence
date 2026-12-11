#!/bin/bash
# Run the real-kernel linux_netns suite on the s390x RHEL9 VM with a chosen Python.
#   usage: artifacts/recovery_p1b/run_linux_netns_vm.sh [py311|py39] [pytest args...]
# Defaults to py311 (/root/rift-venv311, python3.11.13 from RHEL AppStream, system numpy 1.23.5).
# Requires the multiplexed ssh socket helper /tmp/vm.sh (no credentials are handled here).
# Syncs the working tree (excl. .git/datasets/artifacts/docs) to /root/rift-p1b, runs the suite, copies
# logs + evidence JSON back to artifacts/recovery_p1b/linux_<py>/ . Only rift-eval-* namespaces are touched by the tests.
set -euo pipefail
PY="${1:-py311}"; shift || true
case "$PY" in
  py311) VENV=/root/rift-venv311; OUT=linux_py311 ;;
  py39)  VENV=/root/rift-venv39;  OUT=linux_s390x ;;
  *) echo "unknown python selector $PY" >&2; exit 2 ;;
esac
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
LOCAL="$HERE/$OUT"; REMOTE_ART=/root/rift-art/$PY
mkdir -p "$LOCAL"
(cd "$REPO" && COPYFILE_DISABLE=1 tar czf - --exclude=.git --exclude=datasets --exclude=artifacts --exclude=docs \
   --exclude=__pycache__ --exclude='*.pyc' --exclude=.venv . 2>/dev/null) \
 | /tmp/vm.sh 'rm -rf /root/rift-p1b && mkdir -p /root/rift-p1b && tar xzf - -C /root/rift-p1b 2>/dev/null'
/tmp/vm.sh "modprobe sch_prio; modprobe sch_netem; modprobe cls_u32; modprobe veth; modprobe bridge; rm -rf $REMOTE_ART; mkdir -p $REMOTE_ART"
set +e
/tmp/vm.sh "cd /root/rift-p1b && date -u +%FT%TZ > $REMOTE_ART/started.txt && RIFT_RUN_LINUX_NETNS=1 RIFT_ARTIFACT_DIR=$REMOTE_ART PYTHONPATH=. $VENV/bin/python -m pytest tests/integration/test_linux_netns.py tests/integration/test_linux_netns_p1b.py -v -rs -p no:cacheprovider ${*:-} > $REMOTE_ART/pytest.log 2>&1; echo \$? > $REMOTE_ART/rc.txt; date -u +%FT%TZ > $REMOTE_ART/finished.txt"
scp -q -r -o ControlPath=/tmp/sshcm/zl "root@zUnderstandtest1s390X1.fyre.ibm.com:$REMOTE_ART/." "$LOCAL/"
tail -3 "$LOCAL/pytest.log"; echo "rc=$(cat "$LOCAL/rc.txt")"
