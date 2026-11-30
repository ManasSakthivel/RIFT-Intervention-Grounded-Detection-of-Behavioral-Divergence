#!/usr/bin/env python3
"""Pre-data sanity probe (SYNTHETIC dev scenarios only, no RE1 data): what does frozen V3 do when every intervention is refused?

Referenced by docs/EXTERNAL_EVAL_PLAN.md §2. Run from repo root:  python scripts/external_v3_noint_probe.py
Result recorded at freeze time: 60 dev scenarios -> 0 attributions, 45 reached the first intervention request, 15 abstained earlier
(7 INSUFFICIENT_SAMPLES, 6 INSUFFICIENT_BASELINE, 1 NO_CANDIDATES, 1 SOLE_DIVERGENCE_NO_CORROBORATION).
"""
import collections
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
for _p in (str(REPO), str(REPO / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from src.rift.attribution_v3.rift_v3 import run_v3  # noqa: E402
from src.rift.evaluation.dataset_registry_v2 import load_v2  # noqa: E402
from src.rift.scenarios import simulator as sim  # noqa: E402


class NoInterventionAllowed(Exception):
    pass


def main() -> None:
    c = collections.Counter()
    first_ok = 0
    scs = load_v2("dev").scenarios[:60]
    for sc in scs:
        o = sim.observe(sc)
        seen = []

        def iv(x, ys, s):
            seen.append(x)
            raise NoInterventionAllowed()

        try:
            out = run_v3(o, iv, sc["scenario_id"], int(sc["seed"]))
            c[("ABSTAIN" if out.abstained else "ATTRIBUTION", out.abstention_reason)] += 1
        except NoInterventionAllowed:
            c["REACHED_INTERVENTION_REQUEST"] += 1
            first_ok += seen[0] in set(sc["ground_truth"].get("roots", []))
    print(dict(c))
    print("first requested target is a true root:", first_ok, "of", len(scs))


if __name__ == "__main__":
    main()
