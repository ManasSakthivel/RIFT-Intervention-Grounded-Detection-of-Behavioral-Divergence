"""RCAEval RE1 adapter (metrics only) for the frozen-RIFT-V3 external evaluation.

Authority: docs/EXTERNAL_EVAL_PLAN.md (sections 1, 4, 9).  Plumbing only; no V3 logic lives here.

TOP-LEVEL imports are stdlib + numpy + pandas only (a separate RCAEval environment loads this file by path).
``networkx`` / ``src.rift.baselines`` are imported lazily inside the functions that need them.

Raw layout (names only):  <data_root>/data/RE1/{RE1-OB,RE1-SS,RE1-TT}/<service>_<fault>/<rep>/{data.csv,inject_time.txt}
``data_root`` is ``data/external/rcaeval`` (``<data_root>/RE1`` or a directory that directly contains ``RE1-*`` also work).

Units (verified on the 5 smoke cases): ``data.csv`` column ``time`` = integer Unix **seconds**, 1 Hz;
``inject_time.txt`` = a single integer Unix **seconds** (e.g. ``1693156446``).  Both are handled explicitly by
``_to_seconds`` (a median epoch above 1e11 would be interpreted as milliseconds and divided by 1000).

Column naming (verified on smoke cases): ``time`` plus ``<service>_<metric>`` where ``<metric>`` contains hyphens but
never an underscore, so the prefix before the LAST underscore is the ``<service>``.  The only column without an
underscore is ``time`` (not a service, excluded).  The prefix set also contains non-service entities (node-exporter
``192-168-..-9100`` / ``10-192-..-9100`` and truncated network-only prefixes such as ``front``, ``queue``, ``session``,
``ts``); plan section 4 defines candidate services as *the set of column prefixes*, so they are kept (label-free).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

# Plan section 4 constants (fixed; do not change).
PRE_S = 600.0
POST_S = 600.0
BIN_S = 10.0
INCIDENT_START = 100.0
Z_CLIP = 50.0
STD_EPS = 1e-9
SEED = 7
TIME_COL = "time"

_SYSTEM_DIRS = {"ob": "RE1-OB", "ss": "RE1-SS", "tt": "RE1-TT"}


@dataclass
class RCACase:
    case_id: str
    system: str
    fault_type: str
    true_root: str
    rep: int
    inject_time: float           # Unix seconds
    raw: pd.DataFrame            # full data.csv, time in Unix seconds, sorted ascending
    path: str                    # case directory


# --------------------------------------------------------------------------------------------- discovery
def _suite_of(data_root: str, base: str) -> str:
    # v4: the same loader serves RE2/RE3 metric views (suite autodetected; RE1 behaviour unchanged).
    for suite in ("RE1", "RE2", "RE3"):
        if os.path.isdir(os.path.join(base, f"{suite}-OB")):
            return suite
    raise FileNotFoundError(f"no RE*-OB directory under {base}")


def _re1_dir(data_root: str) -> str:
    for suite in ("RE1", "RE2", "RE3"):
        for cand in (os.path.join(data_root, "data", suite), os.path.join(data_root, suite), data_root):
            if os.path.isdir(os.path.join(cand, f"{suite}-OB")):
                return cand
    raise FileNotFoundError(f"RE1/RE2/RE3 directory not found under {data_root}")


@lru_cache(maxsize=8)
def _index(data_root: str) -> Dict[str, str]:
    """case_id -> case directory (listing directory NAMES only)."""
    base = _re1_dir(data_root)
    out: Dict[str, str] = {}
    suite = _suite_of(data_root, base)
    for system, sysdir in _SYSTEM_DIRS.items():
        sp = os.path.join(base, sysdir.replace("RE1", suite))
        for sf in sorted(os.listdir(sp)):
            fp = os.path.join(sp, sf)
            if not os.path.isdir(fp) or "_" not in sf:
                continue
            service, fault = sf.rsplit("_", 1)
            for rep in sorted(os.listdir(fp)):
                rp = os.path.join(fp, rep)
                if os.path.isdir(rp):
                    out[f"{system}_{service}_{fault}_{rep}".lower()] = rp
    return out


def list_case_ids(data_root: str) -> List[str]:
    """All case ids, lower-case ``{system}_{service}_{fault}_{rep}``, sorted ascending (byte order)."""
    return sorted(_index(str(data_root)))


def select_smoke_ids(all_ids: List[str], seed: int = SEED) -> List[str]:
    """Plan section 9: sorted ids, ``ids[default_rng(seed).choice(n, size=5, replace=False)]`` in draw order."""
    ids = sorted(all_ids)
    idx = np.random.default_rng(seed).choice(len(ids), size=5, replace=False)
    return [ids[int(i)] for i in idx]


def _parse_case_id(case_id: str) -> Tuple[str, str, str, int]:
    parts = case_id.split("_")
    system, rep, fault = parts[0], int(parts[-1]), parts[-2]
    return system, "_".join(parts[1:-2]), fault, rep


def _to_seconds(values: Any, name: str) -> Any:
    """Return Unix seconds.  RE1 files are already seconds; an epoch >= 1e11 (i.e. ms) is divided by 1000."""
    ref = float(np.nanmedian(np.asarray(values, dtype=float)))
    if not 1e8 < ref < 1e14:
        raise ValueError(f"{name}: implausible epoch value {ref}")
    return values / 1000.0 if ref >= 1e11 else values


def load_case(data_root: str, case_id: str) -> RCACase:
    path = _index(str(data_root))[case_id.lower()]
    system, service, fault, rep = _parse_case_id(case_id.lower())
    raw = pd.read_csv(os.path.join(path, "data.csv"))
    with open(os.path.join(path, "inject_time.txt")) as fh:
        inject = float(_to_seconds(float(fh.read().strip()), "inject_time"))
    raw[TIME_COL] = _to_seconds(raw[TIME_COL].astype(float), "time")
    raw = raw.sort_values(TIME_COL, kind="stable").reset_index(drop=True)
    return RCACase(case_id=case_id.lower(), system=system, fault_type=fault, true_root=service, rep=rep,
                   inject_time=inject, raw=raw, path=path)


# --------------------------------------------------------------------------------------------- services
def service_of_column(col: str) -> str:
    """``<service>_<metric>`` -> ``<service>`` (prefix before the LAST underscore).  ``time`` / no-underscore -> ''."""
    if col == TIME_COL or "_" not in col:
        return ""
    return col.rsplit("_", 1)[0]


def services(case: RCACase) -> List[str]:
    """Sorted set of column prefixes (candidate services per plan section 4); label-free."""
    return sorted({s for s in (service_of_column(c) for c in case.raw.columns) if s})


def slice_window(case: RCACase) -> pd.DataFrame:
    """Raw rows (original resolution) with ``inject-600 <= time <= inject+600``."""
    t = case.raw[TIME_COL]
    m = (t >= case.inject_time - PRE_S) & (t <= case.inject_time + POST_S)
    return case.raw.loc[m].reset_index(drop=True)


# --------------------------------------------------------------------------------------------- RIFT observation
def _aggregate_series(win: pd.DataFrame, inject: float) -> Dict[str, pd.DataFrame]:
    """Per-service scalar series on the re-based 10 s grid (plan section 4).

    Interpretation choices (plumbing only): constancy is tested on the RAW pre-window samples (exact max == min, or
    fewer than 2 non-NaN samples => dropped); bin means skip NaN; z uses the binned pre-window mean/std(ddof=1)
    (NaN-skipping); a bin where every column of the service is NaN is absent.
    """
    d = win.drop(columns=[TIME_COL])
    rel = win[TIME_COL].to_numpy(dtype=float) - inject
    bins = np.floor(rel / BIN_S).astype(np.int64)            # injection (rel=0) is the left edge of bin 0
    pre_raw = d[rel < 0]
    keep = [c for c in d.columns if service_of_column(c)
            and pre_raw[c].notna().sum() >= 2 and float(pre_raw[c].max()) != float(pre_raw[c].min())]
    if not keep:
        return {}
    binned = d[keep].groupby(bins).mean()                      # index = bin number, NaN-skipping means
    pre_b = binned[binned.index < 0]
    mu = pre_b.mean()
    sd = pre_b.std(ddof=1) + STD_EPS
    ok = pre_b.notna().sum() >= 2
    z = ((binned - mu) / sd).abs().clip(upper=Z_CLIP)
    z = z.loc[:, ok[ok].index]
    by_service: Dict[str, List[str]] = {}
    for c in z.columns:
        by_service.setdefault(service_of_column(c), []).append(c)
    out: Dict[str, pd.DataFrame] = {}
    for s in sorted(by_service):
        v = z[by_service[s]].max(axis=1, skipna=True).dropna()
        if len(v):
            out[s] = pd.DataFrame({"time": INCIDENT_START + BIN_S * v.index.to_numpy(dtype=float),
                                   "value": v.to_numpy(dtype=float)})
    return out


def to_rift_obs(case: RCACase) -> Dict[str, Any]:
    """Dict shaped exactly like ``simulator.observe`` (plus ``services``): see plan section 4."""
    import networkx as nx
    metrics = _aggregate_series(slice_window(case), case.inject_time)
    stats: Dict[str, Dict[str, float]] = {}
    for s, df in metrics.items():
        ref = df.loc[df["time"] < INCIDENT_START, "value"]
        if len(ref) >= 2:
            stats[s] = {"mean": float(ref.mean()), "std": float(ref.std(ddof=1) + STD_EPS)}
    svc = sorted(metrics)
    cg = nx.DiGraph()
    cg.add_nodes_from(svc)
    last = max((float(df["time"].max()) for df in metrics.values() if (df["time"] >= INCIDENT_START).any()),
               default=INCIDENT_START)
    return {"metrics": metrics, "baseline_stats": stats, "call_graph": cg,
            "incident_window": (INCIDENT_START, last), "services": svc}


def to_incident_context(case: RCACase):
    from src.rift.baselines import IncidentContext
    obs = to_rift_obs(case)
    return IncidentContext(fault_id=case.case_id, incident_window=obs["incident_window"], metrics=obs["metrics"],
                           baseline_stats=obs["baseline_stats"], call_graph=obs["call_graph"], scenario_seed=SEED)


def write_baseline_slice(case: RCACase, out_csv: str, out_json: str) -> None:
    """Windowed raw CSV (original resolution, Unix-second ``time``) + JSON metadata for the RCAEval-env worker."""
    win = slice_window(case)
    win.to_csv(out_csv, index=False)
    meta = {"case_id": case.case_id, "inject_time": case.inject_time, "services": services(case),
            "columns": [c for c in win.columns if c != TIME_COL]}
    with open(out_json, "w") as fh:
        json.dump(meta, fh)
