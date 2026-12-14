"""RIFT v4 core pipeline (observational; no do() on RCAEval).

Stage 1 ``extract_features(obs, system, cfg, drift_fn)`` (expensive: EBD + FCI) -> per-candidate feature table.
Stage 2 ``rank(features, w)`` (cheap) -> ranked owner services + label-free confidence features for abstention.
Never reads ground truth or the fault label; only ``obs`` (adapter output) and the system tag.

Candidate = a node that passes EBD R1 and maps to a call-graph service (infrastructure columns such as node-exporter IPs, ``main``,
``PassthroughCluster`` are not candidates); *-db/*-mongo nodes are folded into their owner service (earliest-diverging member).
Per-candidate evidence: t_star (earliest persistent divergence), anomaly score A, PAG descendants/ancestors among the other
diverging candidates (from the FCI PAG on the prefiltered nodes, optionally with topology-forbidden adjacencies removed).
"""
from __future__ import annotations

import dataclasses
import signal
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

import numpy as np

from src.rift.attribution_v3 import pag_semantics as ps
from src.rift.attribution_v4 import prefilter as PF
from src.rift.attribution_v4 import topology as TP
from src.rift.evaluation.rift_v2 import _wide_for_fci
from src.rift.fci.fci_runner import run_fci

SEED = 7
ALPHA = 0.05


def identity_drift(obs: Mapping[str, Any]) -> Mapping[str, Any]:
    """Default hook for drift correction (p2int's drift.py may supply a replacement): obs -> obs."""
    return obs


@dataclass(frozen=True)
class V4Config:
    k: int = 15                 # prefilter size (dev-tuned)
    topology: bool = False      # topology prior on/off
    topo_mediators: int = 1     # allow adjacency across at most this many DROPPED mediator services
    alpha: float = ALPHA
    seed: int = SEED
    fci_timeout_s: int = 240    # FCI wall-clock cap; on timeout candidates are ranked without PAG evidence
    prefilter: bool = True      # False = V3-style cap (top-k by max post-window z) instead of the EBD R1 top-k
    drift: bool = False         # drift_fn hook: remove the pre-window trend (drift.drift_correct) before everything else
    fci_robust: bool = False    # drop constant / near-duplicate columns before FCI (avoids singular-matrix failures)

    @property
    def feat_id(self) -> str:
        return (f"k{self.k}_topo{int(self.topology)}" + ("" if self.prefilter else "_pf0") + ("_dr1" if self.drift else "")
                + ("_fr1" if self.fci_robust else ""))


@dataclass(frozen=True)
class RankWeights:
    w_t: float = 1.0
    w_a: float = 0.0
    w_d: float = 0.0

    @property
    def wid(self) -> str:
        return f"wt{self.w_t:g}_wa{self.w_a:g}_wd{self.w_d:g}"


def drift_obs(obs: Mapping[str, Any], method: str = "robust") -> Mapping[str, Any]:
    """Drift hook backed by drift.drift_correct: per node, remove the linear/Theil-Sen trend of the pre-incident window
    (anchored at the incident start), then recompute baseline_stats on the corrected pre window.  Label-free."""
    import pandas as pd
    from src.rift.attribution_v4.drift import drift_correct
    t0 = float(obs["incident_window"][0])
    eps = 1e-9                                           # rcaeval_adapter.STD_EPS
    metrics, stats = {}, {}
    for s, df in obs["metrics"].items():
        try:
            ser = pd.Series(df["value"].to_numpy(float), index=df["time"].to_numpy(float))
            new = df.copy()
            new["value"] = np.asarray(drift_correct(ser, t0, method), float)
        except ValueError:                               # < 3 pre samples: leave untouched
            new = df
        metrics[s] = new
        ref = new.loc[new["time"] < t0, "value"]
        if s in obs["baseline_stats"] and len(ref) >= 2:
            stats[s] = {"mean": float(ref.mean()), "std": float(ref.std(ddof=1) + eps)}
        elif s in obs["baseline_stats"]:
            stats[s] = obs["baseline_stats"][s]
    out = dict(obs)
    out["metrics"], out["baseline_stats"] = metrics, stats
    return out


def _prune_wide(wide):
    """Drop zero-variance columns and columns with |corr| > 0.999 to an already kept column."""
    cols = [c for c in wide.columns if float(wide[c].std()) > 1e-12]
    corr = wide[cols].corr().abs()
    kept: List[str] = []
    for c in cols:
        if all(corr.loc[c, k] <= 0.999 for k in kept):
            kept.append(c)
    return wide[kept] if len(kept) >= 2 else None


