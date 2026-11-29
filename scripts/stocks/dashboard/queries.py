"""
Every SQL query the stocks dashboard runs, in one place. Read-only: each call opens
a short-lived read-only connection, so a collector write in progress never blocks a
page for more than the busy timeout.

The small statistics helpers at the bottom (Wilson interval, verdict) are pure
functions with no SQL.
"""

import math
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from stocks.collector import config, db
from stocks.forecaster.models import BASELINES
from utils import collector_base as base

FMT = base.UTC_FMT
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


parse_ts = base.parse_utc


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


def gbp_rate(currency: str, day: str = None):
    """Units of ``currency`` per 1 GBP on or before ``day`` (the newest rate when None), or None when
    unknown. GBp (pence) is 100 per pound by definition; GBP is 1."""
    if currency == "GBp":
        return 100.0
    if currency in ("GBP", "", None):
        return 1.0
    pair = config.FX_PAIRS.get(currency)
    if not pair:
        return None
    try:
        with _conn() as c:
            row = (c.execute("SELECT close FROM fx_1d WHERE pair=? AND date<=? AND close IS NOT NULL "
                             "ORDER BY date DESC LIMIT 1", (pair, day)).fetchone() if day else
                   c.execute("SELECT close FROM fx_1d WHERE pair=? AND close IS NOT NULL "
                             "ORDER BY date DESC LIMIT 1", (pair,)).fetchone())
    except sqlite3.OperationalError:  # a database from before schema v5
        return None
    return row[0] if row else None


def gbp_price(price, currency: str, day: str = None):
    """A price in pounds, or None when the rate is unknown."""
    rate = gbp_rate(currency, day)
    return None if price is None or not rate else price / rate


def price_text(price, currency: str, day: str = None) -> str:
    """A share price for the page, in pounds ("£213.40") with the local price in brackets when it differs
    ("£213.40 (USD 270.00)"). With no exchange rate stored it falls back to the local price alone."""
    if price is None:
        return "n/a"
    gbp = gbp_price(price, currency, day)
    local = f"{price:,.2f} {'pence' if currency == 'GBp' else currency}".strip()
    if gbp is None:
        return local
    if currency in ("GBP", "", None):
        return f"£{gbp:,.2f}"
    return f"£{gbp:,.2f} ({local})"


def models() -> list:
    """Model names that have issued at least one forecast; naive first."""
    with _conn() as c:
        names = [r[0] for r in c.execute("SELECT DISTINCT model FROM forecasts ORDER BY model")]
    return sorted(names, key=lambda m: (m != "naive", m))


def horizons() -> list:
    """
    Horizon keys 'bar_size:bars', daily ones first (shortest first), then 5-minute.
    A key like '1d:5' is five daily bars ahead; '5m:12' is twelve 5-minute bars ahead.
    """
    with _conn() as c:
        rows = c.execute("SELECT DISTINCT bar_size, horizon_bars FROM forecasts").fetchall()
    rows = sorted(((r[0], r[1]) for r in rows), key=lambda r: (r[0] != "1d", r[1]))
    return [f"{size}:{n}" for size, n in rows]


def parse_horizon(key) -> tuple:
    size, _, n = str(key).partition(":")
    return size, int(n)


_DAY_NAMES = {1: "1 day", 2: "2 days", 5: "1 week", 10: "2 weeks", 21: "1 month"}


def horizon_label(key) -> str:
    size, n = parse_horizon(key)
    if size == "1d":
        name = _DAY_NAMES.get(n, f"{n} days")
        return name if name == f"{n} days" or n == 1 else f"{name} ({n} trading days)"
    minutes = n * 5
    text = f"{minutes // 60} h" if minutes % 60 == 0 else f"{minutes} min"
    return f"{text} ({n} bars)"


def is_daily(key) -> bool:
    return parse_horizon(key)[0] == "1d"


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
        # Daily bars carry a local date, not a time; take 21:00 UTC (after every watchlist close) on that day.
        last_day = c.execute("SELECT max(date) FROM bars_1d").fetchone()[0]
        last_bar = f"{last_day}T21:00:00Z" if last_day else None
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


