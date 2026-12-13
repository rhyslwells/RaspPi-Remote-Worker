"""
The q10-q90 band, per stock and per hold length.

Until now every model on a given day shared one band: the EWMA of daily realized variance times
sqrt(h), read off a normal curve at +/-1.2816 (``models.sigma`` and ``engine.Z90``). It is honest -- it
holds about 80% of outcomes -- but it is the same width for every model and it makes three assumptions
that the stored history says are wrong, each in a measurable way and each differently at each hold
length. This module replaces it with a band fitted per stock and per hold, from three parts:

1. **How volatile the next h days will be** (``har_fit``). A HAR regression of the realized variance
   actually coming over the next h days on today's EWMA variance and its 5- and 21-day averages. Measured
   out of sample on the stored bars, this beats the EWMA alone by about 8% at 21 days (AMZN and JPM ~14%)
   and by about 0.5% at 1 day -- so it earns its place at the long holds and is close to free at the short
   ones. The inputs are the ones ``features.py`` already computes.

2. **Whether h days of variance really is h times one day's** (``variance_ratio``). sqrt(h) assumes daily
   moves are independent. Over the stored history they are not, and by how much is a property of the
   stock: at 21 days the ratio measures 0.695 for V and 0.795 for SHEL (moves partly undo, so the sqrt(h)
   band is up to 17% too wide) but 1.170 for NFLX (moves compound, so it is too narrow). This is the part
   that most deserves the name "the nature of that stock", and it is one number per stock per hold.

3. **The shape of the band, which is not symmetric** (``quantile_shape``). Standardised returns are not
   normal. Their empirical 80% interval is 0.93x the normal one at 1 day -- which is why the live 1-day
   band covers 84.8% of outcomes when it is aiming at 80% -- and at 21 days it is right-skewed
   (-1.15 below, +1.48 above), so a symmetric band is too wide below and too narrow above.

Every parameter is estimated only from bars up to the fit day, so a backtest cannot peek. Per-stock
estimates from a short history are noisy, so parts 2 and 3 are **shrunk toward the pooled value** by
sample size: a stock with little history gets close to the all-stock answer and earns its own as evidence
accumulates. That is a bias-variance trade, not a compromise with the per-stock principle -- an
unshrunk per-stock variance ratio from 30 independent observations is mostly noise, and a band built on
noise is worse than the one it replaces.

The band this produces is still centred on whatever median the model forecast: it changes the width and
the shape, never the call.
"""

import json
import math

import numpy as np
import pandas as pd

Z80 = 1.2815515655446004  # the normal 90th percentile: the symmetric band's half-width, and the shrink target
HAR_MIN_ROWS = 120        # rows a HAR fit needs before it is preferred to the EWMA alone
VR_MIN_INDEP = 8          # independent h-day outcomes before a per-stock variance ratio counts at all
VR_SHRINK_N = 40          # independent outcomes at which a per-stock estimate gets half the weight
Q_MIN_ROWS = 150          # standardised returns needed before per-stock quantiles count at all
Q_SHRINK_N = 400          # rows at which per-stock quantiles get half the weight
VR_CLIP = (0.5, 1.6)      # a variance ratio outside this is an artefact, not a property
FLOOR = 1e-12

VERSION = "band-2"  # bump when any of the three parts changes: stored bands are never rewritten


def inputs(bars) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(log closes, daily realized variance, its EWMA) for one stock's daily bars.

    Realized variance comes from the hourly bars where they exist and from the day's squared close-to-close
    return where they do not, so the band is defined over the whole daily history and not only the ~700
    days with hourly data. Both callers (``engine.run`` and ``ag.run``) build their book through here, so
    every model's band rests on exactly the same numbers."""
    closes = bars["close"].to_numpy(dtype=float)
    logc = np.log(closes)
    ret1 = np.concatenate([[np.nan], np.diff(logc)]) if len(logc) else np.empty(0)
    raw = bars["rv"].to_numpy(dtype=float) if "rv" in bars else np.full(len(closes), np.nan)
    rv = np.where(np.isfinite(raw), raw, ret1**2)
    return logc, rv, _ewma(rv)


