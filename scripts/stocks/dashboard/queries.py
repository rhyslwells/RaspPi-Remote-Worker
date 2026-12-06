"""
Every SQL query the stocks dashboard runs, in one place. Read-only: each call opens
a short-lived read-only connection, so a collector write in progress never blocks a
page for more than the busy timeout.

The trade maths and the verdict are pure functions in decision.py.
"""

import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from stocks.collector import config, db
from stocks.dashboard import decision, vintages
from stocks.forecaster import standing
from stocks.forecaster.models import BASELINES
from utils import collector_base as base

FMT = base.UTC_FMT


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


def days_since(day: str) -> int:
    """Whole calendar days from a date string (its first ten characters) to today, UTC."""
    return (_utc_now().date() - datetime.fromisoformat(day[:10]).date()).days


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
    """A stored UTC string as a naive datetime in the named time zone."""
    return base.to_local(ts_utc, ZoneInfo(tz))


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


def latest_reasons(horizon: str) -> dict:
    """{yahoo symbol: reason sentence} of each stock's newest stored suggestion for a hold length (a live row
    wins over a replay row for the same day). Empty before schema v8 or before anything is stored."""
    size, n = parse_horizon(horizon)
    try:
        with _conn() as c:
            rows = c.execute(
                "SELECT s.symbol, s.reason_text FROM suggestions s WHERE s.bar_size=? AND s.horizon_bars=? "
                "AND s.issued_at = (SELECT max(x.issued_at) FROM suggestions x WHERE x.symbol = s.symbol "
                "AND x.bar_size = s.bar_size AND x.horizon_bars = s.horizon_bars) ORDER BY s.source",
                (size, n)).fetchall()
    except sqlite3.OperationalError:
        return {}
    out: dict = {}
    for r in rows:
        out.setdefault(r["symbol"], r["reason_text"])  # 'live' sorts before 'replay'
    return out


def recent_forecasts(symbol: str, model: str, horizon: str, limit: int = 20, auto: bool = False) -> list:
    """Newest first, with the score if there is one (pending forecasts have status None) and, where the forecast
    was the stock's suggestion, the stored reason (``reason_text``, ``action``). With ``auto`` (the Winner
    choice) the rows are each day's suggestion instead: the forecast of whichever model was suggested that
    day (a live row wins over a replay row), so a champion change shows. Falls back to the one model's
    forecasts when nothing is stored."""
    size, n = parse_horizon(horizon)
    cols = ("f.model, f.issued_at, f.target_ts, f.last_close, f.pred_close, f.q10, f.q90, f.p_up, f.direction, "
            "e.actual_close, e.actual_return, e.direction_hit, e.pnl_gbp, e.status, "
            "e.baseline_long_pnl_gbp AS buy_would_have")
    with _conn() as c:
        rows = []
        if auto:
            try:
                rows = c.execute(
                    f"SELECT {cols}, s.reason_text, s.action, s.source FROM suggestions s "
                    "JOIN forecasts f ON f.id = s.forecast_id LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
                    "WHERE s.symbol=? AND s.bar_size=? AND s.horizon_bars=? AND (s.source = 'live' OR NOT EXISTS ("
                    "SELECT 1 FROM suggestions l WHERE l.symbol = s.symbol AND l.bar_size = s.bar_size "
                    "AND l.horizon_bars = s.horizon_bars AND l.issued_at = s.issued_at AND l.source = 'live')) "
                    "ORDER BY s.issued_at DESC LIMIT ?", (symbol, size, n, limit)).fetchall()
            except sqlite3.OperationalError:  # a database from before schema v8
                rows = []
        if not rows:
            try:
                rows = c.execute(
                    f"SELECT {cols}, (SELECT x.reason_text FROM suggestions x WHERE x.forecast_id = f.id "
                    "ORDER BY x.source LIMIT 1) AS reason_text, (SELECT x.action FROM suggestions x "
                    "WHERE x.forecast_id = f.id ORDER BY x.source LIMIT 1) AS action, NULL AS source "
                    "FROM forecasts f LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
                    "WHERE f.symbol=? AND f.model=? AND f.bar_size=? AND f.horizon_bars=? "
                    "ORDER BY f.issued_at DESC LIMIT ?", (symbol, model, size, n, limit)).fetchall()
            except sqlite3.OperationalError:
                rows = c.execute(
                    f"SELECT {cols}, NULL AS reason_text, NULL AS action, NULL AS source "
                    "FROM forecasts f LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
                    "WHERE f.symbol=? AND f.model=? AND f.bar_size=? AND f.horizon_bars=? "
                    "ORDER BY f.issued_at DESC LIMIT ?", (symbol, model, size, n, limit)).fetchall()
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
    lo, hi = decision.wilson(hits, n)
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


