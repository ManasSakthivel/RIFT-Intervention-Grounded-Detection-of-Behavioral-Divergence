"""Diagnosis arms evaluated on LIVE incidents (v4, H-C).  Pure functions over a run CSV (+ the probe log).

Arms (all see ONLY the collected service metrics of the run; the injected label is read by `score_arm` callers alone):
  A  OBS    frozen v4 pipeline (k=10, topology, weights 1/0.3/0, frozen calibrated abstainer) on pre + observe windows.
  B  INT    interventional v4 with concurrent control: top-K (K=3) candidates of A, cost-ordered (costs.py, measured
            costs), +50 ms latency probe on each candidate's egress (SafetyController + LinuxTcNetemBackend, isolated
            netns) while the persistent incident fault is on, effect on the other observed services via
            drift.control_arm_effect against a per-candidate concurrent untreated control; fixed combination rule below.
  C  ABSTAIN always abstains.
  D  baselines on live data: B0-EARLIEST (earliest |z|>=3 onset), BARO (RCAEval, py311 venv; skipped with a note if unavailable).

Live timeline (matrix --arms): pre -> fault on -> observe ('fault' phase) -> [A is computed online on pre+observe only]
  -> for each of <=K probes: base (no probe) -> probe on -> probe off/recover -> verify tc state == state right after
  fault on -> fault rollback -> post.  CSV phase tags: pre, fault, probe:<svc>:base|on|off, post.

Hypothesis space (identical for all arms): the 8 approved fault/probe targets TARGETS.  frontend / redis-cart / loadgen
are never injected and cannot be probed (SafetyController approved_targets).  The frontend is the KPI node: it is observed
in every window and used as a response outcome.

Interventional decision rule (FIXED before any live data; see docs/V4_LIVE_HARNESS.md):
  r_i = 1/rank_i in the candidate pool (A's ranking, then the remaining hypothesis services by A's observe-window anomaly score),
  top K;
  for each probed candidate X with a valid probe, outcome_s = rx-packet rate of service s relative to its mean in X's base
  window, s in O_X = (other top-K candidates) + frontend; response of s = DiD(outcome_s, outcome_control) from
  drift.control_arm_effect with CI excluding 0 and effect < 0 (closed-loop throughput drop); ev_X = #responding / |O_X|
  (0 when X's probe was not run / aborted).  Root causes propagate to services that depend on them, victims do not
  propagate to the root: S_X = r_X + ev_X, root = argmax S (ties: A's order).
  Answer iff A answered OR ev_top >= 2/3; else abstain.  If no probe ran, B = A.
Control for candidate X: a service unrelated to X (neither ancestor nor descendant), not in the top-K, with the smallest
observe-window anomaly score in A (label-free), ties alphabetical.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

_SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # <repo>/src
_REPO = os.path.dirname(_SRC)
for _p in (_REPO, _SRC):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from src.rift.attribution_v4 import costs as COSTS  # noqa: E402
from src.rift.attribution_v4 import pipeline as PL  # noqa: E402
from src.rift.attribution_v4.abstain import Abstainer  # noqa: E402
from src.rift.attribution_v4.drift import control_arm_effect  # noqa: E402

TARGETS = ["productcatalog", "currency", "cart", "checkout", "shipping", "payment", "email", "recommendation"]
CALLERS = {"productcatalog": ["frontend", "checkout", "recommendation"], "currency": ["frontend", "checkout"],
           "cart": ["frontend", "checkout"], "checkout": ["frontend"], "shipping": ["frontend", "checkout"],
           "payment": ["checkout"], "email": ["checkout"], "recommendation": ["frontend"]}
DOWNSTREAM = {"frontend": ["productcatalog", "currency", "cart", "recommendation", "shipping", "checkout"],
              "checkout": ["productcatalog", "shipping", "payment", "email", "currency", "cart"],
              "recommendation": ["productcatalog"], "cart": ["redis-cart"]}
LIVE2OB = {"frontend": "frontend", "productcatalog": "productcatalogservice", "currency": "currencyservice",
           "cart": "cartservice", "redis-cart": "redis-cart", "checkout": "checkoutservice",
           "shipping": "shippingservice", "payment": "paymentservice", "email": "emailservice",
           "recommendation": "recommendationservice"}
OB2LIVE = {v: k for k, v in LIVE2OB.items()}

INCIDENT_START = 100.0           # same re-basing as rcaeval_adapter
Z_CLIP, STD_EPS, THETA = 50.0, 1e-9, 3.0
K_PROBE = 3
PROBE_LATENCY_MS, PROBE_JITTER_MS = 50.0, 5.0
SETTLE_S = 4.0
FROZEN_ID = "k10_topo1_wt1_wa0.3_wd0_C0.1"
FROZEN_CFG = PL.V4Config(k=10, topology=True, fci_timeout_s=60)
FROZEN_W = PL.RankWeights(1.0, 0.3, 0.0)
COUNTERS = ["cpu_usage_usec", "nr_throttled", "throttled_usec", "oom_kill", "rx_bytes", "tx_bytes", "rx_packets",
            "tx_packets", "rx_drop", "tx_drop"]
GAUGES = ["mem_bytes"]
MAX_UNSAFE_RATE_FOR_PROBE = 0.2
# Arm-B evidence configuration (tuned once on live-dev, then frozen in artifacts/v4/live/frozen_live_config.json).
B_CFG = {"outcome": "rx-packets-rate", "z": 1.96, "settle_s": SETTLE_S, "on_max_s": None}
LIVE_ABSTAINER = os.path.join(_REPO, "artifacts", "v4", "live", "live_abstainer.json")


def descendants(s: str) -> set:
    out, stack = set(), [s]
    while stack:
        for d in DOWNSTREAM.get(stack.pop(), []):
            if d not in out:
                out.add(d)
                stack.append(d)
    return out


def related(a: str, b: str) -> bool:
    return b in descendants(a) or a in descendants(b)


def control_candidates(x: str) -> List[str]:
    return [t for t in TARGETS if t != x and not related(x, t)]


# ------------------------------------------------------------------------------------------- data adapter
def load_run(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    return df.sort_values("t", kind="stable").reset_index(drop=True)


def service_frames(df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    """Per service: DataFrame indexed by sample time with per-interval RATES of the cumulative counters, gauges, and (frontend only)
    the HTTP probe latency per path (forward filled) and failure indicator.  First sample of each run is dropped (no rate)."""
    out: Dict[str, pd.DataFrame] = {}
    probe = df[df["service"] == "_probe"]
    for svc, g in df[df["service"] != "_probe"].groupby("service"):
        g = g.drop_duplicates("t").set_index("t").sort_index()
        if len(g) < 3:
            continue
        dt = np.diff(g.index.to_numpy(float))
        cols = {}
        for c in COUNTERS:
            if c in g and g[c].notna().sum() >= 2:
                v = g[c].to_numpy(float)
                cols[c.replace("_", "-") + "-rate"] = np.diff(v) / np.maximum(dt, 1e-6)
        for c in GAUGES:
            if c in g and g[c].notna().any():
                cols[c.replace("_", "-")] = g[c].to_numpy(float)[1:]
        f = pd.DataFrame(cols, index=g.index[1:])
        f["phase"] = g["phase"].to_numpy()[1:]
        if svc == "frontend" and len(probe):
            for pth, pg in probe.groupby("probe_path"):
                s = pg.drop_duplicates("t").set_index("t")["probe_ms"].astype(float)
                f["probe-ms-" + str(pth).replace("_", "-")] = s.reindex(f.index.union(s.index)).sort_index().ffill().reindex(f.index)
            fail = probe.drop_duplicates("t").set_index("t")["probe_status"].astype(float)
            fail = ((fail < 200) | (fail >= 400)).astype(float)
            f["probe-fail"] = fail.reindex(f.index.union(fail.index)).sort_index().ffill().reindex(f.index)
        out[svc] = f
    return out


def build_obs(frames: Dict[str, pd.DataFrame], windows=("pre", "fault")) -> Optional[Dict[str, Any]]:
    """RCAEval-adapter style obs (per-service max |z| series; z from the pre window) on the 2 s live grid, incident re-based to 100.
    Uses only rows of phases `windows` (never probe rows).  Node names mapped to the Online Boutique topology names."""
    t0 = None
    for f in frames.values():
        r = f.index[f["phase"] == "fault"]
        if len(r):
            t0 = float(r.min()) if t0 is None else min(t0, float(r.min()))
    if t0 is None:
        return None
    metrics, stats = {}, {}
    for svc, f in frames.items():
        if svc not in LIVE2OB:
            continue
        sub = f[f["phase"].isin(windows)]
        pre = sub[sub["phase"] == "pre"].drop(columns="phase")
        post = sub.drop(columns="phase")
        keep = [c for c in post.columns if pre[c].notna().sum() >= 2 and float(pre[c].max()) != float(pre[c].min())]
        if not keep or len(pre) < 3:
            continue
        mu, sd = pre[keep].mean(), pre[keep].std(ddof=1) + STD_EPS
        z = ((post[keep] - mu) / sd).abs().clip(upper=Z_CLIP)
        v = z.max(axis=1, skipna=True).dropna()
        if len(v) < 3:
            continue
        name = LIVE2OB[svc]
        metrics[name] = pd.DataFrame({"time": INCIDENT_START + (v.index.to_numpy(float) - t0), "value": v.to_numpy(float)})
        ref = metrics[name].loc[metrics[name]["time"] < INCIDENT_START, "value"]
        if len(ref) >= 2:
            stats[name] = {"mean": float(ref.mean()), "std": float(ref.std(ddof=1) + STD_EPS)}
    if not metrics:
        return None
    import networkx as nx
    cg = nx.DiGraph()
    cg.add_nodes_from(sorted(metrics))
    last = max(float(d["time"].max()) for d in metrics.values())
    return {"metrics": metrics, "baseline_stats": stats, "call_graph": cg, "incident_window": (INCIDENT_START, last),
            "services": sorted(metrics), "t0": t0}


def load_abstainer(repo: str = _REPO, live: bool = False) -> Abstainer:
    if live and os.path.exists(LIVE_ABSTAINER):
        with open(LIVE_ABSTAINER) as fh:
            return Abstainer.from_json(json.load(fh)["abstainer"])
    p = os.path.join(repo, "artifacts", "v4", "calibration", FROZEN_ID, "calibration.json")
    with open(p) as fh:
        return Abstainer.from_json(json.load(fh)["abstainer"])


# ------------------------------------------------------------------------------------------- arm A / C / D
def observational(df: pd.DataFrame, abstainer: Optional[Abstainer] = None) -> Dict[str, Any]:
    """Arm A on a run CSV (pre + observe phases only)."""
    abstainer = abstainer or load_abstainer()
    res: Dict[str, Any] = {"arm": "A_OBS", "ranking": [], "answered": False, "predicted": None, "error": None,
                           "fci": None, "anom": {}}
    frames = service_frames(df)
    obs = build_obs(frames)
    if obs is None:
        res["error"] = "no_obs"
        return res
    for s, d in obs["metrics"].items():
        post = d[d["time"] >= INCIDENT_START]
        res["anom"][OB2LIVE[s]] = float(post["value"].max()) if len(post) else 0.0
    try:
        feat = PL.extract_features(obs, "ob", FROZEN_CFG)
    except Exception as e:  # noqa: BLE001
        res["error"] = f"{type(e).__name__}: {e}"
        return res
    res["fci"] = feat["fci"]
    hyp = {LIVE2OB[t] for t in TARGETS}
    feat = dict(feat, cands=[c for c in feat["cands"] if c["service"] in hyp])
    rk = PL.rank(feat, FROZEN_W)
    res["ranking"] = [OB2LIVE[s] for s in rk["ranking"]]
    res["conf"] = rk["conf"]
    if rk["conf"] is not None:
        res["abstain_score"] = abstainer.score(rk["conf"])
        res["answered"] = bool(abstainer.decide(rk["conf"]))
    res["predicted"] = res["ranking"][0] if (res["answered"] and res["ranking"]) else None
    return res


def always_abstain() -> Dict[str, Any]:
    return {"arm": "C_ABSTAIN", "ranking": [], "answered": False, "predicted": None}


def b0_earliest(df: pd.DataFrame) -> Dict[str, Any]:
    """B0-EARLIEST on live data: service whose per-service |z| series first reaches >=3 in the observe window; always answers."""
    res = {"arm": "D_B0_EARLIEST", "ranking": [], "answered": False, "predicted": None}
    obs = build_obs(service_frames(df))
    if obs is None:
        return res
    on = {}
    for s, d in obs["metrics"].items():
        if s not in OB2LIVE or OB2LIVE[s] not in TARGETS:
            continue
        st = obs["baseline_stats"].get(s)
        w = d[d["time"] >= INCIDENT_START]
        if st is None or w.empty:
            continue
        z = (w["value"] - st["mean"]).abs() / (st["std"] + 1e-9)
        a = w[z >= THETA]
        if not a.empty:
            on[OB2LIVE[s]] = float(a["time"].iloc[0])
    res["ranking"] = [s for _, s in sorted((t, s) for s, t in on.items())]
    res["answered"] = bool(res["ranking"])
    res["predicted"] = res["ranking"][0] if res["answered"] else None
    return res


def baro_wide(df: pd.DataFrame, out_csv: str) -> Optional[float]:
    """Write a RCAEval-style wide frame (time + <service>_<metric>) over the pre + observe windows; return inject_time."""
    frames = service_frames(df)
    parts, t0 = [], None
    for svc, f in frames.items():
        if svc not in TARGETS:
            continue
        sub = f[f["phase"].isin(("pre", "fault"))]
        if (sub["phase"] == "fault").any():
            t = float(sub.index[sub["phase"] == "fault"].min())
            t0 = t if t0 is None else min(t0, t)
        parts.append(sub.drop(columns="phase").rename(columns=lambda c, s=svc: f"{s}_{c}"))
    if not parts or t0 is None:
        return None
    wide = pd.concat(parts, axis=1).sort_index().ffill().fillna(0.0)
    wide.insert(0, "time", wide.index.to_numpy(float))
    wide.to_csv(out_csv, index=False)
    return t0


def baro(df: pd.DataFrame, py311: str = "/root/testproj/py311/bin/python", tmpdir: Optional[str] = None,
         runner=subprocess.run, timeout: int = 120) -> Dict[str, Any]:
    """BARO (RCAEval 1.12.3 implementation) via the py311 venv; returns skipped=True with a note if infeasible."""
    import tempfile
    res = {"arm": "D_BARO", "ranking": [], "answered": False, "predicted": None, "skipped": False, "note": None}
    if not os.path.exists(py311):
        res.update(skipped=True, note=f"py311 interpreter not found: {py311}")
        return res
    d = tmpdir or tempfile.mkdtemp(prefix="riftv4_baro_")
    wcsv = os.path.join(d, "wide.csv")
    t0 = baro_wide(df, wcsv)
    if t0 is None:
        res.update(skipped=True, note="no observe window")
        return res
    code = ("import sys,json,pandas as pd\nfrom RCAEval.e2e import baro\n"
            "d=pd.read_csv(sys.argv[1]); out=baro(d, float(sys.argv[2]), dataset='re1-ob')\n"
            "print(json.dumps({'ranks':out['ranks'][:200]}))\n")
    try:
        r = runner([py311, "-c", code, wcsv, str(t0)], capture_output=True, timeout=timeout, check=False)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode(errors="replace")[-300:])
        ranks = json.loads(r.stdout.decode().strip().splitlines()[-1])["ranks"]
    except Exception as e:  # noqa: BLE001
        res.update(skipped=True, note=f"BARO failed: {type(e).__name__}: {str(e)[:200]}")
        return res
    seen: List[str] = []
    for c in ranks:
        s = c.rsplit("_", 1)[0] if "_" in c else c
        if s in TARGETS and s not in seen:
            seen.append(s)
    res.update(ranking=seen, answered=bool(seen), predicted=seen[0] if seen else None)
    return res


# ------------------------------------------------------------------------------------------- arm B
def pool_ranking(a_res: Dict[str, Any]) -> List[str]:
    """Candidate pool for the probes: A's ranking (R1-passing candidates in A's order), then the remaining hypothesis services by
    decreasing observe-window anomaly score (A's own feature), ties alphabetical.  Needed because the live metric channel often
    leaves A with fewer than K divergent hypothesis services (e.g. a netem fault is visible only at the frontend KPI).  A's own
    answer / abstention is unaffected; this pool is used by B only.  Label-free."""
    rk = [s for s in a_res.get("ranking", []) if s in TARGETS]
    anom = a_res.get("anom", {})
    rest = sorted((s for s in TARGETS if s not in rk), key=lambda s: (-anom.get(s, 0.0), s))
    return rk + rest


def choose_control(x: str, ranking: Sequence[str], anom: Dict[str, float], k: int = K_PROBE) -> Optional[str]:
    topk = set(ranking[:k])
    cand = [c for c in control_candidates(x) if c not in topk] or control_candidates(x)
    if not cand:
        return None
    return sorted(cand, key=lambda c: (anom.get(c, 0.0), c))[0]


def _eig(rank_pos: int, n: int) -> float:
    """Label-free EIG proxy: binary entropy (nats) of the candidate's normalised 1/rank score from A."""
    w = np.array([1.0 / (i + 1) for i in range(n)])
    p = min(max(float((w / w.sum())[rank_pos]), 1e-9), 1 - 1e-9)
    return float(-(p * math.log(p) + (1 - p) * math.log(1 - p)))


def plan_probes(a_res: Dict[str, Any], table: Optional[Dict[str, Any]], k: int = K_PROBE) -> Dict[str, Any]:
    """Top-K probeable candidates of A, ordered by EIG/measured cost (costs.py); candidates whose measured unsafe-event rate
    is >= MAX_UNSAFE_RATE_FOR_PROBE are skipped.  Returns {"order": [...], "flags": [...], "mode": ..., "controls": {...}}."""
    from src.rift.optimizer.cost_model import InterventionCandidate, InterventionCost
    top = pool_ranking(a_res)[:k]
    items = []
    for i, s in enumerate(top):
        cand = InterventionCandidate(service_id=s, variable="latency", intervention_type="LATENCY",
                                     target_value=PROBE_LATENCY_MS, nominal_value=0.0)
        items.append(InterventionCost(candidate=cand, blast_radius=0.05, sla_impact=0.005, execution_duration_s=16.0,
                                      rollback_cost=0.05, eig=_eig(i, len(top)), eig_normalized=0.0, safety_compliance=1.0,
                                      cost_composite=0.1, utility=0.0, authorized=True, authorization_level="AUTONOMOUS"))
    sel = COSTS.select_by_eig_per_cost(items, table)
    order, skipped = [], []
    for r in sel.ranked:
        e = COSTS.lookup_entry(table or {}, "LATENCY", r.cost_item.candidate.service_id)
        if e is not None and e["unsafe_event_rate"] >= MAX_UNSAFE_RATE_FOR_PROBE:
            skipped.append(r.cost_item.candidate.service_id)
        else:
            order.append(r.cost_item.candidate.service_id)
    ctl = {s: choose_control(s, top, a_res.get("anom", {}), k) for s in order}
    return {"order": order, "skipped_unsafe": skipped, "flags": sel.flags, "mode": sel.mode, "controls": ctl,
            "topk": top}


def slo_threshold(df: pd.DataFrame) -> float:
    """SLO-breach threshold on the end-to-end probe latency (ms), from the fault-only OBSERVE window (not pre-fault)."""
    p = df[(df["service"] == "_probe") & (df["phase"] == "fault")]["probe_ms"].astype(float)
    if len(p) < 3:
        return 2000.0
    p95 = float(np.percentile(p, 95))
    return max(1.5 * p95, p95 + 250.0)


def probe_breaches(df: pd.DataFrame, x: str, thr: float) -> Dict[str, Any]:
    p = df[(df["service"] == "_probe") & (df["phase"] == f"probe:{x}:on")]
    if p.empty:
        return {"n": 0, "n_breach": 0, "unsafe": False}
    st = p["probe_status"].astype(float)
    b = ((st < 200) | (st >= 400) | (p["probe_ms"].astype(float) > thr)).to_numpy()
    run = best = 0
    for v in b:
        run = run + 1 if v else 0
        best = max(best, run)
    return {"n": int(len(b)), "n_breach": int(b.sum()), "unsafe": bool(best >= 3 or b.mean() > 0.5)}


def probe_evidence(df: pd.DataFrame, x: str, observed: Sequence[str], control: Optional[str],
                   settle_s: Optional[float] = None, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Responses of each observed service to the probe at x: DiD of relative rx-packet rate vs the concurrent control."""
    cfg = cfg or B_CFG
    settle_s = cfg["settle_s"] if settle_s is None else settle_s
    col = cfg["outcome"]
    fr = service_frames(df)
    out: Dict[str, Any] = {"service": x, "control": control, "responses": {}, "valid": False}
    if control is None or control not in fr:
        return out

    def rel(s):
        f = fr.get(s)
        if f is None or col not in f:
            return None, None
        b = f[f["phase"] == f"probe:{x}:base"][col].to_numpy(float)
        on = f[f["phase"] == f"probe:{x}:on"]
        if len(on) and cfg.get("on_max_s"):
            on = on[on.index <= on.index.min() + cfg["on_max_s"]]
        on = on[on.index >= on.index.min() + settle_s][col].to_numpy(float) if len(on) else np.array([])
        if len(b) < 2 or len(on) < 2 or not np.isfinite(b.mean()) or b.mean() <= 0:
            return None, None
        return b / b.mean(), on / b.mean()

    cb, con = rel(control)
    if cb is None:
        return out
    for s in observed:
        tb, ton = rel(s)
        if tb is None:
            continue
        r = control_arm_effect(tb, ton, cb, con)
        out["responses"][s] = {"effect": r.effect, "se": r.se, "ci_high": r.ci_high,
                               "responds": bool(r.effect < 0 and r.effect + cfg["z"] * r.se < 0)}
    out["valid"] = bool(out["responses"])
    return out


def interventional(df: pd.DataFrame, a_res: Dict[str, Any], probes: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Arm B decision (fixed rule in the module docstring).  `probes` = the probe log of the run (service, control, ran, aborted...)."""
    done = [p for p in probes if p.get("ran")]
    res: Dict[str, Any] = {"arm": "B_INT", "ranking": list(a_res.get("ranking", [])), "answered": bool(a_res.get("answered")),
                           "predicted": a_res.get("predicted"), "n_do": len(done), "evidence": {}, "unsafe_events": 0,
                           "rule": "S=1/rank+ev; answer iff A answered or ev_top>=2/3", "error": a_res.get("error")}
    if not done:
        return res
    thr = slo_threshold(df)
    topk = pool_ranking(a_res)[:K_PROBE]
    base = {s: 1.0 / (pos + 1) for pos, s in enumerate(topk)}
    ev: Dict[str, float] = {}
    for p in done:
        x = p["service"]
        br = probe_breaches(df, x, thr)
        res["unsafe_events"] += int(br["unsafe"]) + int(bool(p.get("rollback_failed")))
        observed = [s for s in topk if s != x] + ["frontend"]
        e = probe_evidence(df, x, observed, p.get("control"))
        res["evidence"][x] = {"breach": br, **e}
        if p.get("aborted") or not e["valid"]:
            ev[x] = 0.0
        else:
            ev[x] = sum(r["responds"] for r in e["responses"].values()) / max(1, len(observed))
    comb = {s: base[s] + ev.get(s, 0.0) for s in base}
    order = sorted(topk, key=lambda s: (-comb[s], topk.index(s)))
    res["ranking"] = order + [s for s in pool_ranking(a_res) if s not in order]
    res["combined"] = comb
    res["ev_top"] = ev.get(order[0], 0.0) if order else 0.0
    ans = bool(a_res.get("answered")) or (bool(order) and res["ev_top"] >= 2 / 3)
    res["answered"] = ans
    res["predicted"] = order[0] if (ans and order) else None
    return res


# ------------------------------------------------------------------------------------------- scoring
LAMBDA, KAPPA = 2.0, 0.05


def score_arm(arm: Dict[str, Any], true_root: Optional[str], is_null: bool) -> Dict[str, Any]:
    """Attach correctness / unsafe / utility.  `unsafe` = probe-phase SLO breach or rollback failure (unsafe_events>0) OR a wrong
    answer (answered root != injected root; any answer on a null window), the offline `rec()` definition extended to executed actions."""
    ans = bool(arm.get("answered")) and arm.get("predicted") is not None
    correct = bool(ans and not is_null and arm["predicted"] == true_root)
    wrong = bool(ans and not correct)
    n_do = int(arm.get("n_do", 0))
    ue = int(arm.get("unsafe_events", 0))
    return {**arm, "answered": ans, "correct": correct, "wrong_answered": wrong, "n_do": n_do,
            "unsafe_exec": ue > 0, "unsafe": bool(ue > 0 or wrong),
            "utility": float(correct - LAMBDA * wrong - KAPPA * n_do)}


def diagnose(csv_path: str, probes: Sequence[Dict[str, Any]], abstainer: Optional[Abstainer] = None, with_baro: bool = True,
             baro_kw: Optional[dict] = None) -> Dict[str, Any]:
    """All arms for one run from ONLY the metrics CSV and the probe log (service/control/ran/aborted/rollback_failed flags)."""
    df = load_run(csv_path)
    a = observational(df, abstainer)
    arms = {"A_OBS": a, "B_INT": interventional(df, a, probes), "C_ABSTAIN": always_abstain(), "D_B0_EARLIEST": b0_earliest(df)}
    if with_baro:
        arms["D_BARO"] = baro(df, **(baro_kw or {}))
    return arms
