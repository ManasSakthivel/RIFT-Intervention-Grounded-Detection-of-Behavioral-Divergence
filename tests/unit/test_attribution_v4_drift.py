import numpy as np
from rift.attribution_v4.drift import control_arm_effect, pre_window_effect, drift_correct
from rift.cid.cid import compute_cid


def _sim(seed, true_effect=0.0, slope=0.05, n=60, tint=60):
    rng = np.random.default_rng(seed)
    t = np.arange(2 * n, dtype=float)
    y = 10 + slope * t + rng.normal(0, 1.0, len(t))
    y[t >= tint] += true_effect
    return t, y


def test_drift_false_effect_removed_pre_window():
    # no true effect; injected linear drift -> naive reports big false effect
    naive, corr, sig = [], [], 0
    for s in range(30):
        t, y = _sim(s)
        r = pre_window_effect(y, 60)
        naive.append(r.uncorrected_effect); corr.append(r.effect); sig += r.significant
    assert np.mean(naive) > 2.5            # ~ slope*n = 3.0 false effect
    assert abs(np.mean(corr)) < 0.3
    assert sig <= 5                          # nominal ~5% FPR
    t, y = _sim(0)
    assert compute_cid(y[:60], y[60:], "x", "y", 60.0).exceeds_threshold  # uncorrected CID false positive
    yc = drift_correct(y, 60, "robust")
    assert abs(yc[60:].mean() - yc[:60].mean()) < abs(y[60:].mean() - y[:60].mean()) / 3


def test_true_effect_recovered_and_robust():
    t, y = _sim(1, true_effect=4.0)
    for m in ("linear", "robust"):
        r = pre_window_effect(y, 60, m)
        assert abs(r.effect - 4.0) < 1.0 and r.significant


def test_control_arm():
    rng = np.random.default_rng(3)
    drift = lambda n, o: 0.05 * (np.arange(n) + o) + rng.normal(0, 1, n)
    tp, cp = 10 + drift(60, 0), 10 + drift(60, 0)
    tq, cq = 10 + drift(60, 60) + 0.0, 10 + drift(60, 60)
    r = control_arm_effect(tp, tq, cp, cq)
    assert r.uncorrected_effect > 2.5 and abs(r.effect) < 1.2 and not r.significant
    r2 = control_arm_effect(tp, tq + 3, cp, cq)
    assert r2.significant and abs(r2.effect - 3) < 1.2


def test_deterministic_and_pandas():
    import pandas as pd
    t, y = _sim(5)
    a, b = pre_window_effect(y, 60, "robust"), pre_window_effect(y, 60, "robust")
    assert a == b
    s = pd.Series(y, index=t)
    out = drift_correct(s, 60)
    assert isinstance(out, pd.Series) and np.allclose(out.values, drift_correct(y, 60))
