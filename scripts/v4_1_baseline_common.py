"""v4.1 baseline helpers shared by scripts/v4_1_baseline_tune.py and scripts/v4_1_baseline_run.py (runs in the RCAEval py3.11 venv).

NEW file; the v4 runner scripts/v4_baseline_run.py is imported read-only (its run_* functions, prepare(), to_services(), conf_features()).
Grids: BARO / E-Diagnosis / MicroRCA are tuned on the pooled dev data (RE1 + RE2, 645 cases) with min(40, full grid) distinct configs;
RCD and CIRCA are NOT tuned (one default config each, unequal budget, documented in docs/V4_1_BASELINE_TUNING.md).
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import random
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))
import v4_baseline_run as B  # noqa: E402  (read-only v4 runner: run_* functions and helpers)

ART = REPO / "artifacts" / "v4_1"
BASE = ART / "baselines"
LOG = ART / "baseline_config_log.jsonl"
CACHE = Path("/root/testproj/cache/baseline_dev")
VIEWS = {"RE1": "/root/testproj/data/views/RE1", "RE2": "/root/testproj/data/views/RE2"}
LAM, KAP = 2.0, 0.05
CASE_TIMEOUT_S = B.CASE_TIMEOUT_S
TUNED = ("baro", "e_diagnosis", "microrca")
DEFAULTS = ("rcd", "circa")
METHODS = TUNED + DEFAULTS
MAX_CONFIGS = 40


# ------------------------------------------------------------------------------------------------ per-case memo of prepare()/preprocess() (pure speed-up)
_orig_prepare = B.prepare
_memo = {}


def _prepare(case, rows):
    k = (id(case), rows)
    if k not in _memo:
        if len(_memo) > 16:
            _memo.clear()
        _memo[k] = _orig_prepare(case, rows)
    return _memo[k].copy()


B.prepare = _prepare


# ------------------------------------------------------------------------------------------------ BARO with an extra statistic
def run_baro(case, p):
    """BARO (RCAEval baro(): robust-scaled anomalous-window maximum).  `stat` is OUR extension (p95 instead of max); stat=max is stock BARO."""
    from sklearn.preprocessing import RobustScaler, StandardScaler
    from RCAEval.io.time_series import preprocess
    ds = f"re1-{case.system}"
    k = ("baro", id(case), p["rows"])
    if k not in _memo:
        data = B.prepare(case, p["rows"])
        nor, ano = data[data["time"] < case.inject_time], data[data["time"] >= case.inject_time]
        _memo[k] = (preprocess(data=nor, dataset=ds), preprocess(data=ano, dataset=ds))
    nor, ano = _memo[k]
    cols = [c for c in nor.columns if c in ano.columns]
    Sc = RobustScaler if p["scaler"] == "robust" else StandardScaler
    sc = {}
    for c in cols:
        z = Sc().fit(nor[c].to_numpy().reshape(-1, 1)).transform(ano[c].to_numpy().reshape(-1, 1))[:, 0]
        sc[c] = float(np.max(z)) if p.get("stat", "max") == "max" else float(np.percentile(z, 95))
    ranks = sorted(sc, key=lambda c: -sc[c])
    return ranks, sc


_CUR = [None]


def _patch_ediag():
    """E-Diagnosis: the bootstrap correlation matrix does not depend on alpha (fixed seed) -> compute once per (case, rows), take the
    alpha-quantile per config.  Bit-identical to the stock EpsilonDiagnosis.train (same body, same RNG draws)."""
    from itertools import combinations
    from RCAEval.e2e import epsilon_diagnosis as ED

    def train(self, normal_df, **kwargs):
        self.normal_df = normal_df
        key = ("ed", _CUR[0], tuple(normal_df.columns), normal_df.shape)
        if key not in _memo:
            def _samples(array, times=50):
                return np.random.choice(array, (array.shape[0], times))
            ms = np.apply_along_axis(_samples, 0, normal_df.values, times=self.config.bootstrap_time)
            nc = np.empty((int((ms.shape[1] * (ms.shape[1] - 1) / 2)), ms.shape[2]))
            for k in range(ms.shape[2]):
                cov = np.cov(ms[:, :, k].T)
                idx = 0
                for i, j in combinations(np.arange(ms.shape[1]), 2):
                    nc[idx, k] = 0 if (cov[i, i] == 0 or cov[j, j] == 0) else np.square(cov[i, j]) / (cov[i, i] * cov[j, j])
                    idx += 1
            _memo[key] = nc
        nc = _memo[key]
        self.statistics = dict(zip(normal_df.columns, np.apply_along_axis(np.quantile, 0, nc, q=1 - self.config.alpha)))
    ED.EpsilonDiagnosis.train = train


_orig_ed = B.run_e_diagnosis


def run_e_diagnosis(case, p):
    _patch_ediag()
    _CUR[0] = (id(case), p["rows"])
    return _orig_ed(case, p)


RUNNERS = dict(B.RUNNERS)
RUNNERS["e_diagnosis"] = run_e_diagnosis
RUNNERS["baro"] = run_baro


# ------------------------------------------------------------------------------------------------ grids
def _grid_baro():
    return [dict(rows=r, scaler=s, stat=st) for r in (30, 60, 100, 150, 200, 300, 400, 500, 600, 450) for s in ("robust", "standard")
            for st in ("max", "p95")]


def _grid_ediag():
    return [dict(rows=r, alpha=a) for r in (100, 200, 300, 450, 600) for a in (0.001, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3)]


def _grid_microrca():
    return [dict(rows=r, thr=t, damp=d) for r in (150, 300, 600) for t in (2.0, 3.0, 5.0, 7.0, 10.0) for d in (0.5, 0.7, 0.85, 0.95)]


FULL_GRID = {"baro": _grid_baro(), "e_diagnosis": _grid_ediag(), "microrca": _grid_microrca()}
DEFAULT_CFG = {"baro": dict(rows=600, scaler="robust", stat="max"), "e_diagnosis": dict(rows=600, alpha=0.01),
               "microrca": dict(rows=600, thr=3.0, damp=0.85), "rcd": dict(rows=600, gamma=5, bins=5), "circa": dict(rows=600, decorr=0.0)}


def canon(params):
    return json.dumps(params, sort_keys=True, separators=(",", ":"))


def chash(method, params):
    return hashlib.sha1((method + "|" + canon(params)).encode()).hexdigest()[:12]


def grid(method):
    """The configurations actually run: whole grid if <= 40 else a seeded (seed 7) sample of 40 that always contains the stock default."""
    if method in DEFAULTS:
        return [DEFAULT_CFG[method]]
    full = FULL_GRID[method]
    if len(full) <= MAX_CONFIGS:
        return full
    rng = random.Random(7)
    keep = [c for c in full if c != DEFAULT_CFG[method]]
    sel = rng.sample(keep, MAX_CONFIGS - 1) + [DEFAULT_CFG[method]]
    return sorted(sel, key=canon)


# ------------------------------------------------------------------------------------------------ one case, one config
def run_one(method, case, svcs, params, timeout=CASE_TIMEOUT_S, suite=None, split=None):
    """Same record schema as v4_baseline_run.case_worker (ranked/scores/n_indicators/error/runtime_s)."""
    import signal
    import time
    rec = {"case_id": case.case_id, "suite": suite, "system": case.system, "fault_type": case.fault_type, "true_root": case.true_root,
           "method": method, "config_id": chash(method, params), "split": split, "ranked": [], "scores": [], "n_indicators": 0, "error": None}

    def _alarm(*_):
        raise B._TO()
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(timeout)
    t0 = time.perf_counter()
    try:
        so, se = B._quiet()
        with so, se:
            ranks, scores = RUNNERS[method](case, params)
        rec["n_indicators"] = len(ranks)
        if method == "microrca":
            ranks = [r[:-4] for r in ranks]
            scores = {k[:-4]: v for k, v in scores.items()} if scores else None
            r, s = ranks, [scores[x] for x in ranks] if scores else []
        else:
            r, s = B.to_services(ranks, scores, svcs)
        rec["ranked"], rec["scores"] = r[:10], s[:10]
    except B._TO:
        rec["error"] = f"timeout after {timeout}s"
    except BaseException as exc:  # noqa: BLE001 - failure = no ranking = abstention
        rec["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    finally:
        signal.alarm(0)
    rec["runtime_s"] = round(time.perf_counter() - t0, 3)
    return rec


# ------------------------------------------------------------------------------------------------ abstention (same machinery as v4)
conf_features = B.conf_features


def correct_flag(r):
    return bool(r["ranked"]) and not r.get("error") and r["ranked"][0] == r["true_root"]


def fit_abstainer(recs):
    """attribution_v4.abstain.calibrate on a list of per-case records (same code path as v4 / v4_baseline_run.fit_abstainer)."""
    from src.rift.attribution_v4.abstain import calibrate, Abstainer
    confs = [conf_features(r) for r in recs]
    corr = [correct_flag(r) for r in recs]
    if all(c is None for c in confs):
        return Abstainer([0.0] * 6, [1.0] * 6, [0.0] * 6, -10.0, 1.01, 1.0, "ALWAYS_ABSTAIN"), 0.0
    ab, _curve, best_u = calibrate(confs, corr)
    return ab, best_u


def decide(ab, r):
    cf = conf_features(r)
    has = bool(r["ranked"]) and not r.get("error")
    return bool(has and ab.decide(cf)), cf


def metrics(rows):
    """rows: [(answered, correct)] -> utility (lambda=2, kappa*n_do=0), coverage, precision."""
    n = len(rows)
    na = sum(a for a, _ in rows)
    nc = sum(c for a, c in rows if a)
    return {"utility": (nc - LAM * (na - nc)) / n, "coverage": na / n, "precision": (nc / na) if na else None, "n_answered": na,
            "n_correct": nc, "ac1_all": nc / n}


def cluster_of(r):
    return f"{r['system']}|{r['fault_type']}"
