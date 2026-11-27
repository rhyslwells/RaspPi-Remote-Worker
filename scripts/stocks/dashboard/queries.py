"""
Every SQL query the stocks dashboard runs, in one place. Read-only: each call opens
a short-lived read-only connection, so a collector write in progress never blocks a
page for more than the busy timeout.

The small statistics helpers at the bottom (Wilson interval, verdict) are pure
functions with no SQL.
"""

import math
import shutil
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from stocks.collector import config, db

FMT = "%Y-%m-%dT%H:%M:%SZ"
TRADED = ("scored", "no_trade")  # eval statuses that count as a scored forecast


@contextmanager
def _conn():
    conn = db.connect_ro()
    try:
        yield conn
    finally:
        conn.close()


def database_available() -> bool:
    return Path(db.DB_PATH).exists()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts, FMT).replace(tzinfo=timezone.utc)


def minutes_since(ts):
    return None if not ts else (_utc_now() - parse_ts(ts)).total_seconds() / 60


# --- lookups for the dropdowns ----------------------------------------------------

def symbols() -> list:
    with _conn() as c:
        rows = c.execute("SELECT * FROM symbols ORDER BY ticker").fetchall()
    return [dict(r) for r in rows]


def symbol_info(yahoo: str) -> dict:
    with _conn() as c:
        row = c.execute("SELECT * FROM symbols WHERE yahoo=?", (yahoo,)).fetchone()
    return dict(row) if row else {"yahoo": yahoo, "ticker": yahoo, "exchange": "", "currency": "", "tz": "UTC"}


def models() -> list:
    """Model names that have issued at least one forecast; naive first."""
    with _conn() as c:
        names = [r[0] for r in c.execute("SELECT DISTINCT model FROM forecasts ORDER BY model")]
    return sorted(names, key=lambda m: (m != "naive", m))


def horizons() -> list:
    with _conn() as c:
        return [r[0] for r in c.execute("SELECT DISTINCT horizon_bars FROM forecasts ORDER BY 1")]


def horizon_label(bars: int) -> str:
    minutes = bars * 5
    text = f"{minutes // 60} h" if minutes % 60 == 0 else f"{minutes} min"
    return f"{bars} bars ({text})"


# --- freshness ---------------------------------------------------------------------

def data_marker() -> str:
    """Cheap value that changes whenever the collector, forecaster or evaluator writes."""
    with _conn() as c:
        run = c.execute("SELECT max(id) FROM collector_runs").fetchone()[0]
        fc = c.execute("SELECT max(id) FROM forecasts").fetchone()[0]
        ev = c.execute("SELECT max(evaluated_at) FROM forecast_evals").fetchone()[0]
    return f"{run}|{fc}|{ev}"


def freshness() -> dict:
    with _conn() as c:
        last_bar = c.execute("SELECT max(ts) FROM bars_5m").fetchone()[0]
        last_fc = c.execute("SELECT max(issued_at) FROM forecasts").fetchone()[0]
        jobs = {
            r["job"]: r["finished_at"]
            for r in c.execute(
                "SELECT job, max(finished_at) AS finished_at FROM collector_runs WHERE success=1 GROUP BY job"
            )
        }
    return {"bar": last_bar, "forecast": last_fc, "jobs": jobs}


# --- prices ------------------------------------------------------------------------

