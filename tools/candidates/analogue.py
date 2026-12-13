"""
Analogue (k-nearest-neighbour) forecaster: "the last time this stock looked like this, here is what
happened next".

The state of a stock on a day is its recent run of volatility-scaled daily returns (plus, optionally, the
peer group's). The model finds the ``k`` days in this stock's own past whose state was closest, and
averages what actually happened over the following h days. Three things follow from that, and they are
the reasons this candidate exists:

- It is per-stock by construction. It cannot borrow another stock's history even in principle.
- Its median path *bends*, because it is an average of real price paths rather than a slope projected
  forward. A straight line is what a model produces when its only answer is a drift rate.
- It has a band of its own, from how much the analogues disagree. When the neighbours tell the same
  story the band is genuinely narrow; when they scatter it is honestly wide. Every live model instead
  shares one volatility band, so no live model can be more confident than any other on a given day.

It is also the easiest model here to explain: ``explain()`` names the dates it is copying.

No look-ahead: a neighbour is only usable if its own outcome window closed on or before the fit day, so
the model never averages a future it could not have seen.
"""

from __future__ import annotations

import math

import numpy as np

from candidates import Pred, Series, scaled_target, unscale


class Analogue:
    name = "analogue"
    version = "analogue-1"
    needs_hourly = False
    horizons = None  # cheap at every step: the neighbours do not depend on h

    def __init__(self, lookback: int = 10, k: int = 25, use_peer: bool = True, min_rows: int = 80):
        self.lookback = lookback   # days of recent returns that define "what it looks like now"
        self.k = k                 # neighbours averaged
        self.use_peer = use_peer   # include the peer group's returns in the state
        self.min_rows = min_rows

    # --- state ---------------------------------------------------------------------------------

    def _states(self, s: Series) -> np.ndarray:
        """One row per day: the last ``lookback`` volatility-scaled daily returns, and the same for the
        peer group. Row t uses returns up to and including day t, so it is causal."""
        n = len(s)
        scaled = s.ret1 / s.vol
        parts = [scaled]
        if self.use_peer:
            parts.append(s.peer / s.vol)
        cols = []
        for arr in parts:
            for lag in range(self.lookback):
                c = np.full(n, np.nan)
                if lag:
                    c[lag:] = arr[:-lag]
                else:
                    c[:] = arr
                cols.append(c)
        return np.column_stack(cols)

    def fit(self, s: Series, upto: int, window: int):
        states = self._states(s)
        lo = max(0, upto - window + 1)
        rows = np.arange(lo, upto + 1)
        usable = rows[np.isfinite(states[rows]).all(axis=1)]
        if len(usable) < self.min_rows:
            return None
        return {"states": states, "rows": usable, "upto": upto}

    # --- forecast ------------------------------------------------------------------------------

    def predict(self, fit, s: Series, i: int, horizons: tuple[int, ...]) -> dict[int, Pred]:
        if fit is None:
            return {}
        now = fit["states"][i]
        if not np.isfinite(now).all():
            return {}
        vol_now = s.vol[i]
        if not math.isfinite(vol_now) or vol_now <= 0:
            return {}
        out: dict[int, Pred] = {}
        for h in horizons:
            # a neighbour's outcome window must have closed by the fit day, else this peeks at the future
            cand = fit["rows"][fit["rows"] + h <= fit["upto"]]
            if len(cand) < self.min_rows:
                continue
            d = np.linalg.norm(fit["states"][cand] - now, axis=1)
            take = cand[np.argsort(d)[: self.k]]
            z = scaled_target(s.logc, s.vol, take, h)
            z = z[np.isfinite(z)]
            if len(z) < max(5, self.k // 3):
                continue
            med, q10, q90 = np.percentile(z, [50, 10, 90])
            out[h] = Pred(unscale(float(med), vol_now, h),
                          unscale(float(q10), vol_now, h),
                          unscale(float(q90), vol_now, h))
        return out

    # --- why ------------------------------------------------------------------------------------

    def explain(self, fit, s: Series, i: int, h: int, top: int = 8) -> list[tuple[str, float]]:
        """The dates this forecast is copying, nearest first, with the move that followed each.
        This is the whole reason to prefer this model when two models score alike."""
        if fit is None:
            return []
        now = fit["states"][i]
        cand = fit["rows"][fit["rows"] + h <= fit["upto"]]
        if not np.isfinite(now).all() or len(cand) == 0:
            return []
        d = np.linalg.norm(fit["states"][cand] - now, axis=1)
        take = cand[np.argsort(d)[:top]]
        return [(str(s.dates[t]), float(s.closes[t + h] / s.closes[t] - 1)) for t in take]
