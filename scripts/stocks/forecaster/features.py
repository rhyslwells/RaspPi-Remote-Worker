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
EXTRA_FEATURES = ["gap_ret", "day_ret", "down_share", "range", "vol_rel"]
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
    A day with fewer than HOURLY_MIN_BARS bars has NaN for both.

    ``EXTRA_FEATURES`` are further daily summaries used only as covariates of ``ag_direct``: gap_ret (previous
    close to the first hourly close), day_ret (first to last hourly close), down_share (share of the day's
    realized variance from falling hours), range (log of the day's highest to lowest hourly price, using
    high and low when the bars have them) and vol_rel (log of the day's volume over the mean of the previous
    21 days'; NaN without volume). All are NaN where rv is."""
    cols = ["symbol", "date", "rv", "late_mom", "n_bars", *EXTRA_FEATURES]
    if bars.empty:
        return pd.DataFrame(columns=cols)
    out = []
    for sym, part in bars.groupby("symbol"):
        zone = tz.get(sym, "UTC") if isinstance(tz, dict) else tz
        ts = pd.to_datetime(part["ts"], utc=True).dt.tz_convert(zone)
        frame = pd.DataFrame({"date": ts.dt.date.astype(str).to_numpy(), "ts": ts.to_numpy(),
                              "close": part["close"].to_numpy(dtype=float)})
        for col in ("high", "low", "volume"):
            frame[col] = part[col].to_numpy(dtype=float) if col in part.columns else np.nan
        frame = frame[frame["close"] > 0].sort_values("ts")
        prev_last = np.nan  # log of the previous day's last hourly close
        rows, vols = [], []
        for day, g in frame.groupby("date"):
            logc = np.log(g["close"].to_numpy())
            n = len(logc)
            vol = float(np.nansum(g["volume"].to_numpy())) if g["volume"].notna().any() else np.nan
            if n < config.HOURLY_MIN_BARS or not np.isfinite(prev_last):
                rows.append([sym, day, np.nan, np.nan, n] + [np.nan] * (len(EXTRA_FEATURES) - 1))
            else:
                sq = np.diff(logc) ** 2
                gap = float(logc[0] - prev_last)
                rv = float(np.sum(sq)) + gap**2
                down = float(np.sum(sq[np.diff(logc) < 0])) + (gap**2 if gap < 0 else 0.0)
                hi = np.nanmax(np.log(g["high"].to_numpy())) if g["high"].notna().any() else logc.max()
                lo = np.nanmin(np.log(g["low"].to_numpy())) if g["low"].notna().any() else logc.min()
                rows.append([sym, day, rv, float(logc[-1] - logc[-3]), n, gap, float(logc[-1] - logc[0]),
                             down / rv if rv > 0 else np.nan, float(hi - lo)])
            vols.append(vol if vol and vol > 0 else np.nan)
            prev_last = logc[-1]
        past = pd.Series(vols).shift(1).rolling(21, min_periods=5).mean().to_numpy()  # previous days only
        with np.errstate(divide="ignore", invalid="ignore"):
            rel = np.log(np.asarray(vols, dtype=float) / past)
        for row, r in zip(rows, rel, strict=True):
            out.append(row + [r if np.isfinite(row[2]) and np.isfinite(r) else np.nan])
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

    EXTRA_FEATURES (gap, intraday return, downside share, range, relative volume) were tried as five more
    inputs (12 in all, ``ridge-*-3``) and made both ridge models slightly worse on 10 stocks over 400 days
    (more inputs than a few hundred training rows can support), so they are computed but not used here."""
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
