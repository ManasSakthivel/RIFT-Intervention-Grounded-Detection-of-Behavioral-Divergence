"""Abstention calibrated on the CALIBRATION split only (v4 component c).

Label-free confidence features (pipeline.FEATURE_NAMES) -> L2 logistic regression fitted on calib cases (target: top-1 correct) ->
score.  Threshold chosen on calib to maximise mean utility U = C - lambda*S (lambda=2, kappa=0.05 * n_do=0) subject to nothing else;
ties -> higher threshold (more conservative).  The coverage-vs-precision curve over all calib thresholds is saved.  Apply with
``Abstainer.decide``.  Dev/test labels are never used here.
"""
from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

LAMBDA = 2.0


@dataclass
class Abstainer:
    mean: List[float]
    scale: List[float]
    coef: List[float]
    intercept: float
    threshold: float
    C: float = 1.0
    degenerate: Optional[str] = None      # e.g. "ALWAYS_ABSTAIN" when no threshold has positive calib utility

    def score(self, conf: Sequence[float]) -> float:
        x = (np.asarray(conf, float) - np.asarray(self.mean)) / np.asarray(self.scale)
        z = float(np.dot(x, self.coef) + self.intercept)
        return float(1.0 / (1.0 + np.exp(-z)))

    def decide(self, conf: Optional[Sequence[float]]) -> bool:
        """True = answer."""
        if conf is None or self.degenerate == "ALWAYS_ABSTAIN":
            return False
        return self.score(conf) >= self.threshold

    def to_json(self) -> Dict[str, Any]:
        return dict(self.__dict__)

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Abstainer":
        return Abstainer(**d)


def calibrate(confs: Sequence[Optional[Sequence[float]]], correct: Sequence[bool], C: float = 1.0, lam: float = LAMBDA):
    """confs/correct: one entry per calib case (conf None = no candidate -> always abstain, counted as non-answerable).
    Returns (Abstainer, curve_rows)."""
    from sklearn.linear_model import LogisticRegression
    idx = [i for i, c in enumerate(confs) if c is not None]
    n_total = len(confs)
    X = np.asarray([confs[i] for i in idx], float)
    y = np.asarray([bool(correct[i]) for i in idx], int)
    mean, scale = X.mean(0), X.std(0) + 1e-9
    Z = (X - mean) / scale
    if y.min() == y.max():
        coef, icpt = np.zeros(X.shape[1]), float(10.0 if y.max() else -10.0)
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            lr = LogisticRegression(C=C, max_iter=1000, solver="lbfgs").fit(Z, y)
        coef, icpt = lr.coef_[0], float(lr.intercept_[0])
    ab = Abstainer(mean.tolist(), scale.tolist(), coef.tolist(), icpt, 1.01, C)
    sc = np.array([ab.score(x) for x in X])
    rows = []
    best_u, best_t = 0.0, 1.01                     # always-abstain (U=0) is the baseline to beat
    for t in sorted(set(np.round(sc, 6))):
        a = sc >= t - 1e-9
        na, nc = int(a.sum()), int((a & (y == 1)).sum())
        u = (nc - lam * (na - nc)) / n_total
        rows.append({"threshold": float(t), "coverage": na / n_total, "precision": nc / na if na else None,
                     "n_answered": na, "n_correct": nc, "utility": u})
        if u > best_u + 1e-12 or (abs(u - best_u) <= 1e-12 and u > 0 and t > best_t):
            best_u, best_t = u, float(t)
    ab.threshold = best_t
    if best_t > 1.0:
        ab.degenerate = "ALWAYS_ABSTAIN"
    return ab, rows, best_u
