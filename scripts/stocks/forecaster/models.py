"""
Forecast models. Forecasts are daily (horizons in trading days); the feature models take hourly bars as input.

Issued models:
- baselines (``naive``, ``seasonal_naive``): the bars to beat; nothing is fitted
- ``ridge_stock`` (one ridge fit per stock and horizon) and ``ridge_pooled`` (one fit across all stocks):
  closed-form numpy ridge on volatility-scaled hourly-bar features (``features.design``). They abstain on a
  day without features (fewer than 4 hourly bars) or with too little training data
- ``ensemble``: the mean of the two ridges; it abstains when either abstains

The rule functions below (``drift_60``, ``momentum_20``, ``mean_reversion_20``, ``trend_21``) are no longer
issued; the marimo backtest notebook still replays them.

Walk-forward and no look-ahead: a model only sees rows up to the issue day. Ridge fits use rows whose target
close is on or before the last refit day, which is never after the issue day. The spread (q10 to q90 band)
is shared by all models: the EWMA of daily realized variance when hourly data exists (``sigma``), else the
standard deviation of recent daily returns.
"""

import math
from collections.abc import Callable

import numpy as np

from stocks.forecaster import features

WARMUP = 61  # closes needed before the first forecast: 60 daily returns
MIN_ROWS = 120  # training days a stock needs for a ridge fit (the pooled fit needs this per stock)
RIDGE_ALPHA = 1.0
REFIT_EVERY = 21  # backtest: refit every this many issue days; a live run refits every night
SEASON = 5  # trading days in a week, the only calendar cycle daily bars could have

Forecast = dict[int, float]  # horizon in trading days -> median simple return


def _per_h(fn: Callable[[np.ndarray, int], float]) -> Callable[[np.ndarray, tuple], Forecast]:
    """Turn a one-horizon rule into a model that answers every horizon."""
    return lambda closes, horizons: {h: fn(closes, h) for h in horizons}


# --- baselines -------------------------------------------------------------------------------


def naive(closes: np.ndarray, h: int) -> float:
    """No move, so it never trades: the yardstick every other model is judged against."""
    return 0.0


def seasonal_naive(closes: np.ndarray, h: int) -> float:
    """The price h sessions ahead equals the price on the same weekday last week (or the week
    before that): the standard seasonal baseline with a 5-session season. At 5 and 10 sessions it
    is the same as naive; at other lengths it bets on the last few days reversing."""
    k = math.ceil(h / SEASON)
    return float(closes[-1 + h - SEASON * k] / closes[-1] - 1)


# --- rules -----------------------------------------------------------------------------------


def drift_60(closes: np.ndarray, h: int) -> float:
    """The average daily return of the last 60 sessions, carried forward h sessions."""
    mean_log = float(np.mean(np.diff(np.log(closes[-WARMUP:]))))
    return math.exp(mean_log * h) - 1


def momentum_20(closes: np.ndarray, h: int) -> float:
    """The last 20 sessions' pace carried forward: that return, scaled to h sessions."""
    past = closes[-1] / closes[-21] - 1
    return float(past * h / 20)


def mean_reversion_20(closes: np.ndarray, h: int) -> float:
    """The price drifts back toward its 20-session average, closing the gap over 20 sessions
    (all of it by h = 20, a share h / 20 before that). The opposite bet to momentum."""
    gap = float(np.mean(closes[-20:]) / closes[-1] - 1)
    return gap * min(h, 20) / 20


def trend_21(closes: np.ndarray, h: int) -> float:
    """A straight line fitted to the last 21 log closes (about a month), extended h sessions."""
    y = np.log(closes[-21:])
    slope = float(np.polyfit(np.arange(len(y)), y, 1)[0])
    return math.exp(slope * h) - 1


# name -> (model, version recorded with each forecast). Change a model's maths: bump its version.
MODELS: dict[str, tuple[Callable[[np.ndarray, tuple], Forecast], str]] = {
    "naive": (_per_h(naive), "naive-1"),
    "seasonal_naive": (_per_h(seasonal_naive), "snaive5-1"),
}
BASELINES = ("naive", "seasonal_naive")
RIDGE = {"ridge_stock": "ridge-stock-2", "ridge_pooled": "ridge-pooled-2"}
ENSEMBLE = ("ensemble", "ens-2")  # mean of the two ridges
NAMES = [*MODELS, *RIDGE, ENSEMBLE[0]]  # every model name this forecaster writes


def forecast_all(closes: np.ndarray, horizons: tuple,
                 ridge: dict[str, tuple[Forecast, str]] | None = None) -> dict[str, tuple[Forecast, str]]:
    """Every model's forecast for one issue date: {name: ({horizon: return}, version)}.

    ``ridge`` is what ``RidgeBook.predict`` returned for this day. A model that abstains on a horizon is
    missing that horizon; the ensemble has a horizon only where both ridges do."""
    out: dict[str, tuple[Forecast, str]] = {}
    for name, (fn, version) in MODELS.items():
        try:
            preds = fn(closes, horizons)
        except Exception:  # noqa: BLE001 - one bad model must not stop the others
            continue
        if all(math.isfinite(v) for v in preds.values()):
            out[name] = (preds, version)
    for name, (preds, version) in (ridge or {}).items():
        if preds:
            out[name] = (preds, version)
    if all(r in out for r in RIDGE):
        both = [out[r][0] for r in RIDGE]
        mean = {h: (both[0][h] + both[1][h]) / 2 for h in horizons if h in both[0] and h in both[1]}
        if mean:
            out[ENSEMBLE[0]] = (mean, ENSEMBLE[1])
    return out