def _cumulative(frame: pd.DataFrame, col: str) -> pd.Series:
    """Running total of ``col`` over target time (rows that share a target time count together)."""
    return frame.assign(t=pd.to_datetime(frame["target_ts"], utc=True)).groupby("t")[col].sum().cumsum()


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
    curve = _cumulative(df, "pnl")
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
        "curves": {model: curve, "Always long": _cumulative(df, "long_pnl")},
        "naive": None,
    }
    if model != "naive":
        naive = _scored(symbol, "naive", horizon)
        if since:
            naive = naive[naive["target_ts"] >= since]
        if len(naive):
            ncurve = _cumulative(naive.assign(pnl=naive["pnl_gbp"].fillna(0) * stake / naive["stake_gbp"]), "pnl")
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


AUTO_MODEL = standing.AUTO_MODEL


def champion(horizon: str):
    """The pooled winner for a hold length over the last CHAMPION_WINDOW_DAYS days (rules: standing.pooled_winner)."""
    days = config.CHAMPION_WINDOW_DAYS
    return standing.pooled_winner(leaderboard(horizon, days), days)


def stock_champions(horizon: str) -> dict:
    """{yahoo symbol: row} of the models assigned to each stock for this hold length (see standing.assigned)."""
    size, n = parse_horizon(horizon)
    try:
        with _conn() as c:
            return standing.assigned(c, size, n)
    except sqlite3.OperationalError:  # no database yet
        return {}


def best_model(horizon: str, symbol=None):
    """The model to use for a hold length. With a ``symbol``: its assigned model, else naive (the labelled
    fallback: no model beat naive after costs on that stock). Without one: the pooled winner, else None."""
    if symbol:
        mine = stock_champions(horizon).get(symbol)
        return standing.pick_model(mine, None) or "naive"
    return standing.pick_model(None, champion(horizon))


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


def _champion_window_start() -> str:
    """Where the per-stock champion window begins: UTC, as stored."""
    return (_utc_now() - timedelta(days=config.CHAMPION_STOCK_WINDOW_DAYS)).strftime(FMT)


def band_table(horizon: str) -> list:
    """Band and median quality per model for a hold length over the champion window (see standing.band_scores)."""
    n = parse_horizon(horizon)[1]
    try:
        with _conn() as c:
            return standing.band_scores(c, _champion_window_start(), n)
    except sqlite3.OperationalError:
        return []


def skill_table(horizon: str) -> list:
    """Every real model on every stock for a hold length, over the champion window: error skill against naive,
    the Diebold-Mariano p, the same against the drift and seasonal_naive yardsticks, and whether it passes the skill test (rules: standing.qualifying). Best skill first."""
    n = parse_horizon(horizon)[1]
    try:
        with _conn() as c:
            stats = standing.model_stats(c, _champion_window_start())
    except sqlite3.OperationalError:
        return []
    names = {s["yahoo"]: s["ticker"] for s in symbols()}
    out = []
    for (sym, h), models_ in stats.items():
        if h != n or sym not in names:
            continue
        for m, s in models_.items():
            if m in BASELINES or s["rank_skill"] is None:
                continue
            out.append({"ticker": names[sym], "model": m, "n_err": s["n_err"], "skill": s["skill"], "p": s["p"],
                        "skill_drift": s["skill_drift"], "p_drift": s["p_drift"], "skill_seas": s["skill_seas"],
                        "rank_skill": s["rank_skill"], "real": standing.has_skill(s)})
    return sorted(out, key=lambda r: -r["rank_skill"])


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


