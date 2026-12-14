#!/usr/bin/env bash
# Regenerate the v4 RE2 / live analysis tables and docs/RESULTS_FOR_PAPER.md from the per-case artifacts only
# (no method is run; no RE2 or live testbed needed), into OUT (default artifacts/v4/reproduced), then diff the key
# outputs against the committed copies.   Usage: bash scripts/reproduce_v4.sh [OUT]     (or: make reproduce-v4 [OUT=dir])
# Needs: Python 3.11 with numpy/matplotlib (PY=/path/to/python; default /root/testproj/py311/bin/python) and the per-case
# artifact trees artifacts/v4/test/ and artifacts/v4/live/matrix/ (tracked in git; if absent, symlink them from the
# original checkout, e.g. ln -s /root/testproj/rift/artifacts/v4/test artifacts/v4/test).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
REPO=$PWD
OUT=${1:-${OUT:-artifacts/v4/reproduced}}
PY=${PY:-/root/testproj/py311/bin/python}
[ -x "$PY" ] || PY=python3
A=artifacts/v4
for d in "$A/test/v4" "$A/live/matrix/arms_scored.jsonl" "$A/analysis/test" "$A/environment.json"; do
  [ -e "$d" ] || { echo "missing $d: the per-case artifact tree is required (see header)" >&2; exit 2; }
done
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd); export V4_OUT=$OUT
rm -rf "$OUT/analysis" "$OUT/live" "$OUT/report" "$OUT/RESULTS_FOR_PAPER.md" "$OUT/CLAIMS.md" "$OUT/PROVENANCE.txt"
mkdir -p "$OUT/analysis/test" "$OUT/analysis/test_extra" "$OUT/analysis/test_selective" "$OUT/report/figs" "$OUT/live/analysis/confirmatory"

echo "== live analysis (scripts/v4_live_analyze.py, v4_hc_mcnemar.py, v4_live_arm_breakdown.py)"
"$PY" scripts/v4_live_analyze.py "$A/live/matrix" --out "$OUT/live/analysis/confirmatory" >/dev/null
"$PY" scripts/v4_hc_mcnemar.py >/dev/null
"$PY" scripts/v4_live_arm_breakdown.py >/dev/null
HCP=$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["p_one_sided_int_gt_obs"])' "$OUT/live/analysis/confirmatory/hc_mcnemar.json")
echo "H-C one-sided p from hc_mcnemar.json: $HCP"

echo "== main RE2 table (scripts/v4_analyze.py --split test --hc-p $HCP)"
"$PY" scripts/v4_analyze.py --split test --hc-p "$HCP" --out-dir "$OUT/analysis/test" >/dev/null

echo "== extra analyses (v4_extra_analysis.py, v4_abstention_breakdown.py)"
"$PY" scripts/v4_extra_analysis.py >/dev/null
"$PY" scripts/v4_abstention_breakdown.py >/dev/null
echo "== EXPLORATORY selective-prediction analysis, config counts, figures (v4_selective_prediction.py, v4_config_counts.py, v4_make_figs.py)"
"$PY" scripts/v4_selective_prediction.py >/dev/null
"$PY" scripts/v4_config_counts.py >/dev/null
"$PY" scripts/v4_make_figs.py >/dev/null

echo "== docs/RESULTS_FOR_PAPER.md (scripts/v4_make_results_md.py)"
"$PY" scripts/v4_make_results_md.py --gen "$OUT" --art "$A" --out "$OUT/RESULTS_FOR_PAPER.md" --claims-out "$OUT/CLAIMS.md"

echo "== provenance"
{
  echo "# data and artifact hashes recorded by reproduce_v4.sh"
  DS=${V4_DATA_SUMS:-/root/testproj/data/SHA256SUMS}
  if [ -f "$DS" ]; then echo "data/SHA256SUMS  $(sha256sum "$DS" | cut -d' ' -f1)  ($(wc -l <"$DS") lines)"; else echo "data/SHA256SUMS  not available"; fi
  for t in "$A/test" "$A/live/matrix"; do
    echo "tree $t  $(cd "$t" && find . -type f | LC_ALL=C sort | while read -r f; do printf '%s\t%s\n' "${f#./}" "$(sha256sum "$f" | cut -d' ' -f1)"; done | sha256sum | cut -d' ' -f1)  ($(find "$t" -type f | wc -l) files)"
  done
  echo "artifacts/v4/environment.json  $(sha256sum "$A/environment.json" | cut -d' ' -f1)"
  echo "artifacts/v4/freeze_hashes.json  $(sha256sum "$A/freeze_hashes.json" | cut -d' ' -f1)"
  echo "git HEAD  $(git rev-parse HEAD 2>/dev/null || echo n/a)"
} | tee "$OUT/PROVENANCE.txt"

echo "== diff against committed outputs"
fail=0
cmp_f() { if [ -f "$2" ] && diff -q "$1" "$2" >/dev/null; then echo "  OK    $2"; else echo "  DIFF  $2"; fail=1; fi; }
for f in main_table.csv paired.csv per_system.csv per_fault.csv curves.csv confirmatory.json results.json report.md; do cmp_f "$A/analysis/test/$f" "$OUT/analysis/test/$f"; done
for f in common_circa_table.csv common_circa_paired_U.csv paired_vs_baro_sweep.csv paired_vs_baro_breakeven.csv paired_vs_baro_per_case.csv method_inventory.csv abstention_breakdown.csv abstention_breakdown.md report.md; do cmp_f "$A/analysis/test_extra/$f" "$OUT/analysis/test_extra/$f"; done
cmp_f "$A/analysis/test_extra/config_counts.csv" "$OUT/analysis/test_extra/config_counts.csv"
for f in selective_table.csv risk_coverage_curves.csv paired_v4_minus.csv single_operating_points.csv util_vs_lambda.csv calibrated_baro_construction.json report.md; do cmp_f "$A/analysis/test_selective/$f" "$OUT/analysis/test_selective/$f"; done
for f in summary.json hc_mcnemar.json hc_mcnemar.md; do cmp_f "$A/live/analysis/confirmatory/$f" "$OUT/live/analysis/confirmatory/$f"; done
for f in arm_breakdown.csv arm_breakdown.md; do cmp_f "$A/live/$f" "$OUT/live/$f"; done
cmp_f docs/RESULTS_FOR_PAPER.md "$OUT/RESULTS_FOR_PAPER.md"
cmp_f docs/CLAIMS.md "$OUT/CLAIMS.md"
# figures (report/figs) are regenerated into $OUT/report/figs but not byte-compared (matplotlib output is not guaranteed byte-stable)
# live summary.md: informational only
if [ $fail -ne 0 ]; then echo "MISMATCH: reproduced outputs differ from the committed ones" >&2; exit 1; fi
echo "ALL KEY OUTPUTS MATCH the committed ones"
