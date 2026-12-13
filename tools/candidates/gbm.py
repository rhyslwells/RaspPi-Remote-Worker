"""
Per-stock gradient-boosted trees (LightGBM), one model per stock and horizon.

This is the non-linear counterpart of ``ridge_stock``: the same job -- predict the volatility-scaled
h-day return from a handful of features -- without the assumption that the relationship is a straight
line. It answers one question the others cannot: is linearity what is holding the per-stock models back,
or is it the amount of data?

Two warnings, recorded here so the result is read honestly:

- On the Pi this needs ``lightgbm``, which today arrives only with the 2 GB ``autogluon`` extra. If this
  candidate wins, promoting ``lightgbm`` into the ``stocks`` extra is an ask-first dependency change.
- It is the least explainable candidate. Gains per feature are printed by ``explain()``, but there is no
  sentence you can put on a suggestion card. Weigh that against any accuracy it buys.

Quantile bands are fitted alongside the median (three objectives per stock and horizon), so this
candidate has a band of its own rather than borrowing the shared volatility one. That triples the fits,
which is why it answers only the five scored holds and not all 21 path steps.
"""

from __future__ import annotations

import math

import numpy as np

from candidates import FEATURE_NAMES, Pred, Series, scaled_target, unscale

PARAMS = {
    "objective": "quantile", "verbosity": -1, "n_estimators": 120, "learning_rate": 0.05,
    # A 252-row window cannot support a deep tree: these are the knobs that stop it memorising.
    "num_leaves": 7, "min_child_samples": 20, "max_depth": 3,
    "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8,
    "reg_lambda": 1.0,
}
QUANTILES = (0.10, 0.50, 0.90)


class Gbm:
    name = "gbm"
    version = "gbm-1"
    needs_hourly = False
    horizons = (1, 2, 5, 10, 21)  # the scored holds only: three fits per horizon is enough work

    def __init__(self, min_rows: int = 150, extra_hourly: bool = False):
        self.min_rows = min_rows
        self.extra_hourly = extra_hourly  # add the live models' hourly features where they exist

    def _design(self, s: Series) -> np.ndarray:
        cols = [s.feats[c].to_numpy(dtype=float) for c in FEATURE_NAMES]
        if self.extra_hourly:
            with np.errstate(divide="ignore", invalid="ignore"):
                cols += [np.log(np.maximum(s.rv, 1e-12)) - 2 * np.log(s.vol), s.late_mom / s.vol]
        return np.column_stack(cols)

    def fit(self, s: Series, upto: int, window: int):
        import lightgbm as lgb

        X = self._design(s)
        lo = max(0, upto - window + 1)
        fits: dict[int, dict] = {}
        for h in self.horizons:
            t = np.arange(lo, upto - h + 1)  # the target close must be on or before the fit day
            if len(t) == 0:
                continue
            y = scaled_target(s.logc, s.vol, t, h)
            ok = np.isfinite(X[t]).all(axis=1) & np.isfinite(y)
            if ok.sum() < self.min_rows:
                continue
            Xt, yt = X[t][ok], y[ok]
            per_q = {}
            for q in QUANTILES:
                m = lgb.LGBMRegressor(**PARAMS, alpha=q)
                m.fit(Xt, yt)
                per_q[q] = m
            fits[h] = {"models": per_q, "n": int(ok.sum())}
        return {"X": X, "by_h": fits} if fits else None

    def predict(self, fit, s: Series, i: int, horizons: tuple[int, ...]) -> dict[int, Pred]:
        if fit is None:
            return {}
        x = fit["X"][i]
        vol_now = s.vol[i]
        if not np.isfinite(x).all() or not math.isfinite(vol_now) or vol_now <= 0:
            return {}
        row = x.reshape(1, -1)
        out: dict[int, Pred] = {}
        for h in horizons:
            got = fit["by_h"].get(h)
            if got is None:
                continue
            z = {q: float(m.predict(row)[0]) for q, m in got["models"].items()}
            lo, med, hi = z[0.10], z[0.50], z[0.90]
            lo, hi = min(lo, med), max(hi, med)  # quantile crossing: keep the band around the median
            out[h] = Pred(unscale(med, vol_now, h), unscale(lo, vol_now, h), unscale(hi, vol_now, h))
        return out

    def explain(self, fit, s: Series, i: int, h: int) -> dict:
        got = (fit or {}).get("by_h", {}).get(h)
        if got is None:
            return {}
        m = got["models"][0.50]
        names = list(FEATURE_NAMES) + (["log_rv", "late_mom"] if self.extra_hourly else [])
        return {"rows": got["n"],
                "gain": dict(sorted(zip(names, m.booster_.feature_importance("gain"), strict=False),
                                    key=lambda kv: -kv[1]))}