def _ewma(rv: np.ndarray, lam: float = 0.94) -> np.ndarray:
    """EWMA of daily realized variance; a missing day carries the previous value. Same recursion as
    ``features.ewma_rv``, repeated here so this module stands on its own."""
    out = np.full(len(rv), np.nan)
    cur = np.nan
    for t, v in enumerate(rv):
        if np.isfinite(v):
            cur = v if np.isnan(cur) else lam * cur + (1 - lam) * v
        out[t] = cur
    return out


# --- part 1: how volatile the next h days will be --------------------------------------------------


def har_design(rv: np.ndarray, ewma: np.ndarray) -> np.ndarray:
    """HAR inputs for every day: 1, log EWMA variance, log 5-day mean variance, log 21-day mean variance.
    Causal: row t uses only days up to t."""
    s = pd.Series(rv)
    rv5 = s.rolling(5, min_periods=3).mean().to_numpy()
    rv21 = s.rolling(21, min_periods=10).mean().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.column_stack([
            np.ones(len(rv)),
            np.log(np.maximum(ewma, FLOOR)),
            np.log(np.maximum(rv5, FLOOR)),
            np.log(np.maximum(rv21, FLOOR)),
        ])


def har_target(rv: np.ndarray, h: int) -> np.ndarray:
    """log of the mean daily realized variance over the h days *after* each day. NaN where it is not
    yet complete, which is what keeps a fit from using an unfinished future."""
    out = np.full(len(rv), np.nan)
    for t in range(len(rv) - h):
        w = rv[t + 1: t + 1 + h]
        if np.isfinite(w).all() and w.mean() > 0:
            out[t] = math.log(w.mean())
    return out


def har_fit(rv: np.ndarray, ewma: np.ndarray, h: int, upto: int) -> dict | None:
    """Least squares on rows 0..upto whose h-day outcome closed by ``upto``. None when too thin, and the
    caller then falls back to the EWMA alone."""
    X, y = har_design(rv, ewma), har_target(rv, h)
    rows = np.arange(0, max(0, upto - h + 1))
    if len(rows) == 0:
        return None
    ok = rows[np.isfinite(X[rows]).all(axis=1) & np.isfinite(y[rows])]
    if len(ok) < HAR_MIN_ROWS:
        return None
    beta, *_ = np.linalg.lstsq(X[ok], y[ok], rcond=None)
    resid = y[ok] - X[ok] @ beta
    return {"beta": beta.tolist(), "n": int(len(ok)),
            # a log-space fit predicts the median, not the mean: this puts it back on the mean
            "bias": float(0.5 * np.var(resid, ddof=1))}


def har_sigma(fit: dict | None, rv: np.ndarray, ewma: np.ndarray, i: int) -> float:
    """Forecast daily volatility for the h days after day ``i``. Falls back to sqrt(EWMA) without a fit."""
    ew = float(ewma[i]) if i < len(ewma) else float("nan")
    fallback = math.sqrt(ew) if math.isfinite(ew) and ew > 0 else float("nan")
    if fit is None:
        return fallback
    x = har_design(rv, ewma)[i]
    if not np.isfinite(x).all():
        return fallback
    lv = float(x @ np.asarray(fit["beta"])) + fit["bias"]
    if not math.isfinite(lv) or lv > 0 or lv < -40:  # a daily variance above 1.0 is an artefact
        return fallback
    return math.sqrt(math.exp(lv))


# --- part 2: does h days of variance equal h times one day's? ---------------------------------------


