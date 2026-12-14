"""EBD top-k prefilter (v4 component a).

Units: the repo adapter aggregates the 23-1445 raw metric columns into per-service series (13-75 nodes; column prefix = service).
The prefilter ranks these nodes with the repo EBD R1 primitive (persistent |z|>theta divergence; R1 does not depend on a PAG, so an
empty PAG is passed) and keeps the top k, ALWAYS plus the fixed label-free KPI/entry nodes of the system (frontend / front-end /
ts-ui-dashboard).  Ranking key: R1-pass first, then earliest t_star, then larger anomaly score, then name.  k<=max FCI size, so FCI
never raises SubgraphTooLargeError.  Never reads ground truth.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence, Tuple

from src.rift.ebd.ebd import compute_ebd
from src.rift.fci.fci_runner import PAGResult

KPI_NODES = {"ob": ("frontend",), "ss": ("front-end",), "tt": ("ts-ui-dashboard",)}
THETA_DETECT, THETA_PERSIST, DELTA_T = 3.0, 2, 10.0


def r1_table(obs: Mapping[str, Any]) -> Dict[str, Tuple[bool, float, float]]:
    """node -> (r1_pass, t_star, anomaly_score) via repo EBD."""
    usable = {s: df for s, df in obs["metrics"].items() if s in obs["baseline_stats"]}
    if not usable:
        return {}
    empty = PAGResult(variables=sorted(usable), edges=[])
    res = compute_ebd(metrics=usable, baselines=obs["baseline_stats"], pag_result=empty,
                      incident_window=obs["incident_window"], delta_t=DELTA_T, theta_detect=THETA_DETECT,
                      theta_persist=THETA_PERSIST, max_gap_windows=1)
    return {e.service_id: (bool(e.r1_pass), float(e.t_star), float(e.anomaly_score)) for e in res}


def ebd_topk(obs: Mapping[str, Any], k: int, system: str) -> List[str]:
    tab = r1_table(obs)
    keys = sorted(tab, key=lambda s: (not tab[s][0], tab[s][1] if tab[s][0] else float("inf"), -tab[s][2], s))
    # nodes without an R1 result are padded after, ranked by peak |z| (so FCI still sees k nodes)
    rest = []
    for s, df in obs["metrics"].items():
        if s not in tab and s in obs["baseline_stats"]:
            st = obs["baseline_stats"][s]
            rest.append((-float(((df["value"] - st["mean"]).abs() / st["std"]).max()), s))
    keys += [s for _, s in sorted(rest)]
    kpis = [s for s in KPI_NODES.get(system, ()) if s in obs["metrics"]]
    keep = list(kpis)
    for s in keys:
        if len(keep) >= max(k, len(kpis)):
            break
        if s not in keep:
            keep.append(s)
    return sorted(keep)


def restrict(obs: Mapping[str, Any], keep: Sequence[str]) -> Dict[str, Any]:
    ks = set(keep)
    out = dict(obs)
    out["metrics"] = {s: d for s, d in obs["metrics"].items() if s in ks}
    out["baseline_stats"] = {s: v for s, v in obs["baseline_stats"].items() if s in ks}
    out["services"] = sorted(ks)
    return out


def v3_cap_topk(obs: Mapping[str, Any], k: int, system: str) -> List[str]:
    """Prefilter OFF arm: V3-style cap (Amendment 1.2: top-k by max post-window z, ties by name), plus the KPI nodes."""
    sc = []
    for s, df in obs["metrics"].items():
        st = obs["baseline_stats"].get(s)
        post = df[df["time"] >= obs["incident_window"][0]]
        sc.append((float("inf") if st is None or post.empty else -float(((post["value"] - st["mean"]) / st["std"]).max()), s))
    sc.sort()
    kpis = [s for s in KPI_NODES.get(system, ()) if s in obs["metrics"]]
    keep = list(kpis)
    for _, s in sc:
        if len(keep) >= max(k, len(kpis)):
            break
        if s not in keep:
            keep.append(s)
    return sorted(keep)