def hourly_coverage() -> dict:
    """{yahoo: {n, last_ts}} for the hourly bars. Empty on a database from before schema v7."""
    try:
        with _conn() as c:
            rows = c.execute("SELECT symbol, count(*) AS n, max(ts) AS last_ts FROM bars_1h GROUP BY symbol").fetchall()
    except sqlite3.OperationalError:
        return {}
    return {r["symbol"]: dict(r) for r in rows}


def model_health() -> dict:
    """{yahoo: {trained, suggested}}: when the stock's ridge model was last fitted (``model_params``, live
    runs only) and the newest stored suggestion issue time. Missing keys mean never; empty before schema v8."""
    out: dict = {}
    for key, sql in (("trained", "SELECT symbol, max(fitted_at) AS t FROM model_params WHERE symbol != 'ALL' "
                                 "GROUP BY symbol"),
                     ("suggested", "SELECT symbol, max(issued_at) AS t FROM suggestions GROUP BY symbol")):
        try:
            with _conn() as c:
                for r in c.execute(sql).fetchall():
                    out.setdefault(r["symbol"], {})[key] = r["t"]
        except sqlite3.OperationalError:
            continue
    return out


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


# --- suggestions -------------------------------------------------------------------

def suggestions(model, horizon: str, stake: float = None) -> dict:
    """
    Upcoming trade ideas across every stock: each stock's latest forecast, if it has not been scored
    yet and its target time is still ahead. With a ``model`` every stock uses that model; with None
    each stock uses its own assigned model (falling back to naive, whose
    tickers are listed under "fallback": no model beat naive there). Returns {"trades": [...best
    expected profit first], "no_trade": [tickers], "fallback": [tickers]}; each
    trade row carries the forecast, the stock's details and its trade idea.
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
    want, fallback = {}, []  # fallback: yahoo symbols with no assigned model (naive is shown for them)
    if model is None:
        mine = stock_champions(horizon)
        for yahoo in info:
            m = standing.pick_model(mine.get(yahoo), None)
            want[yahoo] = m or "naive"
            if not m:
                fallback.append(yahoo)
    trades, no_trade = [], []
    for r in rows:
        fc = dict(r)
        if model is None and want.get(fc["symbol"]) != fc["model"]:
            continue
        sym = info.get(fc["symbol"], {"yahoo": fc["symbol"], "ticker": fc["symbol"], "exchange": "",
                                      "currency": "", "tz": "UTC"})
        idea = decision.trade_idea(fc, stake)
        if idea is None:
            no_trade.append(sym["ticker"])
            continue
        expected = idea["cases"][1]["pnl"] if len(idea["cases"]) > 1 else None
        trades.append({"fc": fc, "sym": sym, "idea": idea, "expected": expected})
    trades.sort(key=lambda t: (t["expected"] is None, -(t["expected"] or 0)))
    has_naive = {r["symbol"] for r in rows if r["model"] == "naive"}  # a fallback needs naive's forecast to show
    return {"trades": trades, "no_trade": sorted(no_trade),
            "fallback": sorted(info[y]["ticker"] for y in fallback if y in has_naive)}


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


# --- forecast vintages --------------------------------------------------------------

def _path_rows(sql: str, args: tuple = ()) -> list:
    try:
        with _conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
    except sqlite3.OperationalError:  # a database from before schema v9 has no forecast_paths yet
        return []


def vintage_models(symbol: str) -> list:
    """Models that have a stored path for this stock, the one with the newest vintage first."""
    return [r["model"] for r in _path_rows(
        "SELECT model FROM forecast_paths WHERE symbol=? GROUP BY model ORDER BY max(issued_at) DESC, model", (symbol,))]


def vintage_auto(symbol: str) -> dict:
    """The model the Vintages page shows when the box says Winner (auto), and why: {model, why, hold}.

    The stock's assigned (champion) model that has stored vintages, taking the hold length nearest the default
    one first (a stock can have a different champion at each hold). If it has none yet, the real (non-baseline)
    model with the newest vintages, else any model with vintages. ``why`` is 'assigned' or 'available', and
    ``model`` is None when nothing is stored for the stock."""
    have = vintage_models(symbol)
    if not have:
        return {"model": None, "why": None, "hold": None}
    want = parse_horizon(horizons_default())[1]
    for n in sorted(config.DAILY_HORIZONS, key=lambda h: (abs(h - want), h)):
        row = stock_champions(f"1d:{n}").get(symbol)
        if row and row["model"] in have:
            return {"model": row["model"], "why": "assigned", "hold": n}
    return {"model": next((m for m in have if m not in BASELINES), have[0]), "why": "available", "hold": None}


def horizons_default() -> str:
    """The hold length the dashboard defaults to: a couple of days ahead if forecasts exist for it."""
    hs = horizons()
    return "1d:2" if "1d:2" in hs else (hs[0] if hs else "1d:2")


def vintage_days(symbol: str, model: str, limit: int = 120) -> list:
    """The issue days that have a stored path for this stock and model, newest first: issued_at, trained_at,
    model_version, source."""
    return _path_rows(
        "SELECT issued_at, min(trained_at) AS trained_at, min(model_version) AS model_version, min(source) AS source "
        "FROM forecast_paths WHERE symbol=? AND model=? GROUP BY issued_at ORDER BY issued_at DESC LIMIT ?",
        (symbol, model, limit))


def vintage_paths(symbol: str, model: str, issued: list) -> pd.DataFrame:
    """Every step of the stored paths issued at these times (``issued_at`` values), by issue day then step."""
    marks = ",".join("?" * len(issued))
    rows = _path_rows(
        f"SELECT {', '.join(vintages.PATH_COLUMNS)} FROM forecast_paths WHERE symbol=? AND model=? "
        f"AND issued_at IN ({marks}) ORDER BY issued_at, step", (symbol, model, *issued)) if issued else []
    return pd.DataFrame(rows, columns=vintages.PATH_COLUMNS)


def vintage_target_dates(symbol: str, model: str, limit: int = 60) -> list:
    """Target dates that at least two vintages predicted, newest first, with how many did: target_date, n."""
    return _path_rows(
        "SELECT target_date, count(*) AS n FROM forecast_paths WHERE symbol=? AND model=? GROUP BY target_date "
        "HAVING count(*) >= 2 ORDER BY target_date DESC LIMIT ?", (symbol, model, limit))


def vintage_for_target(symbol: str, model: str, target_date: str) -> pd.DataFrame:
    """What each vintage predicted for one target date, oldest issue first."""
    rows = _path_rows(
        f"SELECT {', '.join(vintages.PATH_COLUMNS)} FROM forecast_paths WHERE symbol=? AND model=? AND target_date=? "
        "ORDER BY issued_at", (symbol, model, target_date))
    return pd.DataFrame(rows, columns=vintages.PATH_COLUMNS)


def closes_since(symbol: str, since: str) -> dict:
    """{date: close} of the daily bars from ``since`` on."""
    with _conn() as c:
        rows = c.execute("SELECT date, close FROM bars_1d WHERE symbol=? AND date>=? AND close IS NOT NULL "
                         "ORDER BY date", (symbol, since)).fetchall()
    return {r["date"]: r["close"] for r in rows}
