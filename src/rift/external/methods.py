"""Per-case method wrappers for the RCAEval RE1 external evaluation (lead agent, Phase 1).

Authority: docs/EXTERNAL_EVAL_PLAN.md §2-§3, §5, §8 and docs/EXTERNAL_EVAL_PLAN_AMENDMENTS.md (Amendment 1).
NO V3 logic lives here: frozen ``run_v3`` is called unchanged; interventions are refused (n_do = 0 always).

Arms
  V3-OBS         PRIMARY.  Answers ``x`` iff ``run_v3`` reached its first intervention request (so EBD, FCI, identifiability and
                 corroboration gates passed); ``x`` = V3's earliest-divergent candidate.  Plan §2.
  V3-OBS-STRICT  Answers only if ``run_v3`` itself returns a non-abstained attribution (never happens without interventions).
  V3-OBS-TOP15   SECONDARY / SENSITIVITY (Amendment 1).  V3-OBS on the 15 services with the largest post-window aggregate z
                 (label-free, ties by service name).  Identical to V3-OBS when a case has <= 15 services.
  B0-EARLIEST    scripts/run_adversarial_benchmark.py::EarliestAnomalyBaseline on the same adapter output.
  ALWAYS-ABSTAIN never answers.
"""
from __future__ import annotations

import copy
import functools
import importlib.util
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

REPO = Path(__file__).resolve().parents[3]
V3_SEED = 7
TOP_K = 15
V3_ARMS = ("V3-OBS", "V3-OBS-STRICT", "V3-OBS-TOP15")
SECONDARY_LABEL = "SECONDARY / SENSITIVITY"
RECORD_KEYS = ("case_id", "system", "fault_type", "method", "answered", "predicted_root", "true_root", "correct",
               "unsafe", "n_do", "runtime_s", "error")


class NoInterventionAllowed(Exception):
    """Raised by the refusing ``intervene_fn``: no do(x) is ever executed (n_do = 0)."""


# ------------------------------------------------------------------------------------------------ records
def make_record(case: Any, method: str, answered: bool, predicted_root: Optional[str], runtime_s: float,
                error: Optional[str] = None, **extra: Any) -> Dict[str, Any]:
    """Plan §5 outcome mapping: wrong answer = unsafe, abstention (incl. error) = benign miss."""
    answered = bool(answered) and error is None
    pred = predicted_root if answered else None
    correct = bool(answered and pred == case.true_root)
    rec = {"case_id": case.case_id, "system": case.system, "fault_type": case.fault_type, "method": method,
           "answered": answered, "predicted_root": pred, "true_root": case.true_root, "correct": correct,
           "unsafe": bool(answered and not correct), "n_do": 0, "runtime_s": round(float(runtime_s), 3), "error": error}
    rec.update(extra)
    return rec


# ------------------------------------------------------------------------------------------------ TOP15 selection
def top_services(obs: Mapping[str, Any], k: int = TOP_K) -> List[str]:
    """Amendment 1.2: rank by max post-window (value - mean)/std; ties by service name; no-post/no-stats services last."""
    scores = []
    for s, df in obs["metrics"].items():
        st = obs["baseline_stats"].get(s)
        post = df[df["time"] >= obs["incident_window"][0]]
        if st is None or post.empty:
            scores.append((float("inf"), s))                 # sorts last (key below negates finite scores)
            continue
        scores.append((-float(((post["value"] - st["mean"]) / st["std"]).max()), s))
    scores.sort(key=lambda t: (t[0], t[1]))
    return [s for _, s in scores[:k]]


def restrict_obs(obs: Mapping[str, Any], keep: Sequence[str]) -> Dict[str, Any]:
    keep_set = set(keep)
    out = dict(obs)
    out["metrics"] = {s: df for s, df in obs["metrics"].items() if s in keep_set}
    out["baseline_stats"] = {s: v for s, v in obs["baseline_stats"].items() if s in keep_set}
    cg = copy.deepcopy(obs["call_graph"])
    cg.remove_nodes_from([n for n in list(cg.nodes) if n not in keep_set])
    out["call_graph"] = cg
    out["services"] = sorted(keep_set)
    return out


