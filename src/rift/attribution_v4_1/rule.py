"""v4.1 decision rule: calibrated answer/abstain decision on the frozen v4 score components.

DecisionRule(config).fit(records) fits (labels = "frozen v4 top-1 == true_root", training records only) ; decide(record) never reads labels.
Config (canonical JSON, see ``canonical_config``):
  features  "base" (the 9 v4 conf features) | "ext" (+ gate quantities, features.EXT_NAMES)
  C         L2 inverse strength of the logistic score model
  mode      "thr_in"      in-sample utility-max threshold on the score (v4 style)
            "thr_oof"     utility-max threshold on out-of-cluster (inner leave-one-cluster-out) scores
            "bayes"       Platt recalibration of the out-of-cluster logit, answer iff P(top-1 correct) >= p_star
            "bayes_sys"   as bayes with a per-system intercept shift (shared slope)
            "thr_oof_sys" per-system utility-max thresholds on out-of-cluster scores (global fallback if < MIN_SYS cases)
  p_star    answer probability level for the bayes modes (lambda/(1+lambda) = 2/3 is the break-even at lambda=2); None otherwise
  gate      two-stage rule: stage 1 hard-abstains unless {min_margin, min_tgap, require_fci} pass; None = no stage 1
Utility is U = mean(correct - LAM*wrong) (kappa*n_do = 0 offline; same as scripts/v4_analyze.py).
"""
from __future__ import annotations

import hashlib
import json
import warnings
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from .features import FEATURE_SETS, feature_vector

LAM = 2.0
MIN_SYS = 40
MODES = ("thr_in", "thr_oof", "bayes", "bayes_sys", "thr_oof_sys")
SYSTEMS = ("ob", "ss", "tt")


def canonical_config(features="base", C=0.1, mode="thr_in", p_star=None, gate=None) -> Dict[str, Any]:
    assert features in FEATURE_SETS and mode in MODES
    if mode.startswith("bayes"):
        assert p_star is not None
    else:
        p_star = None
    if gate is not None:
        gate = {"min_margin": float(gate.get("min_margin", 0.0)), "min_tgap": float(gate.get("min_tgap", 0.0)),
                "require_fci": bool(gate.get("require_fci", False))}
        if gate == {"min_margin": 0.0, "min_tgap": 0.0, "require_fci": False}:
            gate = None
    return {"features": features, "C": float(C), "mode": mode, "p_star": None if p_star is None else round(float(p_star), 4), "gate": gate}


def config_hash(cfg: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]


def config_id(cfg: Mapping[str, Any]) -> str:
    g = cfg["gate"]
    gs = "" if g is None else f"_g{g['min_margin']:g}-{g['min_tgap']:g}-{int(g['require_fci'])}"
    ps = "" if cfg["p_star"] is None else f"_p{cfg['p_star']:g}"
    return f"v41_{cfg['features']}_C{cfg['C']:g}_{cfg['mode']}{ps}{gs}"


def cluster_of(rec: Mapping[str, Any]) -> str:
    return f"{rec.get('system')}|{rec.get('fault_type')}"


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.asarray(z, float)))