def extract_features(obs: Mapping[str, Any], system: str, cfg: V4Config,
                     drift_fn: Callable[[Mapping[str, Any]], Mapping[str, Any]] = identity_drift) -> Dict[str, Any]:
    if cfg.drift:
        obs = drift_obs(obs)
    obs = drift_fn(obs)
    tab = PF.r1_table(obs)
    keep = PF.ebd_topk(obs, cfg.k, system) if cfg.prefilter else PF.v3_cap_topk(obs, cfg.k, system)
    sub = PF.restrict(obs, keep)
    out: Dict[str, Any] = {"system": system, "cfg": dataclasses.asdict(cfg), "n_nodes": len(obs["metrics"]), "kept": keep,
                           "fci": "SKIPPED", "n_forbidden": 0, "n_edges": 0, "cands": []}
    marked = None
    wide = _wide_for_fci(sub["metrics"])
    if wide is not None and cfg.fci_robust:
        wide = _prune_wide(wide)
    if wide is None:
        out["fci"] = "INSUFFICIENT_SAMPLES"
    else:
        class _FciTimeout(Exception):
            pass

        def _raise(*_):
            raise _FciTimeout()
        old = None
        try:
            if cfg.fci_timeout_s > 0:
                old = signal.signal(signal.SIGALRM, _raise)
                signal.alarm(cfg.fci_timeout_s)
            pag = run_fci(wide, alpha=cfg.alpha, max_variables=max(cfg.k, wide.shape[1]), seed=cfg.seed)
            adj = pag.adjacency_matrix
            if cfg.topology:
                forb = TP.forbidden_pairs(system, pag.variables, cfg.topo_mediators)
                out["n_forbidden"] = len(forb)
                adj = TP.apply_forbidden(adj, list(pag.variables), forb)
            marked = ps.decode_marks(list(pag.variables), adj)
            out["fci"] = "OK"
            out["n_edges"] = len(marked.edges())
        except _FciTimeout:
            out["fci"] = "TIMEOUT"
        except Exception as exc:  # noqa: BLE001
            out["fci"] = f"ERR:{type(exc).__name__}"
        finally:
            if old is not None:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, old)
    # candidates: R1-pass kept nodes with a service owner, folded to owner
    best: Dict[str, str] = {}
    for n in keep:
        if n not in tab or not tab[n][0]:
            continue
        o = TP.owner_of(system, n)
        if o is None:
            continue
        if o not in best or (tab[n][1], -tab[n][2], n) < (tab[best[o]][1], -tab[best[o]][2], best[o]):
            best[o] = n
    div_nodes = [best[o] for o in sorted(best)]
    for o in sorted(best):
        n = best[o]
        desc = anc = 0
        if marked is not None and n in marked.variables:
            for m in div_nodes:
                if m == n or m not in marked.variables:
                    continue
                if ps.classify_relation(marked, n, m) in (ps.DIRECTED_ANCESTOR, ps.POSSIBLE_ANCESTOR):
                    desc += 1
                if ps.classify_relation(marked, m, n) == ps.DIRECTED_ANCESTOR:
                    anc += 1
        out["cands"].append({"service": o, "node": n, "t_star": tab[n][1], "A": tab[n][2], "desc": desc, "anc": anc})
    out["n_div_all"] = int(sum(1 for v in tab.values() if v[0]))
    return out


FEATURE_NAMES = ("s1", "margin", "tgap", "logA1", "n_div", "desc_net1", "t_is_min", "sys_ob", "sys_ss")


def rank(feat: Mapping[str, Any], w: RankWeights = RankWeights()) -> Dict[str, Any]:
    """Pure function of the feature table. Returns ranking (service list) and confidence feature vector."""
    cands = list(feat["cands"])
    if not cands:
        return {"ranking": [], "conf": None}
    ts = np.array([c["t_star"] for c in cands], float)
    A = np.array([np.log1p(c["A"]) for c in cands], float)
    span = max(ts.max() - ts.min(), 10.0)
    n = len(cands)
    net = np.array([(c["desc"] - c["anc"]) / max(1, n - 1) for c in cands], float)
    tn = -(ts - ts.min()) / span
    an = (A - A.min()) / (A.max() - A.min() + 1e-9)
    s = w.w_t * tn + w.w_a * an + w.w_d * net
    order = sorted(range(n), key=lambda i: (-s[i], ts[i], cands[i]["service"]))
    i1 = order[0]
    i2 = order[1] if n > 1 else None
    s2 = s[i2] if i2 is not None else s[i1] - 1.0           # a sole candidate gets a full-unit margin
    t2 = ts[i2] if i2 is not None else ts[i1] + 60.0
    conf = [float(s[i1]), float(s[i1] - s2), float(t2 - ts[i1]), float(A[i1]), float(n),
            float(net[i1]), float(ts[i1] <= ts.min() + 1e-9),
            float(feat.get("system") == "ob"), float(feat.get("system") == "ss")]
    return {"ranking": [cands[i]["service"] for i in order], "conf": conf}
