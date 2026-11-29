"""
Issue daily forecasts and score them. Both steps read and write stocks.db only.

issue: for an issue date, every model forecasts every horizon using only the closes up to that
date. evaluate: any forecast whose target day now has a bar is scored as a simulated trade
(stake, net of cost) against always-long. A backtest is just "issue on each of the last N
trading days, then evaluate"; the nightly run is the N = 1 case.
"""

import logging
import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from stocks.collector import config
from stocks.forecaster import models

logger = logging.getLogger(__name__)
Z90 = 1.2816  # 90th percentile of the standard normal


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def close_ts(date_iso: str, entry: dict) -> str:
    """UTC time of the exchange's close on a local trading day (the forecast's reference time)."""
    tz = ZoneInfo(entry["tz"])
    close_h = config.SESSIONS[entry["exchange"]][1]
    local = datetime.combine(datetime.fromisoformat(date_iso).date(), datetime.min.time(), tzinfo=tz)
    return _iso(local + timedelta(hours=close_h))


def local_date(ts_iso: str, entry: dict) -> str:
    return datetime.fromisoformat(ts_iso.replace("Z", "+00:00")).astimezone(ZoneInfo(entry["tz"])).date().isoformat()


def add_weekdays(date_iso: str, n: int) -> str:
    """n weekdays after a date. Ignores exchange holidays: a target that lands on one is scored 'skipped_no_bar'."""
    d = datetime.fromisoformat(date_iso).date()
    while n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d.isoformat()


def phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def load_closes(conn, symbol: str) -> pd.DataFrame:
    rows = conn.execute("SELECT date, close FROM bars_1d WHERE symbol=? AND close IS NOT NULL ORDER BY date",
                        (symbol,)).fetchall()
    return pd.DataFrame([dict(r) for r in rows], columns=["date", "close"])


def issue(conn, entry: dict, bars: pd.DataFrame, i: int) -> int:
    """Forecasts issued at the close of bars row ``i`` (only rows <= i are used). Returns rows inserted."""
    if i + 1 < models.WARMUP:
        return 0
    closes = bars["close"].to_numpy()[: i + 1]
    last_close, date = float(closes[-1]), bars["date"].iloc[i]
    issued = close_ts(date, entry)
    thr = config.DIRECTION_THRESHOLD_BPS / 10_000
    n = 0
    for h in config.DAILY_HORIZONS:
        j = i + h
        target = close_ts(bars["date"].iloc[j] if j < len(bars) else add_weekdays(date, h), entry)
        sig = models.sigma(closes, h)
        for name, (fn, version) in models.MODELS.items():
            ret = fn(closes, h)
            direction = "long" if ret > thr else "short" if ret < -thr else "no_trade"
            cur = conn.execute(
                "INSERT OR IGNORE INTO forecasts (symbol, model, model_version, issued_at, horizon_bars, bar_size, "
                "target_ts, last_close, pred_close, q10, q90, p_up, direction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (entry["yahoo"], name, version, issued, h, "1d", target, last_close, last_close * (1 + ret),
                 last_close * (1 + ret - Z90 * sig), last_close * (1 + ret + Z90 * sig),
                 phi(ret / sig) if sig else 0.5, direction))
            n += cur.rowcount
    return n


def evaluate(conn, entry: dict, bars: pd.DataFrame) -> int:
    """Score every unscored daily forecast for this symbol whose target day has a bar (or has passed). Returns rows."""
    by_date = dict(zip(bars["date"], bars["close"], strict=True))
    last_date = bars["date"].iloc[-1] if len(bars) else ""
    pending = conn.execute(
        "SELECT f.* FROM forecasts f LEFT JOIN forecast_evals e ON e.forecast_id=f.id "
        "WHERE f.symbol=? AND f.bar_size='1d' AND e.forecast_id IS NULL", (entry["yahoo"],)).fetchall()
    stake = config.STAKE_GBP
    cost = stake * config.COST_BPS / 10_000
    now = _iso(datetime.now(timezone.utc))
    n = 0
    for f in pending:
        day = local_date(f["target_ts"], entry)
        actual = by_date.get(day)
        if actual is None:
            if day < last_date:  # the day is behind us but has no bar (holiday): it will never be scored
                conn.execute("INSERT INTO forecast_evals (forecast_id, evaluated_at, stake_gbp, cost_bps, status) "
                             "VALUES (?,?,?,?,?)", (f["id"], now, stake, config.COST_BPS, "skipped_no_bar"))
                n += 1
            continue  # otherwise the target is still in the future
        true_ret = actual / f["last_close"] - 1
        pred_ret = f["pred_close"] / f["last_close"] - 1
        sign = {"long": 1, "short": -1}.get(f["direction"], 0)
        hit = None if sign == 0 else int((true_ret > 0) == (sign > 0))
        conn.execute(
            "INSERT INTO forecast_evals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f["id"], now, actual, true_ret, pred_ret, hit, abs(true_ret - pred_ret),
             int(f["q10"] <= actual <= f["q90"]), stake, config.COST_BPS,
             0.0 if sign == 0 else stake * sign * true_ret - cost,
             stake * true_ret - cost, "no_trade" if sign == 0 else "scored"))
        n += 1
    return n


def rebuild_clear(conn, symbols: list[str]) -> int:
    """Delete this forecaster's own daily rows for these symbols so a run starts clean."""
    marks = ",".join("?" * len(symbols))
    names = list(models.MODELS)
    nm = ",".join("?" * len(names))
    args = [*symbols, *names]
    conn.execute(f"DELETE FROM forecast_evals WHERE forecast_id IN (SELECT id FROM forecasts WHERE bar_size='1d' "
                 f"AND symbol IN ({marks}) AND model IN ({nm}))", args)
    return conn.execute(f"DELETE FROM forecasts WHERE bar_size='1d' AND symbol IN ({marks}) AND model IN ({nm})",
                        args).rowcount


def run(conn, entries: list[dict], issue_days: int, rebuild: bool = False, max_age_days: int | None = None,
        today: date | None = None) -> dict:
    """Issue forecasts on each of the last ``issue_days`` trading days of every symbol, then score what can be.

    With ``max_age_days`` set (the nightly and on-demand run, not a backtest), a symbol whose newest bar is older
    than that is not forecast, because it would look current but rest on old prices; it is listed in ``stale``."""
    out = {"issued": 0, "scored": 0, "cleared": 0, "short_history": [], "stale": []}
    today = today or datetime.now(timezone.utc).date()
    with conn:
        if rebuild:
            out["cleared"] = rebuild_clear(conn, [e["yahoo"] for e in entries])
        for e in entries:
            bars = load_closes(conn, e["yahoo"])
            if len(bars) < models.WARMUP + 1:
                out["short_history"].append(e["yahoo"])
                continue
            newest = bars["date"].iloc[-1]
            if max_age_days is not None and (today - date.fromisoformat(newest)).days > max_age_days:
                out["stale"].append(f"{e['yahoo']} (newest bar {newest})")
                out["scored"] += evaluate(conn, e, bars)  # old forecasts can still mature
                continue
            for i in range(max(0, len(bars) - issue_days), len(bars)):
                out["issued"] += issue(conn, e, bars, i)
            out["scored"] += evaluate(conn, e, bars)
    return out