def sigma(closes: np.ndarray, h: int, ewma: float = float("nan")) -> float:
    """Spread of an h-session return: daily volatility times sqrt(h). Daily volatility is the square root of
    ``ewma`` (EWMA of daily realized variance) when that is available, else the standard deviation of the
    last 60 daily returns."""
    if math.isfinite(ewma) and ewma > 0:
        return math.sqrt(ewma) * math.sqrt(h)
    return float(np.std(np.diff(np.log(closes[-WARMUP:])), ddof=1)) * math.sqrt(h)


# --- ridge -----------------------------------------------------------------------------------


def ridge_fit(X: np.ndarray, y: np.ndarray, alpha: float = RIDGE_ALPHA) -> dict:
    """Closed-form ridge with an unpenalised intercept, on standardised features."""
    mu, sd = X.mean(axis=0), X.std(axis=0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    ym = float(y.mean())
    beta = np.linalg.solve(Z.T @ Z + alpha * np.eye(Z.shape[1]), Z.T @ (y - ym))
    return {"mu": mu, "sd": sd, "ym": ym, "beta": beta, "alpha": alpha, "n": len(y)}


def ridge_predict(fit: dict, x: np.ndarray) -> float:
    return fit["ym"] + float(((x - fit["mu"]) / fit["sd"]) @ fit["beta"])


class RidgeBook:
    """The ridge models over a set of stocks: holds each stock's daily series and features, fits on demand
    and caches the fits. Add every stock first (``add``), then ask for forecasts (``predict``)."""

    def __init__(self, refit_every: int = REFIT_EVERY):
        self.refit_every = refit_every
        self.panel: dict[str, dict] = {}
        self.cache: dict[tuple, dict | None] = {}
        self.latest: dict[tuple, tuple[str, dict]] = {}  # (model, symbol, h) -> (fit day, fit): for model_params

    def add(self, symbol: str, bars) -> None:
        """``bars`` has date, close, rv and late_mom columns, one row per daily bar (rv NaN without hourly data)."""
        X, scale, ew = features.design(bars["close"], bars["rv"], bars["late_mom"])
        self.panel[symbol] = {"dates": bars["date"].to_numpy(dtype=str), "closes": bars["close"].to_numpy(dtype=float),
                              "X": X, "scale": scale, "ewma": ew}

    def has_features(self, symbol: str, i: int) -> bool:
        """True when the issue day at row ``i`` has hourly features, i.e. enough hourly bars. Every model
        forecasts only on such days, so all of them share the same days and the same history."""
        p = self.panel.get(symbol)
        return p is not None and bool(np.isfinite(p["X"][i]).all())

    def fit_day(self, symbol: str, i: int) -> str:
        """The day (a bar date) the ridge fits used for the issue day at row ``i`` were fitted on: the last
        refit day, never after ``i``. A live run refits every night, so it is the issue day itself."""
        return str(self.panel[symbol]["dates"][i - i % self.refit_every])

    def ewma(self, symbol: str, i: int) -> float:
        p = self.panel.get(symbol)
        return float(p["ewma"][i]) if p is not None else float("nan")

    def _rows(self, p: dict, last: int, h: int) -> tuple[np.ndarray, np.ndarray]:
        """Training rows of one stock: issue days t with t + h <= last and a full feature row. Targets are
        h-day log returns divided by scale * sqrt(h)."""
        t = np.arange(0, last - h + 1)
        if len(t) == 0:
            return np.empty((0, len(features.FEATURE_NAMES))), np.empty(0)
        with np.errstate(divide="ignore", invalid="ignore"):
            y = np.log(p["closes"][t + h] / p["closes"][t]) / (p["scale"][t] * math.sqrt(h))
        X = p["X"][t]
        ok = np.isfinite(X).all(axis=1) & np.isfinite(y)
        return X[ok], y[ok]

    def _fit_stock(self, symbol: str, h: int, last: int):
        key = ("ridge_stock", symbol, h, last)
        if key not in self.cache:
            X, y = self._rows(self.panel[symbol], last, h)
            self.cache[key] = ridge_fit(X, y) if len(y) >= MIN_ROWS else None
        return self.cache[key]

    def _fit_pooled(self, h: int, day: str):
        key = ("ridge_pooled", "ALL", h, day)
        if key not in self.cache:
            parts = []
            for p in self.panel.values():
                last = int(np.searchsorted(p["dates"], day, side="right")) - 1  # newest bar on or before day
                parts.append(self._rows(p, last, h))
            X = np.vstack([a for a, _ in parts])
            y = np.concatenate([b for _, b in parts])
            self.cache[key] = ridge_fit(X, y) if len(y) >= MIN_ROWS * len(self.panel) else None
        return self.cache[key]

    def predict(self, symbol: str, i: int, horizons: tuple) -> dict[str, tuple[Forecast, str]]:
        """{model: (forecast by horizon, version)} for the issue day at row ``i``. Empty when the day has no
        features; a horizon is missing where that model has too little training data."""
        p = self.panel[symbol]
        x = p["X"][i]
        if not np.isfinite(x).all():
            return {}
        r = i - i % self.refit_every  # last refit day: never after i
        out: dict[str, tuple[Forecast, str]] = {name: ({}, v) for name, v in RIDGE.items()}
        for h in horizons:
            for name, fit, who in (("ridge_stock", self._fit_stock(symbol, h, r), symbol),
                                   ("ridge_pooled", self._fit_pooled(h, p["dates"][r]), "ALL")):
                if fit is None:
                    continue
                ret = math.exp(ridge_predict(fit, x) * p["scale"][i] * math.sqrt(h)) - 1
                if math.isfinite(ret):
                    out[name][0][h] = ret
                    self.latest[(name, who, h)] = (str(p["dates"][r]), fit)
        return out