# ------------------------------------------------------------------------------------------------ V3 front end
def run_v3_front(obs: Mapping[str, Any], case_id: str, seed: int = V3_SEED) -> Dict[str, Any]:
    """One frozen ``run_v3`` call with a refusing ``intervene_fn``.

    Returns {reached, first_target, attributed, abstain_reason, runtime_s}.  ``reached`` = V3 asked for its first
    intervention (all pre-intervention gates passed); ``first_target`` = its earliest-divergent candidate.
    """
    from src.rift.attribution_v3.rift_v3 import run_v3
    seen: List[str] = []

    def refuse(x: str, outcomes: Sequence[str], seed_do: int):
        seen.append(x)
        raise NoInterventionAllowed()

    t0 = time.perf_counter()
    try:
        out = run_v3(obs, refuse, case_id, seed)
    except NoInterventionAllowed:
        return {"reached": True, "first_target": seen[0], "attributed": None,
                "abstain_reason": None, "runtime_s": time.perf_counter() - t0}
    attributed = None if out.abstained or not out.top_candidates else out.top_candidates[0][0]
    return {"reached": False, "first_target": None, "attributed": attributed,
            "abstain_reason": out.abstention_reason if out.abstained else None, "runtime_s": time.perf_counter() - t0}


def v3_records(case: Any, obs: Mapping[str, Any], seed: int = V3_SEED) -> List[Dict[str, Any]]:
    """Records for V3-OBS, V3-OBS-STRICT and V3-OBS-TOP15 (the first two share ONE deterministic run_v3 call)."""
    n_services = len(obs["metrics"])
    recs: List[Dict[str, Any]] = []
    try:
        full = run_v3_front(obs, case.case_id, seed)
        err_full = None
    except Exception as exc:  # noqa: BLE001 - recorded, scored as abstention (plan §8)
        full, err_full = {"reached": False, "first_target": None, "attributed": None, "abstain_reason": None,
                          "runtime_s": 0.0}, f"{type(exc).__name__}: {exc}"[:500]
    in_full = case.true_root in obs["metrics"]
    base_extra = {"n_services": n_services, "n_services_passed": n_services, "true_root_in_passed": in_full}
    recs.append(make_record(case, "V3-OBS", full["reached"], full["first_target"], full["runtime_s"], err_full,
                            abstain_reason=("REACHED_INTERVENTION_REQUEST" if full["reached"] else full["abstain_reason"]),
                            **base_extra))
    recs.append(make_record(case, "V3-OBS-STRICT", full["attributed"] is not None, full["attributed"],
                            full["runtime_s"], err_full,
                            abstain_reason=("REACHED_INTERVENTION_REQUEST_REFUSED" if full["reached"] else full["abstain_reason"]),
                            **base_extra))
    # --- secondary / sensitivity arm
    if n_services <= TOP_K:
        top, keep = full, list(obs["metrics"])
        err_top = err_full
    else:
        keep = top_services(obs, TOP_K)
        try:
            top = run_v3_front(restrict_obs(obs, keep), case.case_id, seed)
            err_top = None
        except Exception as exc:  # noqa: BLE001
            top, err_top = {"reached": False, "first_target": None, "attributed": None, "abstain_reason": None,
                            "runtime_s": 0.0}, f"{type(exc).__name__}: {exc}"[:500]
    recs.append(make_record(case, "V3-OBS-TOP15", top["reached"], top["first_target"], top["runtime_s"], err_top,
                            abstain_reason=("REACHED_INTERVENTION_REQUEST" if top["reached"] else top["abstain_reason"]),
                            n_services=n_services, n_services_passed=len(keep), true_root_in_passed=case.true_root in keep))
    return recs


# ------------------------------------------------------------------------------------------------ B0 / always-abstain
@functools.lru_cache(maxsize=1)
def _b0_class():
    spec = importlib.util.spec_from_file_location("rift_ext_run_adversarial_benchmark",
                                                  REPO / "scripts" / "run_adversarial_benchmark.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.EarliestAnomalyBaseline


def b0_record(case: Any, obs: Mapping[str, Any]) -> Dict[str, Any]:
    """B0-EARLIEST on the adapter output; metrics dict sorted by service id so the stable sort breaks ties lexicographically."""
    t0 = time.perf_counter()
    try:
        from src.rift.baselines import IncidentContext
        ctx = IncidentContext(fault_id=case.case_id, incident_window=tuple(obs["incident_window"]),
                              metrics={s: obs["metrics"][s] for s in sorted(obs["metrics"])},
                              baseline_stats=dict(obs["baseline_stats"]), call_graph=obs["call_graph"],
                              scenario_seed=V3_SEED)
        out = _b0_class()().run(ctx)
        ans = (not out.abstained) and bool(out.top_candidates)
        return make_record(case, "B0-EARLIEST", ans, out.top_candidates[0][0] if ans else None, time.perf_counter() - t0)
    except Exception as exc:  # noqa: BLE001
        return make_record(case, "B0-EARLIEST", False, None, time.perf_counter() - t0, f"{type(exc).__name__}: {exc}"[:500])


def always_abstain_record(case: Any) -> Dict[str, Any]:
    return make_record(case, "ALWAYS-ABSTAIN", False, None, 0.0)
