"""Label-free decision features built from the frozen v4 outputs (conf vector from ``rank`` + gate quantities from ``extract_features``).

A *record* is a dict with: ``system``, ``ranking`` (list), ``conf`` (list of 9 floats or None), ``gates`` (dict with fci, n_nodes, n_div_all,
n_edges, n_forbidden, cands[]) -- exactly what scripts/v4_1_extract_features.py caches and scripts/v4_1_run.py computes online.
Nothing here reads ground truth.
"""
from __future__ import annotations

import math
from typing import Any, List, Mapping, Optional

from src.rift.attribution_v4.pipeline import FEATURE_NAMES as BASE_NAMES

EXT_NAMES = ("fci_ok", "log_n_div_all", "log_n_nodes", "anc1", "desc1", "dA", "n_close")
CLOSE_S = 30.0          # a-priori window (seconds) for "another candidate diverges almost as early as the top-1"
FEATURE_SETS = {"base": tuple(BASE_NAMES), "ext": tuple(BASE_NAMES) + EXT_NAMES}


def feature_vector(rec: Mapping[str, Any], feature_set: str) -> Optional[List[float]]:
    conf = rec.get("conf")
    if conf is None:
        return None
    x = [float(v) for v in conf]
    if feature_set == "base":
        return x
    g = rec.get("gates") or {}
    cands = g.get("cands") or []
    top = next((c for c in cands if rec.get("ranking") and c["service"] == rec["ranking"][0]), None)
    others = [c for c in cands if c is not top]
    logA = lambda c: math.log1p(c["A"])
    dA = (logA(top) - max(logA(c) for c in others)) if (top and others) else 0.0
    n_close = sum(1 for c in others if top and c["t_star"] <= top["t_star"] + CLOSE_S)
    x += [float(g.get("fci") == "OK"), math.log1p(g.get("n_div_all", 0)), math.log1p(g.get("n_nodes", 0)),
          float(top["anc"]) if top else 0.0, float(top["desc"]) if top else 0.0, float(dA), float(n_close)]
    return x
