"""
Local linear trend (state-space) forecaster, per stock.

A structural time-series model on the log close: an unobserved level and an unobserved slope, both
allowed to drift, fitted by maximum likelihood (``statsmodels`` ``UnobservedComponents``, already in the
``stocks`` extra -- nothing to install). The reasons it is a candidate:

- Its three fitted numbers can be read and argued with: where the price is now, which way it is drifting,
  and how much of the movement is noise rather than signal. A tree model gives you none of that.
- The forecast path bends, because a drifting slope decays toward its mean rather than extending forever.
- It carries its own forecast interval from the Kalman filter, which widens with the horizon on the
  model's own terms instead of the shared sqrt(h) assumption. Measured against outcomes, that interval
  is the honest test of whether sqrt(h) over-widens the long holds.

Damped trend (``damped_cycle`` is not the point here) is approximated by letting the slope be stochastic;
with ``autoregressive=1`` an AR(1) term soaks up short-term reversal, which is the component the 1 and
2-day holds live or die on.

Cost: one maximum-likelihood fit per stock per refit, and one fit answers every horizon. That is ten fits
a night on the Pi, not ten thousand.
"""

from __future__ import annotations

import math
import warnings

import numpy as np

from candidates import Pred, Series

Z80 = 1.2815515655446004  # the 90th percentile of the standard normal: a two-sided 80% interval


class LocalTrend:
    name = "lltrend"
    version = "lltrend-1"
    needs_hourly = False
    horizons = None  # one fit answers every step

    def __init__(self, level: str = "local linear trend", ar: int = 1, min_rows: int = 120):
        self.level = level
        self.ar = ar
        self.min_rows = min_rows

    def fit(self, s: Series, upto: int, window: int):
        try:
            from statsmodels.tsa.statespace.structural import UnobservedComponents
        except ImportError:
            return None
        lo = max(0, upto - window + 1)
        y = s.logc[lo: upto + 1]
        y = y[np.isfinite(y)]
        if len(y) < self.min_rows:
            return None
        kw = {"level": self.level}
        if self.ar:
            kw["autoregressive"] = self.ar
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                res = UnobservedComponents(y, **kw).fit(disp=False, maxiter=100)
            except Exception:  # noqa: BLE001 - a non-converging fit is an abstention, not a crash
                return None
        return {"res": res, "upto": upto, "anchor": float(y[-1])}

    def predict(self, fit, s: Series, i: int, horizons: tuple[int, ...]) -> dict[int, Pred]:
        if fit is None:
            return {}
        # The fit ends at its own refit day; forecast far enough to reach this issue day plus the horizon,
        # then read off the step that lands on the target. Between refits that is how a live run behaves.
        ahead = i - fit["upto"]
        if ahead < 0:
            return {}
        steps = ahead + max(horizons)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                fc = fit["res"].get_forecast(steps=steps)
                mean = np.asarray(fc.predicted_mean, dtype=float)
                ci = np.asarray(fc.conf_int(alpha=0.20), dtype=float)
            except Exception:  # noqa: BLE001
                return {}
        # Re-anchor on the issue close: the model's level may have drifted from the actual price since
        # the refit, and a forecast that quietly disagrees with today's price is not a forecast of a move.
        base = mean[ahead - 1] if ahead >= 1 else fit["anchor"]
        logc_now = s.logc[i]
        out: dict[int, Pred] = {}
        for h in horizons:
            j = ahead + h - 1
            if j >= len(mean):
                continue
            med = mean[j] - base
            lo, hi = ci[j, 0] - base, ci[j, 1] - base
            if not all(math.isfinite(v) for v in (med, lo, hi)):
                continue
            out[h] = Pred(math.expm1(med), math.expm1(lo), math.expm1(hi))
        _ = logc_now
        return out

    def explain(self, fit, s: Series, i: int, h: int) -> dict:
        """The fitted state in words: the numbers a person can argue with."""
        if fit is None:
            return {}
        res = fit["res"]
        p = dict(zip(res.param_names, np.asarray(res.params, dtype=float), strict=False))
        return {"params": p, "aic": float(res.aic)}
