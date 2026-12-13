"""Optional topology prior for RIFT v4: forbid PAG adjacency between services that do not communicate.

EXTERNAL KNOWLEDGE.  The call graphs in topology/{ob,ss,tt}.json are NOT derived from RCAEval data; they come from the public
code/manifests of the systems (URLs and commit ids are in each JSON under "sources"):
  * Online Boutique  https://github.com/GoogleCloudPlatform/microservices-demo (kubernetes-manifests/*.yaml, *_ADDR env vars)
  * Sock Shop        https://github.com/microservices-demo/microservices-demo (+ orders repo config); partly from the published diagram
  * Train Ticket     https://github.com/FudanSELab/train-ticket (static extraction of inter-service hostnames; partial)
Semantics: undirected communication. Data-store / helper columns map to their owner service by name rule; unmappable columns
(node-exporter IPs, truncated prefixes, "open_nodes") are never constrained.  Two KEPT services a,b are forbidden to be adjacent
unless the call graph has a path a..b whose intermediates are all NOT kept (dropped by the prefilter), because a dropped
mediator leaves them marginally dependent.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

import networkx as nx

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topology")
_IP = re.compile(r"^\d+-\d+-\d+-\d+-\d+$")


def system_of_case_id(case_id: str) -> str:
    return case_id.split("_", 1)[0].lower()


@lru_cache(maxsize=8)
def load_topology(system: str) -> Dict:
    with open(os.path.join(_DIR, f"{system.lower()}.json")) as fh:
        return json.load(fh)


def owner_of(system: str, node: str) -> Optional[str]:
    """Owning call-graph service of a metric-prefix node, or None if unmappable (then nothing is forbidden for it)."""
    topo = load_topology(system)
    g_nodes = {n for e in topo["edges"] for n in e}
    if node in topo["open_nodes"] or _IP.match(node):
        return None
    node = topo["aliases"].get(node, node)
    if node in g_nodes:
        return node
    m = re.match(r"^(ts-.+)-(mongo|mysql)$", node)
    if m and f"{m.group(1)}-service" in g_nodes:
        return f"{m.group(1)}-service"
    return None


def _graph(system: str) -> nx.Graph:
    g = nx.Graph()
    g.add_edges_from(tuple(e) for e in load_topology(system)["edges"])
    return g


def forbidden_pairs(system: str, kept: Iterable[str], max_mediators: Optional[int] = None) -> Set[FrozenSet[str]]:
    """Pairs of KEPT nodes that may not be adjacent. A node pair is allowed if unmappable, same owner, owners adjacent,
    or connected through a path whose intermediates are all non-kept owners (at most max_mediators of them; None = any)."""
    kept = sorted(kept)
    g = _graph(system)
    own = {n: owner_of(system, n) for n in kept}
    kept_owners = {o for o in own.values() if o}
    out: Set[FrozenSet[str]] = set()
    for i, a in enumerate(kept):
        for b in kept[i + 1:]:
            oa, ob = own[a], own[b]
            if oa is None or ob is None or oa == ob or g.has_edge(oa, ob):
                continue
            h = g.subgraph([n for n in g.nodes if n not in kept_owners or n in (oa, ob)])
            if oa in h and ob in h and nx.has_path(h, oa, ob) and (
                    max_mediators is None or nx.shortest_path_length(h, oa, ob) <= max_mediators + 1):
                continue                      # linked via dropped mediators only
            out.add(frozenset((a, b)))
    return out


def apply_forbidden(adj: "np.ndarray", variables: List[str], forbidden: Set[FrozenSet[str]]) -> "np.ndarray":
    """Remove forbidden adjacencies from a causal-learn PAG matrix (both marks zeroed)."""
    adj = adj.copy()
    idx = {v: i for i, v in enumerate(variables)}
    for pair in forbidden:
        a, b = tuple(pair)
        if a in idx and b in idx:
            adj[idx[a], idx[b]] = 0
            adj[idx[b], idx[a]] = 0
    return adj
