"""Drift control for CID effect estimation (v4).

CID (src/rift/cid/cid.py) compares the baseline (pre) distribution of an outcome
with its post-intervention distribution via W1; it has no control for
background drift, so a monotone trend in the metric appears as an intervention
effect.  Two pure estimators, common interface -> DriftResult:

  * control_arm_effect: concurrent untreated control arm, difference-in-differences
        effect = (mean(T_post)-mean(T_pre)) - (mean(C_post)-mean(C_pre))
  * pre_window_effect: detrend from the pre-intervention window (linear OLS or
        robust Theil-Sen), extrapolate to the post window, effect = mean residual.

`drift_correct(series, t_intervention)` is the hook for observational data: it
returns the series with the pre-window trend removed (anchored at t_intervention).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

import numpy as np

Z95 = 1.959963984540054


@dataclass
class DriftResult:
    effect: float                 # drift-corrected effect
    se: float
    ci_low: float
    ci_high: float
    method: str
    uncorrected_effect: float     # naive post-mean minus pre-mean (treated)
    diagnostics: Dict[str, Any] = field(default_factory=dict)

    @property
    def significant(self) -> bool:
        return not (self.ci_low <= 0.0 <= self.ci_high)


def _a(x) -> np.ndarray:
    return np.asarray(x, dtype=float).ravel()


def _mvar(x: np.ndarray) -> float:
    return float(np.var(x, ddof=1) / len(x)) if len(x) > 1 else float("nan")


def control_arm_effect(treated_pre, treated_post, control_pre, control_post) -> DriftResult:
    """Difference-in-differences against a concurrent untreated control arm
    observed over the same pre/post windows.  Variance: sum of four mean variances."""
    tp, tq, cp, cq = _a(treated_pre), _a(treated_post), _a(control_pre), _a(control_post)
    if min(len(tp), len(tq), len(cp), len(cq)) < 2:
        raise ValueError("each window needs >= 2 samples")
    d_t = float(tq.mean() - tp.mean())
    d_c = float(cq.mean() - cp.mean())
    eff = d_t - d_c
    se = float(np.sqrt(_mvar(tp) + _mvar(tq) + _mvar(cp) + _mvar(cq)))
    return DriftResult(
        effect=eff, se=se, ci_low=eff - Z95 * se, ci_high=eff + Z95 * se,
        method="control_arm", uncorrected_effect=d_t,
        diagnostics={"treated_delta": d_t, "control_delta": d_c,
                     "estimated_drift": d_c,
                     "n": [len(tp), len(tq), len(cp), len(cq)]},
    )


def _split(series, t_intervention) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (times, values, is_pre).  pandas Series uses its index as time."""
    if hasattr(series, "index") and hasattr(series, "values"):
        t = np.asarray(series.index, dtype=float)
        y = _a(series.values)
    else:
        y = _a(series)
        t = np.arange(len(y), dtype=float)
    return t, y, t < float(t_intervention)


def _fit_line(t: np.ndarray, y: np.ndarray, robust: bool) -> Tuple[float, float]:
    """Return (slope, intercept).  robust=Theil-Sen (median of pairwise slopes)."""
    if robust:
        i, j = np.triu_indices(len(t), k=1)
        dt = t[j] - t[i]
        ok = dt != 0
        slope = float(np.median((y[j] - y[i])[ok] / dt[ok]))
        icpt = float(np.median(y - slope * t))
    else:
        slope, icpt = (float(v) for v in np.polyfit(t, y, 1))
    return slope, icpt


def drift_correct(series, t_intervention: float, method: str = "linear"):
    """Hook: remove pre-window linear drift.  method in {"linear","robust"}.
    Subtracts slope*(t - t_intervention) from the whole series (level at the
    intervention time unchanged), so any post-minus-pre shift attributable to
    the pre-window trend is removed.  Returns same type as input (ndarray/Series)."""
    t, y, pre = _split(series, t_intervention)
    if pre.sum() < 3:
        raise ValueError("need >= 3 pre-intervention samples")
    slope, _ = _fit_line(t[pre], y[pre], robust=(method == "robust"))
    out = y - slope * (t - float(t_intervention))
    if hasattr(series, "index") and hasattr(series, "values"):
        return series.__class__(out, index=series.index)
    return out


def pre_window_effect(series, t_intervention: float, method: str = "linear") -> DriftResult:
    """Effect = mean of post-window residuals from the trend extrapolated from the
    pre window.  SE accounts for residual noise and extrapolation (OLS prediction
    variance for the mean post time; same formula used as an approximation for robust)."""
    t, y, pre = _split(series, t_intervention)
    npre, npost = int(pre.sum()), int((~pre).sum())
    if npre < 3 or npost < 2:
        raise ValueError("need >= 3 pre and >= 2 post samples")
    robust = method == "robust"
    slope, icpt = _fit_line(t[pre], y[pre], robust)
    resid_pre = y[pre] - (icpt + slope * t[pre])
    s2 = float(np.sum(resid_pre ** 2) / (npre - 2)) if npre > 2 else float("nan")
    resid_post = y[~pre] - (icpt + slope * t[~pre])
    eff = float(resid_post.mean())
    tm, tbar = float(t[~pre].mean()), float(t[pre].mean())
    sxx = float(np.sum((t[pre] - tbar) ** 2))
    var_pred = s2 * (1.0 / npre + (tm - tbar) ** 2 / sxx)
    var_post = float(np.var(y[~pre], ddof=1) / npost)
    se = float(np.sqrt(var_pred + var_post))
    naive = float(y[~pre].mean() - y[pre].mean())
    return DriftResult(
        effect=eff, se=se, ci_low=eff - Z95 * se, ci_high=eff + Z95 * se,
        method=f"pre_window_{method}", uncorrected_effect=naive,
        diagnostics={"slope": slope, "intercept": icpt, "pre_resid_var": s2,
                     "n_pre": npre, "n_post": npost,
                     "drift_bias_removed": naive - eff},
    )
