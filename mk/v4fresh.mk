# Fresh-data (RE3) reproduction target.  Add to the top-level Makefile:   include mk/v4fresh.mk
# make reproduce-v4-fresh [OUT=artifacts/v4_fresh/reproduced] [PY=python3]
# Regenerates analysis tables, docs/RESULTS_FRESH.md, figures and the lambda note from artifacts/v4_fresh/per_case only, aborts if those
# artifacts are missing, then compares sha256 of the regenerated tables with the committed ones.
V4FRESH_OUT ?= artifacts/v4_fresh/reproduced
.PHONY: reproduce-v4-fresh
reproduce-v4-fresh:
	bash scripts/reproduce_v4_fresh.sh $(V4FRESH_OUT)