def trend(symbol: str, days: int) -> dict:
    """
    What the daily closes did over the last ``days`` calendar days (descriptive, not a
    forecast): change, fitted trend per day, position in the range, daily volatility and
    a short moving average. Returns {} with fewer than 3 daily bars.
    """
    df = bars_1d(symbol, days)
    if len(df) < 3:
        return {}
    close = df["close"].astype(float)
    x = np.arange(len(df))
    slope, intercept = np.polyfit(x, np.log(close), 1)
    daily = close.pct_change().dropna()
    lo, hi = float(close.min()), float(close.max())
    return {
        "df": df.assign(fitted=np.exp(intercept + slope * x), ma=close.rolling(5, min_periods=1).mean()),
        "n": len(df), "first": float(close.iloc[0]), "last": float(close.iloc[-1]),
        "change": float(close.iloc[-1] / close.iloc[0] - 1),
        "trend_per_day": float(np.exp(slope) - 1),
        "range_pos": (float(close.iloc[-1]) - lo) / (hi - lo) if hi > lo else 0.5,
        "high": hi, "low": lo, "vol": float(daily.std()) if len(daily) > 1 else None,
    }


def to_local(ts_utc: str, tz: str) -> datetime:
    return parse_ts(ts_utc).astimezone(ZoneInfo(tz)).replace(tzinfo=None)


# --- forecasts ---------------------------------------------------------------------

def latest_forecast(symbol: str, model: str, horizon: str):
    size, n = parse_horizon(horizon)
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM forecasts WHERE symbol=? AND model=? AND bar_size=? AND horizon_bars=? "
            "ORDER BY issued_at DESC LIMIT 1",
            (symbol, model, size, n),
        ).fetchone()
    return dict(row) if row else None