def variance_ratio(logc: np.ndarray, h: int, upto: int, pooled: float = 1.0) -> tuple[float, int]:
    """(ratio, independent outcomes) for this stock at this hold, from closes up to ``upto``, shrunk
    toward ``pooled``. A ratio below 1 means h-day moves partly undo each other, so the sqrt(h) band is
    too wide; above 1 they compound and it is too narrow."""
    lp = logc[: upto + 1]
    lp = lp[np.isfinite(lp)]
    if len(lp) < 2 * h + 2:
        return pooled, 0
    r1 = np.diff(lp)
    v1 = float(np.var(r1, ddof=1))
    rh = lp[h:] - lp[:-h]
    if v1 <= 0 or len(rh) < 2:
        return pooled, 0
    raw = float(np.var(rh, ddof=1)) / (h * v1)
    n_indep = int(len(rh) / h)  # overlapping windows: only this many are independent
    if n_indep < VR_MIN_INDEP or not math.isfinite(raw):
        return pooled, n_indep
    w = n_indep / (n_indep + VR_SHRINK_N)  # 0 with no evidence, 0.5 at VR_SHRINK_N
    return float(np.clip(w * raw + (1 - w) * pooled, *VR_CLIP)), n_indep


def pooled_variance_ratio(by_symbol: dict[str, np.ndarray], h: int, upto: dict[str, int]) -> float:
    """The all-stock variance ratio at this hold: the shrink target, so one stock's thin estimate is
    pulled toward what every stock together says rather than toward an assumption."""
    vals = []
    for sym, logc in by_symbol.items():
        raw, n = variance_ratio(logc, h, upto.get(sym, len(logc) - 1), pooled=float("nan"))
        if math.isfinite(raw) and n >= VR_MIN_INDEP:
            vals.append(raw)
    return float(np.clip(np.median(vals), *VR_CLIP)) if vals else 1.0


# --- part 3: the shape of the band ------------------------------------------------------------------


def standardised(logc: np.ndarray, sigma_daily: np.ndarray, h: int, upto: int) -> np.ndarray:
    """h-day log returns up to ``upto``, each divided by the volatility forecast standing on its issue day
    times sqrt(h). If parts 1 and 2 are right these have a standard deviation near 1, and what is left is
    their shape."""
    rows = np.arange(0, max(0, upto - h + 1))
    if len(rows) == 0:
        return np.empty(0)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (logc[rows + h] - logc[rows]) / (sigma_daily[rows] * math.sqrt(h))
    return z[np.isfinite(z)]


def quantile_shape(z: np.ndarray, pooled: tuple[float, float] | None = None) -> tuple[float, float]:
    """(z10, z90) for standardised h-day returns, shrunk toward the pooled shape and then toward the
    normal +/-1.2816. Returned as the multiples of forecast volatility that bound an 80% interval, so
    they are allowed to be asymmetric -- which at 21 days they are."""
    target = pooled if pooled is not None else (-Z80, Z80)
    if len(z) < Q_MIN_ROWS:
        return target
    lo, hi = np.percentile(z, [10, 90])
    w = len(z) / (len(z) + Q_SHRINK_N)
    out = (w * float(lo) + (1 - w) * target[0], w * float(hi) + (1 - w) * target[1])
    # a shape that implies a band narrower than half the normal one is an artefact of a short sample
    return (min(out[0], -0.5 * Z80), max(out[1], 0.5 * Z80))


# --- putting it together ----------------------------------------------------------------------------


