"""
Features from hourly bars. Pure functions on DataFrames and arrays; no database access.

``daily_features`` turns hourly bars into one row per (symbol, exchange-local date) with the day's realized
volatility (RV) and late-session momentum. ``ewma_rv`` and ``design`` build the ridge models' inputs from
those. Everything here is causal: a row only depends on that day and earlier days, so a value computed once
over a whole history is the same value a model would have seen on that day.
"""

import numpy as np
import pandas as pd

from stocks.collector import config

LAMBDA = 0.94  # EWMA decay of daily realized variance
FEATURE_NAMES = ["log_rv", "log_rv5", "log_rv21", "late_mom", "ret1", "ret5", "ret21"]
_FLOOR = 1e-12  # keeps log() finite on a flat day


def daily_features(bars: pd.DataFrame, tz) -> pd.DataFrame:
    """One row per (symbol, local date): ``rv``, ``late_mom``, ``n_bars``.

    ``bars`` has symbol, ts (UTC, ISO text or datetime) and close. ``tz`` is an IANA name for every symbol,
    or a dict symbol -> name. rv is the realized variance of the day's close-to-close return: the squared log
    returns between consecutive hourly closes inside the local day plus the squared return from the previous
    day's last hourly close to this day's first hourly close (the overnight gap and the first hour; without it
    about two thirds of the variance is missing and every band built on it is too narrow). The first day of a
    symbol has no previous close, so its rv is NaN. late_mom is the log return over the last two hourly bars.
    A day with fewer than HOURLY_MIN_BARS bars has NaN for both."""
    cols = ["symbol", "date", "rv", "late_mom", "n_bars"]
    if bars.empty:
        return pd.DataFrame(columns=cols)
    out = []
    for sym, part in bars.groupby("symbol"):
        zone = tz.get(sym, "UTC") if isinstance(tz, dict) else tz
        ts = pd.to_datetime(part["ts"], utc=True).dt.tz_convert(zone)
        frame = pd.DataFrame({"date": ts.dt.date.astype(str).to_numpy(), "ts": ts.to_numpy(),
                              "close": part["close"].to_numpy(dtype=float)})
        frame = frame[frame["close"] > 0].sort_values("ts")
        prev_last = np.nan  # log of the previous day's last hourly close
        for day, g in frame.groupby("date"):
            logc = np.log(g["close"].to_numpy())
            n = len(logc)
            if n < config.HOURLY_MIN_BARS or not np.isfinite(prev_last):
                out.append([sym, day, np.nan, np.nan, n])
            else:
                gap = float(logc[0] - prev_last)
                rv = float(np.sum(np.diff(logc) ** 2)) + gap**2
                out.append([sym, day, rv, float(logc[-1] - logc[-3]), n])
            prev_last = logc[-1]
    return pd.DataFrame(out, columns=cols)


def ewma_rv(rv, lam: float = LAMBDA) -> np.ndarray:
    """EWMA of daily realized variance. A missing day carries the previous value; before the first
    valid day the result is NaN."""
    rv = np.asarray(rv, dtype=float)
    out = np.full(len(rv), np.nan)
    cur = np.nan
    for t, v in enumerate(rv):
        if np.isfinite(v):
            cur = v if np.isnan(cur) else lam * cur + (1 - lam) * v
        out[t] = cur
    return out


def design(closes, rv, late_mom) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Model inputs for every day: (X, scale, ewma). X has one row per day and FEATURE_NAMES as columns, all
    unit-free (volatility ratios and returns divided by ``scale``, the EWMA daily volatility). A row is NaN
    where the day has no hourly features or too little history. All three arrays are causal.

    Five more daily summaries (gap, intraday return, downside share, range, relative volume) were tried as
    inputs (12 in all, ``ridge-*-3``) and made both ridge models slightly worse on 10 stocks over 400 days
    (more inputs than a few hundred training rows can support), so they are not computed."""
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    rv = np.asarray(rv, dtype=float)
    ew = ewma_rv(rv)
    scale = np.sqrt(ew)
    logc = np.log(closes)

    def ret(k):
        r = np.full(n, np.nan)
        r[k:] = logc[k:] - logc[:-k]
        return r

    s = pd.Series(rv)
    rv5 = s.rolling(5, min_periods=3).mean().to_numpy()
    rv21 = s.rolling(21, min_periods=10).mean().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        cols = [0.5 * np.log(np.maximum(rv, _FLOOR) / ew), 0.5 * np.log(np.maximum(rv5, _FLOOR) / ew),
                0.5 * np.log(np.maximum(rv21, _FLOOR) / ew), np.asarray(late_mom, dtype=float) / scale,
                ret(1) / scale, ret(5) / scale, ret(21) / scale]
    X = np.column_stack(cols)
    X[~np.isfinite(X).all(axis=1)] = np.nan

    return X, scale, ew
