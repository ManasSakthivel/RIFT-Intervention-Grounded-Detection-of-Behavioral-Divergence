#!/usr/bin/env bash
# Reproduce the isolated RCAEval environment used for the external-eval baselines
# (BARO, CIRCA, E-Diagnosis).  macOS arm64, Python 3.14 (the RCAEval README default).
#
#   RCAEval source : https://github.com/phamquiluan/RCAEval @ 3c3e25f3f50a511beb777117b63ead4acb8fdf5a (v1.12.3)
#   install        : pip install -e "<src>[core]"   ("core" extra = everything except torch; torch is only needed
#                    by causalrca/run/mscred/cmlp_pagerank, none of which is a pre-registered comparator)
#
# Override locations with RCAEVAL_SRC / RCAEVAL_ENV / RCAEVAL_PY_BASE.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"                      # .../rift-eval
SRC="${RCAEVAL_SRC:-$ROOT/rcaeval-src}"
ENV_DIR="${RCAEVAL_ENV:-$ROOT/rcaeval-env}"
PY_BASE="${RCAEVAL_PY_BASE:-/opt/homebrew/bin/python3.14}"
COMMIT="3c3e25f3f50a511beb777117b63ead4acb8fdf5a"

if [ ! -d "$SRC/.git" ]; then
  git clone https://github.com/phamquiluan/RCAEval.git "$SRC"
fi
git -C "$SRC" fetch --depth 1 origin "$COMMIT" 2>/dev/null || true
git -C "$SRC" checkout --quiet "$COMMIT"

"$PY_BASE" -m venv "$ENV_DIR"
"$ENV_DIR/bin/python" -m pip install --quiet --upgrade pip
# scikit-network has no cp314 wheel on PyPI -> built from source (needs Xcode CLT compiler)
"$ENV_DIR/bin/python" -m pip install -e "$SRC[core]"

# smoke-import: the three pre-registered baselines must be importable
"$ENV_DIR/bin/python" -W ignore - <<'EOF'
import RCAEval.e2e as e
missing = [m for m in ("baro", "circa", "e_diagnosis") if not hasattr(e, m)]
assert not missing, f"missing RCAEval methods: {missing}"
print("RCAEval env OK:", [m for m in ("baro", "circa", "e_diagnosis")])
EOF
