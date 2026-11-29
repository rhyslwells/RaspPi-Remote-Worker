"""
Forecast models. Each takes the daily closes up to the issue date (oldest first) and the horizons
in trading days, and returns the median simple return it expects over each horizon.

Every model sees only the closes it is given, and the fitted ones refit on every call, so a
backtest is walk-forward by construction: the forecast for a day never uses a later close.
The spread (the q10 to q90 band) is shared by all models, from recent volatility (``sigma``).

Families:
- baselines (``naive``, ``seasonal_naive``): the bars to beat; nothing is fitted
- rules (``drift_60``, ``momentum_20``, ``mean_reversion_20``, ``trend_21``): a few lines of numpy
- statistical (``ets``, ``theta``, ``arima``): statsmodels, refit on the last FIT_WINDOW closes
- ``ensemble``: the average of the rules and statistical models
"""

import math
import warnings
from collections.abc import Callable

import numpy as np

WARMUP = 61  # closes needed before the first forecast: 60 daily returns
FIT_WINDOW = 250  # closes (about a trading year) the statistical models are fitted on
SEASON = 5  # trading days in a week, the only calendar cycle daily bars could have

Forecast = dict[int, float]  # horizon in trading days -> median simple return


def _per_h(fn: Callable[[np.ndarray, int], float]) -> Callable[[np.ndarray, tuple], Forecast]:
    """Turn a one-horizon rule into a model that answers every horizon."""
    return lambda closes, horizons: {h: fn(closes, h) for h in horizons}


def _from_log_path(log_last: float, path: np.ndarray, horizons: tuple) -> Forecast:
    """Returns from a forecast path of log prices (path[k] is k + 1 sessions ahead)."""
    return {h: math.exp(float(path[h - 1]) - log_last) - 1 for h in horizons}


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


# --- statistical (statsmodels, imported on first use) ------------------------------------------


def ets(closes: np.ndarray, horizons: tuple) -> Forecast:
    """Exponential smoothing with a damped trend (Holt) on log prices: a smoothed level plus a
    trend that fades out, so long horizons are not straight-line extrapolations."""
    from statsmodels.tsa.holtwinters import ExponentialSmoothing

    y = np.log(closes[-FIT_WINDOW:])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(y, trend="add", damped_trend=True).fit()
    return _from_log_path(y[-1], fit.forecast(max(horizons)), horizons)


def theta(closes: np.ndarray, horizons: tuple) -> Forecast:
    """The Theta method on log prices: simple exponential smoothing plus half the slope of a
    straight line through the window. Simple, and strong in forecasting competitions."""
    from statsmodels.tsa.forecasting.theta import ThetaModel

    y = np.log(closes[-FIT_WINDOW:])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ThetaModel(y, deseasonalize=False).fit()
    return _from_log_path(y[-1], np.asarray(fit.forecast(max(horizons))), horizons)


def arima(closes: np.ndarray, horizons: tuple) -> Forecast:
    """ARIMA(1,0,0) with a constant on daily log returns: tomorrow's return leans on today's
    by a fitted amount, fading back to the long-run average return over the next few days."""
    from statsmodels.tsa.arima.model import ARIMA

    r = np.diff(np.log(closes[-FIT_WINDOW:]))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ARIMA(r, order=(1, 0, 0), trend="c").fit()
    cum = np.cumsum(fit.forecast(max(horizons)))
    return {h: math.exp(float(cum[h - 1])) - 1 for h in horizons}


# name -> (model, version recorded with each forecast). Change a model's maths: bump its version.
MODELS: dict[str, tuple[Callable[[np.ndarray, tuple], Forecast], str]] = {
    "naive": (_per_h(naive), "naive-1"),
    "seasonal_naive": (_per_h(seasonal_naive), "snaive5-1"),
    "drift_60": (_per_h(drift_60), "drift60-1"),
    "momentum_20": (_per_h(momentum_20), "mom20-1"),
    "mean_reversion_20": (_per_h(mean_reversion_20), "meanrev20-1"),
    "trend_21": (_per_h(trend_21), "trend21-1"),
    "ets": (ets, "ets-damped-250-1"),
    "theta": (theta, "theta-250-1"),
    "arima": (arima, "arima100-250-1"),
}
BASELINES = ("naive", "seasonal_naive")
ENSEMBLE = ("ensemble", "ens-1")  # mean of every model that is not a baseline
NAMES = [*MODELS, ENSEMBLE[0]]  # every model name this forecaster writes


def forecast_all(closes: np.ndarray, horizons: tuple) -> dict[str, tuple[Forecast, str]]:
    """Every model's forecast for one issue date: {name: ({horizon: return}, version)}.

    A model that fails on this window (a statistical fit that does not converge, say) is left
    out for that date rather than stopping the run; the ensemble averages whoever answered."""
    out: dict[str, tuple[Forecast, str]] = {}
    for name, (fn, version) in MODELS.items():
        try:
            preds = fn(closes, horizons)
        except Exception:  # noqa: BLE001 - one bad fit must not stop the other models
            continue
        if all(math.isfinite(v) for v in preds.values()):
            out[name] = (preds, version)
    members = [p for name, (p, _) in out.items() if name not in BASELINES]
    if members:
        out[ENSEMBLE[0]] = ({h: float(np.mean([p[h] for p in members])) for h in horizons}, ENSEMBLE[1])
    return out


def sigma(closes: np.ndarray, h: int) -> float:
    """Spread of an h-session return: recent daily volatility times sqrt(h)."""
    return float(np.std(np.diff(np.log(closes[-WARMUP:])), ddof=1)) * math.sqrt(h)