class BandBook:
    """Every band parameter for a set of stocks, fitted on demand and cached, exactly as ``RidgeBook``
    does for the ridge fits. Add each stock, then ask for a band.

    One instance serves a whole run: the pooled shrink targets need every stock, so they are computed
    once per (hold, fit day) and shared.
    """

    def __init__(self, refit_every: int = 21):
        self.refit_every = refit_every  # 1 for a live run (refit nightly), REFIT_EVERY in a backtest
        self.panel: dict[str, dict] = {}
        self.cache: dict[tuple, dict] = {}
        self.latest: dict[tuple, tuple[int, dict]] = {}  # (symbol, h) -> (fit row, params): for model_params

    def fit_row(self, i: int) -> int:
        """The last refit row on or before issue row ``i``, on the same schedule as ``RidgeBook``."""
        return i - i % self.refit_every

    def has(self, symbol: str) -> bool:
        return symbol in self.panel

    def add_bars(self, symbol: str, bars) -> None:
        """Add a stock straight from its daily bars."""
        self.add(symbol, *inputs(bars))

    def add(self, symbol: str, logc: np.ndarray, rv: np.ndarray, ewma: np.ndarray) -> None:
        """``rv`` is daily realized variance (NaN before hourly data) with squared daily returns as the
        fallback, so the band is defined over the whole history. ``ewma`` is its EWMA."""
        self.panel[symbol] = {"logc": logc, "rv": rv, "ewma": ewma}

    def _pooled(self, h: int, upto: int) -> dict:
        key = ("pooled", h, upto)
        if key not in self.cache:
            logcs = {s: p["logc"] for s, p in self.panel.items()}
            ups = {s: min(upto, len(p["logc"]) - 1) for s, p in self.panel.items()}
            self.cache[key] = {"vr": pooled_variance_ratio(logcs, h, ups)}
        return self.cache[key]

    def params(self, symbol: str, h: int, upto: int) -> dict:
        """The fitted band parameters for this stock and hold as of day ``upto``. Cached per fit day, so a
        walk-forward refits on the same schedule as the models."""
        key = (symbol, h, upto)
        if key in self.cache:
            return self.cache[key]
        p = self.panel[symbol]
        pooled_vr = self._pooled(h, upto)["vr"]
        har = har_fit(p["rv"], p["ewma"], h, upto)
        vr, n_indep = variance_ratio(p["logc"], h, upto, pooled=pooled_vr)
        sig_daily = np.array([har_sigma(har, p["rv"], p["ewma"], t) for t in range(upto + 1)])
        z = standardised(p["logc"], sig_daily * math.sqrt(vr), h, upto)
        z10, z90 = quantile_shape(z)
        out = {"har": har, "vr": vr, "vr_n": n_indep, "z10": z10, "z90": z90,
               "n_z": int(len(z)), "version": VERSION}
        self.cache[key] = out
        self.latest[(symbol, h)] = (upto, out)
        return out

    def band_at(self, symbol: str, h: int, i: int, median_ret: float) -> tuple[float, float, float]:
        """``band`` with the fit day taken from this book's refit schedule: what a caller issuing on day
        ``i`` wants, and the only form that cannot accidentally use a fit from the future."""
        return self.band(symbol, h, i, self.fit_row(i), median_ret)

    def band(self, symbol: str, h: int, i: int, upto: int, median_ret: float) -> tuple[float, float, float]:
        """(q10 return, q90 return, half-width in return units) around ``median_ret`` for a forecast
        issued on day ``i`` from parameters fitted as of ``upto``. The half-width is what ``p_up`` is read
        off, so a caller does not have to reconstruct it."""
        p = self.panel[symbol]
        pr = self.params(symbol, h, upto)
        sig = har_sigma(pr["har"], p["rv"], p["ewma"], i) * math.sqrt(h * pr["vr"])
        if not math.isfinite(sig) or sig <= 0:
            return float("nan"), float("nan"), float("nan")
        lo = math.expm1(math.log1p(median_ret) + pr["z10"] * sig)
        hi = math.expm1(math.log1p(median_ret) + pr["z90"] * sig)
        return lo, hi, (hi - lo) / 2

    def store(self, symbol: str, h: int, upto: int) -> str:
        """The parameters as JSON for ``model_params``: the band is now fitted, so it is recorded like
        any other fit and the dashboard can say when it was last refreshed."""
        pr = dict(self.params(symbol, h, upto))
        return json.dumps(pr)