def bars_5m(symbol: str, days: int) -> pd.DataFrame:
    """Last ``days`` calendar days of 5m bars, with a local (exchange) time column."""
    since = (_utc_now() - timedelta(days=days)).strftime(FMT)
    with _conn() as c:
        rows = c.execute(
            "SELECT ts, open, high, low, close, volume FROM bars_5m WHERE symbol=? AND ts>=? ORDER BY ts",
            (symbol, since),
        ).fetchall()
    df = pd.DataFrame([dict(r) for r in rows], columns=["ts", "open", "high", "low", "close", "volume"])
    if df.empty:
        return df
    tz = ZoneInfo(symbol_info(symbol)["tz"])
    df["local"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(tz).dt.tz_localize(None)
    return df


def bars_1d(symbol: str, days: int) -> pd.DataFrame:
    since = (_utc_now() - timedelta(days=days)).date().isoformat()
    with _conn() as c:
        rows = c.execute(
            "SELECT date, open, high, low, close, volume FROM bars_1d WHERE symbol=? AND date>=? ORDER BY date",
            (symbol, since),
        ).fetchall()
    return pd.DataFrame([dict(r) for r in rows], columns=["date", "open", "high", "low", "close", "volume"])


def to_local(ts_utc: str, tz: str) -> datetime:
    return parse_ts(ts_utc).astimezone(ZoneInfo(tz)).replace(tzinfo=None)


# --- forecasts ---------------------------------------------------------------------

def latest_forecast(symbol: str, model: str, horizon: int):
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM forecasts WHERE symbol=? AND model=? AND horizon_bars=? "
            "ORDER BY issued_at DESC LIMIT 1",
            (symbol, model, horizon),
        ).fetchone()
    return dict(row) if row else None