def _fit_lr(Z: np.ndarray, y: np.ndarray, C: float):
    from sklearn.linear_model import LogisticRegression
    if y.min() == y.max():
        return np.zeros(Z.shape[1]), float(10.0 if y.max() else -10.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        lr = LogisticRegression(C=C, max_iter=1000, solver="lbfgs").fit(Z, y)
    return lr.coef_[0], float(lr.intercept_[0])


def _fit_score(X: np.ndarray, y: np.ndarray, C: float):
    mean, scale = X.mean(0), X.std(0) + 1e-9
    coef, icpt = _fit_lr((X - mean) / scale, y, C)
    return mean, scale, coef, icpt


def _logit(model, X: np.ndarray) -> np.ndarray:
    mean, scale, coef, icpt = model
    return ((X - mean) / scale) @ coef + icpt


def _best_threshold(p: np.ndarray, y: np.ndarray, n_total: int, lam: float = LAM) -> float:
    """utility-max threshold (U = (C - lam*W)/n_total over answered p>=t); ties -> higher; 1.01 = always abstain (baseline U=0)."""
    best_u, best_t = 0.0, 1.01
    for t in sorted(set(np.round(p, 6))):
        a = p >= t - 1e-9
        na, nc = int(a.sum()), int((a & (y == 1)).sum())
        u = (nc - lam * (na - nc)) / max(n_total, 1)
        if u > best_u + 1e-12 or (abs(u - best_u) <= 1e-12 and u > 0 and t > best_t):
            best_u, best_t = u, float(t)
    return best_t


class DecisionRule:
    def __init__(self, config: Mapping[str, Any]):
        self.config = canonical_config(**config) if "features" in config else dict(config)
        self.fitted: Optional[Dict[str, Any]] = None

    @property
    def config_id(self) -> str:
        return config_id(self.config)

    # ------------------------------------------------------------------ stage 1
    def gate_pass(self, rec: Mapping[str, Any]) -> bool:
        g = self.config["gate"]
        if g is None:
            return True
        conf = rec["conf"]
        if conf[1] < g["min_margin"] or conf[2] < g["min_tgap"]:
            return False
        if g["require_fci"] and (rec.get("gates") or {}).get("fci") != "OK":
            return False
        return True

    # ------------------------------------------------------------------ fitting (training records only)
    def fit(self, records: Sequence[Mapping[str, Any]], label_key: str = "true_root") -> "DecisionRule":
        cfg = self.config
        fs = cfg["features"]
        idx = [i for i, r in enumerate(records) if r.get("conf") is not None]
        X = np.asarray([feature_vector(records[i], fs) for i in idx], float)
        y = np.asarray([int(bool(records[i]["ranking"]) and records[i]["ranking"][0] == records[i][label_key]) for i in idx], int)
        sysv = np.asarray([records[i].get("system") for i in idx])
        gate = np.asarray([self.gate_pass(records[i]) for i in idx], bool)
        cl = np.asarray([cluster_of(records[i]) for i in idx])
        n_total = len(records)
        sys_n_total = {s: sum(1 for r in records if r.get("system") == s) for s in SYSTEMS}
        model = _fit_score(X, y, cfg["C"])
        mode = cfg["mode"]
        a, b, shift = 1.0, 0.0, {}
        thr, thr_sys = 1.01, {}
        if mode == "thr_in":
            p = _sigmoid(_logit(model, X))
            thr = _best_threshold(p[gate], y[gate], n_total)
        else:
            oof = np.zeros(len(idx))                       # inner leave-one-cluster-out logits
            for c in sorted(set(cl)):
                te = cl == c
                if te.all() or (~te).sum() < 5:
                    oof[te] = _logit(model, X[te])
                    continue
                m = _fit_score(X[~te], y[~te], cfg["C"])
                oof[te] = _logit(m, X[te])
            if mode in ("bayes", "bayes_sys"):
                L = oof[:, None]
                if mode == "bayes_sys":
                    L = np.hstack([L, np.stack([(sysv == s).astype(float) for s in SYSTEMS], 1)])
                coef, icpt = _fit_lr(L, y, 1.0)
                a = float(coef[0])
                b = float(icpt)
                if mode == "bayes_sys":
                    shift = {s: float(coef[1 + k]) for k, s in enumerate(SYSTEMS)}
                    # absorb the mean intercept shift into b so that unseen systems get shift 0 around the pooled intercept
                    m0 = float(np.mean(list(shift.values())))
                    b += m0
                    shift = {s: v - m0 for s, v in shift.items()}
                thr = float(cfg["p_star"])
            else:
                p = _sigmoid(oof)
                thr = _best_threshold(p[gate], y[gate], n_total)
                if mode == "thr_oof_sys":
                    for s in SYSTEMS:
                        m = (sysv == s) & gate
                        if sys_n_total[s] >= MIN_SYS:
                            thr_sys[s] = _best_threshold(p[m], y[m], sys_n_total[s])
        self.fitted = {"mean": model[0].tolist(), "scale": model[1].tolist(), "coef": model[2].tolist(), "intercept": model[3],
                       "platt_a": a, "platt_b": b, "sys_shift": shift, "threshold": thr, "threshold_sys": thr_sys,
                       "n_fit": len(records), "n_fit_scored": len(idx), "fit_precision_top1": float(y.mean()) if len(y) else None}
        return self

    # ------------------------------------------------------------------ inference (no labels)
    def probability(self, rec: Mapping[str, Any]) -> Optional[float]:
        f = self.fitted
        x = feature_vector(rec, self.config["features"])
        if x is None:
            return None
        z = float(np.dot((np.asarray(x) - f["mean"]) / f["scale"], f["coef"]) + f["intercept"])
        return float(_sigmoid(f["platt_a"] * z + f["platt_b"] + f["sys_shift"].get(rec.get("system"), 0.0)))

    def decide(self, rec: Mapping[str, Any]) -> Dict[str, Any]:
        """-> {answer: bool, score: float|None, threshold: float, reason: str}.  Uses only conf/gates/system/ranking."""
        if self.fitted is None:
            raise RuntimeError("rule not fitted")
        p = self.probability(rec)
        if p is None:
            return {"answer": False, "score": None, "threshold": None, "reason": "NO_CANDIDATE"}
        thr = self.fitted["threshold_sys"].get(rec.get("system"), self.fitted["threshold"])
        if not self.gate_pass(rec):
            return {"answer": False, "score": p, "threshold": thr, "reason": "STAGE1_GATE"}
        ok = p >= thr
        return {"answer": bool(ok), "score": p, "threshold": thr, "reason": "ANSWER" if ok else "LOW_SCORE"}

    # ------------------------------------------------------------------ (de)serialisation
    def to_json(self) -> Dict[str, Any]:
        return {"config": self.config, "config_id": self.config_id, "config_hash": config_hash(self.config), "fitted": self.fitted}

    @staticmethod
    def from_json(d: Mapping[str, Any]) -> "DecisionRule":
        r = DecisionRule(d["config"])
        r.fitted = d["fitted"]
        return r