def recent_forecasts(symbol: str, model: str, horizon: str, limit: int = 20) -> list:
    """Newest first, with the score if there is one (pending forecasts have status None)."""
    size, n = parse_horizon(horizon)
    with _conn() as c:
        rows = c.execute(
            "SELECT f.issued_at, f.target_ts, f.last_close, f.pred_close, f.q10, f.q90, f.p_up, "
            "f.direction, e.actual_close, e.actual_return, e.direction_hit, e.pnl_gbp, e.status "
            "FROM forecasts f LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
            "WHERE f.symbol=? AND f.model=? AND f.bar_size=? AND f.horizon_bars=? "
            "ORDER BY f.issued_at DESC LIMIT ?",
            (symbol, model, size, n, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def _scored(symbol, model: str, horizon: str) -> pd.DataFrame:
    """Scored rows (trade placed or no trade) for a model; all tickers when symbol is None."""
    sql = (
        "SELECT f.symbol, f.issued_at, f.target_ts, f.direction, e.status, e.pnl_gbp, "
        "e.direction_hit, e.baseline_long_pnl_gbp, e.in_band, e.abs_error, e.stake_gbp, e.cost_bps "
        "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
        "WHERE f.model=? AND f.bar_size=? AND f.horizon_bars=? AND e.status IN ('scored','no_trade')"
    )
    args = [model, *parse_horizon(horizon)]
    if symbol:
        sql += " AND f.symbol=?"
        args.append(symbol)
    sql += " ORDER BY f.target_ts"
    with _conn() as c:
        rows = c.execute(sql, args).fetchall()
    cols = ["symbol", "issued_at", "target_ts", "direction", "status", "pnl_gbp", "direction_hit",
            "baseline_long_pnl_gbp", "in_band", "abs_error", "stake_gbp", "cost_bps"]
    return pd.DataFrame([dict(r) for r in rows], columns=cols)


def track_record(symbol, model: str, horizon: str, days=None) -> dict:
    """
    How the model's forecasts scored. Returns counts, hit rate with a Wilson interval,
    net P&L per trade and in total, and the same windows for always-long and naive.
    ``days`` limits it to forecasts whose target time is in the last that many days.
    """
    df = _scored(symbol, model, horizon)
    if days:
        df = df[df["target_ts"] >= (_utc_now() - timedelta(days=days)).strftime(FMT)]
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


def equity_curves(symbol, model: str, horizon: str) -> dict:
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


def stake_simulation(symbol, model: str, horizon: str, stake: float, days) -> dict:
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


def leaderboard(horizon: str, days=None) -> list:
    """One row per model for a horizon, all tickers pooled (optionally only the last ``days`` days)."""
    out = []
    for m in models():
        rec = track_record(None, m, horizon, days)
        if rec["n_scored"]:
            out.append({"model": m, **rec})
    return sorted(out, key=lambda r: (r["mean_pnl"] is None, -(r["mean_pnl"] or 0)))


AUTO_MODEL = "__winner__"  # the model dropdown's "Winner (auto)" value


def champion(horizon: str):
    """
    The winning model for a hold length: the highest net P&L per trade over the last
    CHAMPION_WINDOW_DAYS days, all stocks pooled. To qualify a model must be a real one (not a
    baseline: naive, seasonal_naive) with at least MIN_SAMPLE scored trades in the window, a positive average after costs, and
    be ahead of always-long and of naive. None when nobody qualifies, in which case the pages
    suggest nothing rather than fall back to an unproven model. ``narrow`` is set when the lead
    over the runner-up is under CHAMPION_MARGIN, a hint that the title could change at the next look.
    """
    days = config.CHAMPION_WINDOW_DAYS
    ok = [r for r in leaderboard(horizon, days)
          if r["model"] not in BASELINES and r["n_trades"] >= config.MIN_SAMPLE
          and r["mean_pnl"] is not None and r["mean_pnl"] > 0
          and (r["mean_long"] is None or r["mean_pnl"] > r["mean_long"])
          and (r["mean_naive"] is None or r["mean_pnl"] > r["mean_naive"])]
    if not ok:
        return None
    top, runner = ok[0], (ok[1] if len(ok) > 1 else None)
    return {"model": top["model"], "row": top, "days": days,
            "runner_up": runner["model"] if runner else None,
            "narrow": bool(runner is not None and top["mean_pnl"] < runner["mean_pnl"] * (1 + config.CHAMPION_MARGIN))}


def stock_champions(horizon: str) -> dict:
    """{yahoo symbol: row} of the models assigned to each stock for this hold length (champions table).
    Empty for a database from before schema v4, or before the forecaster has assigned anything."""
    size, n = parse_horizon(horizon)
    try:
        with _conn() as c:
            rows = c.execute("SELECT * FROM champions WHERE bar_size=? AND horizon_bars=?", (size, n)).fetchall()
    except sqlite3.OperationalError:
        return {}
    return {r["symbol"]: dict(r) for r in rows}


def best_model(horizon: str, symbol=None):
    """
    The model to use for a hold length. With a ``symbol``, that stock's assigned model if it has one
    (see forecaster/champions.py), otherwise the pooled winner (see champion), otherwise None.
    """
    if symbol:
        mine = stock_champions(horizon).get(symbol)
        if mine:
            return mine["model"]
    c = champion(horizon)
    return c["model"] if c else None


def resolve_model(value, horizon, symbol=None):
    """
    Turn the dropdown value into (model name or None, is_auto). "Winner (auto)" becomes the stock's
    assigned model (or the pooled winner) for the hold length, None if there is none yet; a named
    model is used as chosen.
    """
    if value == AUTO_MODEL:
        return (best_model(horizon, symbol) if horizon else None), True
    return value, False


def champion_table(horizon: str) -> list:
    """One row per stock for the Models page: its assigned model (or None), since when, and its numbers."""
    mine = stock_champions(horizon)
    out = []
    for s in symbols():
        row = mine.get(s["yahoo"])
        out.append({"ticker": s["ticker"], "model": row["model"] if row else None,
                    "since": row["since"] if row else None, "n_trades": row["n_trades"] if row else None,
                    "mean_pnl": row["mean_pnl"] if row else None})
    return out


def per_symbol_table(model: str, horizon: str) -> list:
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
            "SELECT s.yahoo, s.ticker, s.exchange, s.currency, count(b.date) AS n, min(b.date) AS first_ts, "
            "max(b.date) AS last_ts FROM symbols s LEFT JOIN bars_1d b ON b.symbol = s.yahoo "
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


def last_runs() -> dict:
    """The newest collector_runs row for each job, {job: row}, so the Status page can say when each last ran."""
    with _conn() as c:
        rows = c.execute(
            "SELECT r.job, r.started_at, r.success, r.rows_written, r.error FROM collector_runs r "
            "WHERE r.id = (SELECT max(id) FROM collector_runs WHERE job = r.job)").fetchall()
    return {r["job"]: dict(r) for r in rows}


def latest_forecast_dates() -> dict:
    """{yahoo symbol: date of its newest forecast}."""
    with _conn() as c:
        rows = c.execute("SELECT symbol, max(substr(issued_at, 1, 10)) AS d FROM forecasts "
                         "WHERE bar_size='1d' GROUP BY symbol").fetchall()
    return {r["symbol"]: r["d"] for r in rows}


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


def scenarios(fc: dict, stake: float = None) -> list:
    """
    What a stake (default: the configured one) would do at the forecast's low (q10),
    middle (median) and high (q90) outcomes, long and short, after the assumed trading cost.
    """
    stake = stake or config.STAKE_GBP
    cost = stake * config.COST_BPS / 10_000
    out = []
    for label, price in (("Low (q10)", fc["q10"]), ("Middle (median)", fc["pred_close"]), ("High (q90)", fc["q90"])):
        if price is None:
            continue
        move = price / fc["last_close"] - 1
        out.append({"case": label, "price": price, "move": move,
                    "long": stake * move - cost, "short": -stake * move - cost})
    return out


def trade_idea(fc: dict, stake: float = None):
    """
    The forecast as a trade plan: open at the last close when the forecast was issued,
    close at the target time. Returns None for a no-trade call. ``p_win`` is the model's
    chance that the price ends on the right side of the entry (up for a long, down for a
    short). The three cases are the model's own optimistic, expected (median) and
    pessimistic outcomes (10% chance of better or worse than the outer two), net of cost.
    """
    if fc["direction"] not in ("long", "short"):
        return None
    stake = stake or config.STAKE_GBP
    cost = stake * config.COST_BPS / 10_000
    sign = 1 if fc["direction"] == "long" else -1
    p_up = fc["p_up"]
    # For a long the high price is the good case; for a short the low price is.
    good, bad = ("q90", "q10") if sign == 1 else ("q10", "q90")
    cases = []
    for label, key in (("Optimistic (1 in 10 chance of better)", good), ("Expected (median)", "pred_close"),
                       ("Pessimistic (1 in 10 chance of worse)", bad)):
        price = fc[key]
        if price is None:
            continue
        move = price / fc["last_close"] - 1
        cases.append({"case": label, "price": price, "move": move, "pnl": sign * stake * move - cost})
    return {
        "action": "Buy" if sign == 1 else "Sell short", "sign": sign, "entry": fc["last_close"],
        "stake": stake, "cost": cost, "p_win": None if p_up is None else (p_up if sign == 1 else 1 - p_up),
        "cases": cases,
    }


def suggestions(model, horizon: str, stake: float = None) -> dict:
    """
    Upcoming trade ideas across every stock: each stock's latest forecast, if it has not been scored
    yet and its target time is still ahead. With a ``model`` every stock uses that model; with None
    each stock uses its own assigned model (falling back to the pooled winner), and a stock with
    neither is left out and listed under "unassigned". Returns {"trades": [...best expected profit
    first], "no_trade": [tickers], "unassigned": [tickers]}; each trade row carries the forecast,
    the stock's details and its trade idea.
    """
    size, n = parse_horizon(horizon)
    now = _utc_now().strftime(FMT)
    with _conn() as c:
        rows = c.execute(
            "SELECT f.* FROM forecasts f LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
            "WHERE (? IS NULL OR f.model = ?) AND f.bar_size=? AND f.horizon_bars=? AND e.forecast_id IS NULL "
            "AND f.target_ts > ? "
            "AND f.issued_at = (SELECT max(f2.issued_at) FROM forecasts f2 WHERE f2.symbol = f.symbol "
            "AND f2.model = f.model AND f2.bar_size = f.bar_size AND f2.horizon_bars = f.horizon_bars)",
            (model, model, size, n, now),
        ).fetchall()
    info = {s["yahoo"]: s for s in symbols()}
    want, unassigned = {}, []
    if model is None:
        pooled = best_model(horizon)
        mine = stock_champions(horizon)
        for yahoo, s in info.items():
            m = mine[yahoo]["model"] if yahoo in mine else pooled
            if m:
                want[yahoo] = m
            else:
                unassigned.append(s["ticker"])
    trades, no_trade = [], []
    for r in rows:
        fc = dict(r)
        if model is None and want.get(fc["symbol"]) != fc["model"]:
            continue
        sym = info.get(fc["symbol"], {"yahoo": fc["symbol"], "ticker": fc["symbol"], "exchange": "",
                                      "currency": "", "tz": "UTC"})
        idea = trade_idea(fc, stake)
        if idea is None:
            no_trade.append(sym["ticker"])
            continue
        expected = idea["cases"][1]["pnl"] if len(idea["cases"]) > 1 else None
        trades.append({"fc": fc, "sym": sym, "idea": idea, "expected": expected})
    trades.sort(key=lambda t: (t["expected"] is None, -(t["expected"] or 0)))
    return {"trades": trades, "no_trade": sorted(no_trade), "unassigned": sorted(unassigned)}


def verdict(fc, rec: dict, min_sample: int = None) -> dict:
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
                "why": f"Median move {move:+.2f}% is inside the {config.DIRECTION_THRESHOLD_BPS / 100:g}% threshold."}
    word = "Long (buy)" if direction == "long" else "Short (sell)"
    n, mean = rec["n_trades"], rec["mean_pnl"]
    min_sample = min_sample or config.MIN_SAMPLE
    if n < min_sample:
        return {"label": f"{word}: unproven", "colour": "warning",
                "why": f"Only {n} scored trades (need {min_sample}) so the track record cannot be trusted."}
    beats_long = rec["mean_long"] is None or mean > rec["mean_long"]
    if mean is not None and mean > 0 and beats_long:
        return {"label": f"{word}: backed by track record", "colour": "success",
                "why": f"Averaged £{mean:+.3f} per trade after costs over {n} trades, ahead of always-long."}
    if mean is not None and mean > 0:
        return {"label": f"{word}: profitable, but no better than always-long", "colour": "warning",
                "why": f"Averaged £{mean:+.3f} per trade after costs over {n} trades, but simply buying and holding "
                       f"averaged £{rec['mean_long']:+.3f}."}
    return {"label": f"{word}: track record not positive", "colour": "danger",
            "why": f"Averaged £{(mean or 0):+.3f} per trade after costs over {n} trades."}


# --- paper-trade ledger (schema v6) ------------------------------------------------

def _ledger_rows(sql: str, args: tuple) -> list:
    """Rows from a ledger query; none when the database predates the ledger (schema below v6)."""
    try:
        with _conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
    except sqlite3.OperationalError:  # no paper_trades table yet
        return []


def ledger_by_model(horizon: str) -> list:
    """Per model, its live paper trades for one hold length: recorded, trades scored so far, hit rate, net
    P&L (per trade as a share of the stake, and total at the recorded stake) and always-long on the same
    trades. Only forecasts a live run recorded when they were made, never backtest rows. Best first."""
    size, n = parse_horizon(horizon)
    return _ledger_rows(
        "SELECT f.model, count(*) AS recorded, sum(f.direction != 'no_trade') AS trades, "
        "sum(e.status = 'scored') AS scored, avg(CASE WHEN e.status = 'scored' THEN e.direction_hit END) AS hit, "
        "avg(CASE WHEN e.status = 'scored' THEN e.pnl_gbp / e.stake_gbp END) AS mean_ret, "
        "sum(CASE WHEN e.status = 'scored' THEN e.pnl_gbp END) AS total_pnl, "
        "sum(CASE WHEN e.status = 'scored' THEN e.baseline_long_pnl_gbp END) AS long_pnl, "
        "min(p.recorded_at) AS first_at "
        "FROM paper_trades p JOIN forecasts f ON f.id = p.forecast_id "
        "LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
        "WHERE f.bar_size = ? AND f.horizon_bars = ? GROUP BY f.model "
        "ORDER BY mean_ret IS NULL, mean_ret DESC",
        (size, n))


def ledger_suggestions(horizon: str, limit: int = 50) -> list:
    """The suggestions themselves (the assigned model's live trades), newest first, with their outcome."""
    size, n = parse_horizon(horizon)
    return _ledger_rows(
        "SELECT p.recorded_at, f.symbol, f.model, f.direction, f.last_close, f.pred_close, f.target_ts, "
        "e.status, e.actual_close, e.actual_return, e.pnl_gbp, e.stake_gbp "
        "FROM paper_trades p JOIN forecasts f ON f.id = p.forecast_id "
        "LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
        "WHERE p.assigned = 1 AND f.direction != 'no_trade' AND f.bar_size = ? AND f.horizon_bars = ? "
        "ORDER BY p.recorded_at DESC, f.symbol LIMIT ?",
        (size, n, limit))