def recent_forecasts(symbol: str, model: str, horizon: int, limit: int = 20) -> list:
    """Newest first, with the score if there is one (pending forecasts have status None)."""
    with _conn() as c:
        rows = c.execute(
            "SELECT f.issued_at, f.target_ts, f.last_close, f.pred_close, f.q10, f.q90, f.p_up, "
            "f.direction, e.actual_close, e.actual_return, e.direction_hit, e.pnl_gbp, e.status "
            "FROM forecasts f LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
            "WHERE f.symbol=? AND f.model=? AND f.horizon_bars=? ORDER BY f.issued_at DESC LIMIT ?",
            (symbol, model, horizon, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def _scored(symbol, model: str, horizon: int) -> pd.DataFrame:
    """Scored rows (trade placed or no trade) for a model; all tickers when symbol is None."""
    sql = (
        "SELECT f.symbol, f.issued_at, f.target_ts, f.direction, e.status, e.pnl_gbp, "
        "e.direction_hit, e.baseline_long_pnl_gbp, e.in_band, e.abs_error, e.stake_gbp, e.cost_bps "
        "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
        "WHERE f.model=? AND f.horizon_bars=? AND e.status IN ('scored','no_trade')"
    )
    args = [model, horizon]
    if symbol:
        sql += " AND f.symbol=?"
        args.append(symbol)
    sql += " ORDER BY f.target_ts"
    with _conn() as c:
        rows = c.execute(sql, args).fetchall()
    cols = ["symbol", "issued_at", "target_ts", "direction", "status", "pnl_gbp", "direction_hit",
            "baseline_long_pnl_gbp", "in_band", "abs_error", "stake_gbp", "cost_bps"]
    return pd.DataFrame([dict(r) for r in rows], columns=cols)


def track_record(symbol, model: str, horizon: int) -> dict:
    """
    How the model's forecasts scored. Returns counts, hit rate with a Wilson interval,
    net P&L per trade and in total, and the same windows for always-long and naive.
    """
    df = _scored(symbol, model, horizon)
    n_all = len(df)
    trades = df[df["status"] == "scored"]
    n = len(trades)
    hits = int(trades["direction_hit"].fillna(0).sum()) if n else 0
    lo, hi = wilson(hits, n)
    out = {
        "n_scored": n_all, "n_trades": n, "n_no_trade": n_all - n,
        "no_trade_share": (n_all - n) / n_all if n_all else None,
        "hits": hits, "hit_rate": hits / n if n else None, "hit_lo": lo, "hit_hi": hi,
        "mean_pnl": trades["pnl_gbp"].mean() if n else None,
        "total_pnl": trades["pnl_gbp"].sum() if n else None,
        "mean_long": df["baseline_long_pnl_gbp"].mean() if n_all else None,
        "coverage": df["in_band"].mean() if n_all else None,
        "mae": df["abs_error"].mean() if n_all else None,
        "mean_naive": None,
    }
    if model != "naive" and n_all:
        naive = _scored(symbol, "naive", horizon)
        key = ["symbol", "issued_at"]
        matched = df.merge(naive[key + ["pnl_gbp"]].rename(columns={"pnl_gbp": "naive_pnl"}), on=key, how="inner")
        if len(matched):
            out["mean_naive"] = matched["naive_pnl"].fillna(0).mean()
    return out


def equity_curves(symbol, model: str, horizon: int) -> dict:
    """Cumulative net P&L over target time: the model, always-long and naive."""
    df = _scored(symbol, model, horizon)
    if df.empty:
        return {}

    def cum(frame, col):
        s = frame.assign(t=pd.to_datetime(frame["target_ts"], utc=True)).groupby("t")[col].sum().fillna(0)
        return s.cumsum()

    curves = {model: cum(df, "pnl_gbp"), "Always long": cum(df, "baseline_long_pnl_gbp")}
    if model != "naive":
        naive = _scored(symbol, "naive", horizon)
        if len(naive):
            curves["naive"] = cum(naive, "pnl_gbp")
    return curves


def stake_simulation(symbol, model: str, horizon: int, stake: float, days) -> dict:
    """
    Replay every scored forecast whose target time falls in the last ``days`` days
    (all history when None) as a trade of ``stake`` £ each, for the model, always-long
    and naive. P&L and cost are both proportional to the stake, so the stored per-row
    P&L (made at the stored stake) is just rescaled. Returns {} when nothing is scored.
    """
    df = _scored(symbol, model, horizon)
    since = None if not days else (_utc_now() - timedelta(days=days)).strftime(FMT)
    if since:
        df = df[df["target_ts"] >= since]
    if df.empty:
        return {}
    scale = stake / df["stake_gbp"]
    df = df.assign(pnl=df["pnl_gbp"] * scale, long_pnl=df["baseline_long_pnl_gbp"] * scale)
    trades = df[df["status"] == "scored"]
    n = len(trades)
    curve = df.assign(t=pd.to_datetime(df["target_ts"], utc=True)).groupby("t")["pnl"].sum().cumsum()
    drawdown = float((curve.cummax().clip(lower=0) - curve).max()) if len(curve) else 0.0
    out = {
        "stake": stake, "first": df["target_ts"].min(), "last": df["target_ts"].max(),
        "n_scored": len(df), "n_trades": n, "n_no_trade": len(df) - n,
        "staked": n * stake,
        "net": float(trades["pnl"].sum()) if n else 0.0,
        "wins": int((trades["pnl"] > 0).sum()) if n else 0,
        "best": float(trades["pnl"].max()) if n else None,
        "worst": float(trades["pnl"].min()) if n else None,
        "always_long": float(df["long_pnl"].sum()),
        "max_drawdown": drawdown,
        "curves": {model: curve, "Always long": df.assign(t=pd.to_datetime(df["target_ts"], utc=True))
                   .groupby("t")["long_pnl"].sum().cumsum()},
        "naive": None,
    }
    if model != "naive":
        naive = _scored(symbol, "naive", horizon)
        if since:
            naive = naive[naive["target_ts"] >= since]
        if len(naive):
            ncurve = (naive.assign(t=pd.to_datetime(naive["target_ts"], utc=True),
                                   pnl=naive["pnl_gbp"].fillna(0) * stake / naive["stake_gbp"])
                      .groupby("t")["pnl"].sum().cumsum())
            out["curves"]["naive"] = ncurve
            out["naive"] = float(ncurve.iloc[-1])
    return out


def leaderboard(horizon: int) -> list:
    """One row per model for a horizon, all tickers pooled."""
    out = []
    for m in models():
        rec = track_record(None, m, horizon)
        if rec["n_scored"]:
            out.append({"model": m, **rec})
    return sorted(out, key=lambda r: (r["mean_pnl"] is None, -(r["mean_pnl"] or 0)))


def per_symbol_table(model: str, horizon: int) -> list:
    out = []
    for s in symbols():
        rec = track_record(s["yahoo"], model, horizon)
        if rec["n_scored"]:
            out.append({"symbol": s["yahoo"], **rec})
    return sorted(out, key=lambda r: (r["mean_pnl"] is None, -(r["mean_pnl"] or 0)))


# --- status ------------------------------------------------------------------------

def bar_coverage() -> list:
    """Per ticker: bar count, first and last bar."""
    with _conn() as c:
        rows = c.execute(
            "SELECT s.yahoo, s.ticker, s.exchange, s.currency, count(b.ts) AS n, min(b.ts) AS first_ts, "
            "max(b.ts) AS last_ts FROM symbols s LEFT JOIN bars_5m b ON b.symbol = s.yahoo "
            "GROUP BY s.yahoo ORDER BY s.ticker"
        ).fetchall()
    return [dict(r) for r in rows]


def recent_runs(limit: int = 30) -> list:
    with _conn() as c:
        rows = c.execute(
            "SELECT job, started_at, duration_s, success, rows_written, error FROM collector_runs "
            "ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def model_versions() -> list:
    with _conn() as c:
        rows = c.execute(
            "SELECT model, model_version, count(*) AS n, max(issued_at) AS last_issued "
            "FROM forecasts GROUP BY model, model_version ORDER BY model, last_issued DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def system_info() -> dict:
    size = Path(db.DB_PATH).stat().st_size / 1e6 if Path(db.DB_PATH).exists() else None
    usage = shutil.disk_usage(Path(db.DB_PATH).parent) if Path(db.DB_PATH).parent.exists() else None
    return {"db_mb": size, "disk_free_pct": usage.free / usage.total * 100 if usage else None}


# --- pure helpers ------------------------------------------------------------------

def wilson(hits: int, n: int, z: float = 1.96):
    """95% Wilson score interval for a proportion (None, None when n is 0)."""
    if n == 0:
        return None, None
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def scenarios(fc: dict) -> list:
    """
    What a stake would do at the forecast's low (q10), middle (median) and high (q90)
    outcomes, long and short, after the assumed trading cost.
    """
    stake, cost = config.STAKE_GBP, config.STAKE_GBP * config.COST_BPS / 10_000
    out = []
    for label, price in (("Low (q10)", fc["q10"]), ("Middle (median)", fc["pred_close"]), ("High (q90)", fc["q90"])):
        if price is None:
            continue
        move = price / fc["last_close"] - 1
        out.append({"case": label, "price": price, "move": move,
                    "long": stake * move - cost, "short": -stake * move - cost})
    return out


def verdict(fc, rec: dict) -> dict:
    """
    One plain statement from the latest forecast and the model's track record.
    Returns text, a Bootstrap colour name and a one-line reason. It never says a trade
    is a good idea unless the track record backs it after costs with enough samples.
    """
    if fc is None:
        return {"label": "No forecast yet", "colour": "secondary",
                "why": "This model has not issued a forecast for this ticker and horizon."}
    direction = fc["direction"]
    move = (fc["pred_close"] / fc["last_close"] - 1) * 100
    if direction == "no_trade":
        return {"label": "No trade", "colour": "secondary",
                "why": f"Median move {move:+.2f}% is inside the {config.DIRECTION_THRESHOLD_BPS:g} bps threshold."}
    word = "Long (buy)" if direction == "long" else "Short (sell)"
    n, mean = rec["n_trades"], rec["mean_pnl"]
    if n < config.MIN_SAMPLE:
        return {"label": f"{word}: unproven", "colour": "warning",
                "why": f"Only {n} scored trades (need {config.MIN_SAMPLE}) so the track record cannot be trusted."}
    beats_long = rec["mean_long"] is None or mean > rec["mean_long"]
    if mean is not None and mean > 0 and beats_long:
        return {"label": f"{word}: backed by track record", "colour": "success",
                "why": f"Averaged £{mean:+.3f} per trade after costs over {n} trades, ahead of always-long."}
    return {"label": f"{word}: track record not positive", "colour": "danger",
            "why": f"Averaged £{(mean or 0):+.3f} per trade after costs over {n} trades."}
