#!/usr/bin/env bash
# Regenerate the fresh-data (RE3) analysis from the per-case artifacts only (no method is run): analysis tables, docs/RESULTS_FRESH.md,
# figures, the lambda figure + note, into OUT (default artifacts/v4_fresh/reproduced); then compare sha256 of the regenerated tables with the
# committed ones (artifacts/v4_fresh/analysis/**.csv|json, docs/RESULTS_FRESH.md, docs/LAMBDA_NOTE.md).  Figures are not byte-compared.
#   bash scripts/reproduce_v4_fresh.sh [OUT]      (or: make reproduce-v4-fresh, see mk/v4fresh.mk)
# Needs python3 with numpy/matplotlib (PY=/path/to/python) and artifacts/v4_fresh/per_case/<LABEL>/*.json (+ artifacts/v4/test for the RE2 panels).
# Set ALLOW_NO_COMMITTED=1 to regenerate when no committed tables exist yet (verification is then skipped, not passed).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
FRESH=${V4FRESH_DIR:-artifacts/v4_fresh}     # overridable only for testing on a stand-in tree
DOCS=${V4FRESH_DOCS:-docs}
PC=$FRESH/per_case
OUT=${1:-${OUT:-$FRESH/reproduced}}
PY=${PY:-python3}
export PYTHONPATH=$PWD OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1

if [ ! -d "$PC" ] || [ -z "$(find "$PC" -mindepth 2 -maxdepth 2 -name '*.json' 2>/dev/null | head -1)" ]; then
  echo "ABORT: per-case artifacts missing: $PC/<LABEL>/<case_id>.json not found (run the fresh-data evaluation first)" >&2; exit 2
fi
[ -d "$PC/v4" ] || { echo "ABORT: $PC/v4 (frozen v4 per-case records) is missing" >&2; exit 2; }
case "$OUT" in "$FRESH"/analysis|"$FRESH"/analysis/*) echo "ABORT: OUT must not be the committed analysis directory" >&2; exit 2;; esac

rm -rf "$OUT"; mkdir -p "$OUT"
echo "== analysis (scripts/v4fresh_analyze.py)"
"$PY" scripts/v4fresh_analyze.py --root "$FRESH" --out "$OUT/analysis" >/dev/null
echo "== docs/RESULTS_FRESH.md (scripts/v4fresh_make_results_md.py)"
"$PY" scripts/v4fresh_make_results_md.py --root "artifacts/v4_fresh/per_case" --analysis "$OUT/analysis" --out "$OUT/RESULTS_FRESH.md"
echo "== figures (scripts/v4fresh_figs.py)"
"$PY" scripts/v4fresh_figs.py --root "$FRESH" --analysis "$OUT/analysis" --outdir "$OUT/figs" --re2-root artifacts/v4/test
echo "== lambda figure and note (scripts/v4fresh_lambda.py)"
"$PY" scripts/v4fresh_lambda.py --roots "RE2=artifacts/v4/test,RE3=$FRESH" --out "$OUT/lambda" --note "$OUT/LAMBDA_NOTE.md"

echo "== sha256 of the regenerated tables"
( cd "$OUT/analysis" && find . -type f \( -name '*.csv' -o -name '*.json' -o -name '*.md' \) | LC_ALL=C sort | while read -r f; do printf '%s  %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "analysis/${f#./}"; done ) > "$OUT/TABLES.sha256"
for f in RESULTS_FRESH.md LAMBDA_NOTE.md; do printf '%s  %s\n' "$(sha256sum "$OUT/$f" | cut -d' ' -f1)" "$f" >> "$OUT/TABLES.sha256"; done
wc -l < "$OUT/TABLES.sha256" | xargs echo "tables hashed:"

echo "== compare with the committed tables"
if [ ! -d "$FRESH/analysis" ] && [ ! -f "$DOCS/RESULTS_FRESH.md" ]; then
  if [ "${ALLOW_NO_COMMITTED:-0}" = 1 ]; then echo "NOTE: no committed tables to compare (ALLOW_NO_COMMITTED=1): verification SKIPPED"; exit 0; fi
  echo "ABORT: no committed tables ($FRESH/analysis, docs/RESULTS_FRESH.md) to verify against; commit them or set ALLOW_NO_COMMITTED=1" >&2; exit 4
fi
fail=0
cmp_h() { # $1 regenerated, $2 committed
  if [ ! -f "$2" ]; then echo "  MISSING $2"; fail=1; return; fi
  if [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$(sha256sum "$2" | cut -d' ' -f1)" ]; then echo "  OK      $2"; else echo "  DIFF    $2"; fail=1; fi
}
while read -r h f; do
  case "$f" in
    analysis/*) cmp_h "$OUT/$f" "$FRESH/$f";;
    RESULTS_FRESH.md) cmp_h "$OUT/$f" "$DOCS/$f";;
    LAMBDA_NOTE.md) cmp_h "$OUT/$f" "$DOCS/$f";;
  esac
done < "$OUT/TABLES.sha256"
if [ $fail -ne 0 ]; then echo "MISMATCH: regenerated tables differ from the committed ones" >&2; exit 1; fi
echo "ALL TABLES MATCH the committed ones"
