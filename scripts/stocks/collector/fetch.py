"""
Yahoo Finance bar fetcher (yfinance, unofficial, no API key).

Everything Yahoo-specific is in ``get_bars``. To swap the source, keep its
signature: it returns a tidy DataFrame with columns
symbol, ts (UTC, tz-aware), open, high, low, close, volume.
"""

import logging
import time

import pandas as pd

from stocks.collector import config

logger = logging.getLogger(__name__)

FIELDS = ["open", "high", "low", "close", "volume"]


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=["symbol", "ts", *FIELDS])


def _tidy(raw: pd.DataFrame, symbols: list[str]) -> pd.DataFrame:
    """Turn yfinance's wide (ticker, field) columns into one tidy frame."""
    frames = []
    for sym in symbols:
        if isinstance(raw.columns, pd.MultiIndex):
            if sym not in raw.columns.get_level_values(0):
                continue
            part = raw[sym]
        else:  # single ticker, flat columns
            part = raw
        part = part.rename(columns=str.lower)
        if "close" not in part.columns:
            continue
        part = part.dropna(subset=["close"])  # slots of other exchanges are NaN
        if part.empty:
            continue
        out = part[[c for c in FIELDS if c in part.columns]].copy()
        out.insert(0, "symbol", sym)
        out.index.name = "ts"
        frames.append(out.reset_index())
    if not frames:
        return _empty()
    df = pd.concat(frames, ignore_index=True)
    ts = pd.to_datetime(df["ts"])
    df["ts"] = ts.dt.tz_localize("UTC") if ts.dt.tz is None else ts.dt.tz_convert("UTC")
    return df


def get_bars(symbols: list[str], interval: str, days: int) -> pd.DataFrame:
    """
    Download ``days`` of ``interval`` bars for Yahoo ``symbols`` (batched,
    threaded). Symbols that fail or return nothing are simply absent from the
    result; the caller logs them.
    """
    import yfinance as yf  # imported here so the package loads without it

    frames = []
    for i in range(0, len(symbols), config.BATCH_SIZE):
        batch = symbols[i : i + config.BATCH_SIZE]
        if i:
            time.sleep(config.BATCH_PAUSE_S)
        try:
            raw = yf.download(
                batch, period=f"{days}d", interval=interval, group_by="ticker",
                auto_adjust=False, threads=True, progress=False,
            )
        except Exception as exc:  # one bad batch must not stop the rest
            logger.warning("yfinance batch %s failed: %s", batch, exc)
            continue
        if raw is not None and not raw.empty:
            frames.append(_tidy(raw, batch))
    return pd.concat(frames, ignore_index=True) if frames else _empty()


def _num(v):
    return None if pd.isna(v) else float(v)


def rows_5m(df: pd.DataFrame) -> list[dict]:
    return [
        {"symbol": r.symbol, "ts": r.ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
         **{f: _num(getattr(r, f)) for f in FIELDS}}
        for r in df.itertuples(index=False)
    ]


def rows_1h(df: pd.DataFrame, now: pd.Timestamp | None = None) -> list[dict]:
    """Hourly bars keyed by UTC bar start. Bars starting in the current hour or later are dropped: they
    are still forming (or, rarely, stamped in the future), and a stored half-built bar would be restated."""
    now = pd.Timestamp.now(tz="UTC") if now is None else now
    cutoff = now.floor("h")
    return [
        {"symbol": r.symbol, "ts": r.ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
         **{f: _num(getattr(r, f)) for f in FIELDS}}
        for r in df.itertuples(index=False) if r.ts < cutoff
    ]


def rows_1d(df: pd.DataFrame, tz_by_symbol: dict[str, str]) -> list[dict]:
    """Daily bars keyed by the exchange-local trading day."""
    out = []
    for r in df.itertuples(index=False):
        tz = tz_by_symbol.get(r.symbol, "UTC")
        # Verified against Yahoo: daily bars arrive as naive midnight dates, which
        # _tidy labels UTC, so the date is already the trading day. A timestamp
        # that is not at UTC midnight is a real instant, so read it in exchange time.
        ts = r.ts
        midnight = ts.hour == 0 and ts.minute == 0
        day = (ts if midnight else ts.tz_convert(tz)).date().isoformat()
        out.append({"symbol": r.symbol, "date": day, **{f: _num(getattr(r, f)) for f in FIELDS}})
    return out
