"""
Issue daily forecasts and score them. Both steps read and write stocks.db only.

issue: for an issue date, every model forecasts every horizon using only the closes up to that
date. evaluate: any forecast whose target day now has a bar is scored as a simulated trade
(stake, net of cost) against always-long. A backtest is just "issue on each of the last N
trading days, then evaluate"; the nightly run is the N = 1 case.
"""

import json
import logging
import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from stocks.collector import config
from stocks.forecaster import bands, features, models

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


def load_bars(conn, entry: dict) -> pd.DataFrame:
    """Daily closes with the hourly features of each day: date, close, rv, late_mom, n_bars (NaN where the
    day has too few hourly bars or none). An old database without ``bars_1h`` simply has no features."""
    bars = load_closes(conn, entry["yahoo"])
    try:
        rows = conn.execute("SELECT symbol, ts, close FROM bars_1h WHERE symbol=? AND close IS NOT NULL",
                            (entry["yahoo"],)).fetchall()
    except Exception:  # noqa: BLE001 - sqlite3.OperationalError on a database from before schema v7
        rows = []
    hourly = pd.DataFrame([dict(r) for r in rows], columns=["symbol", "ts", "close"])
    feats = features.daily_features(hourly, entry["tz"]).drop(columns="symbol")
    return bars.merge(feats, on="date", how="left")


def target_day(bars: pd.DataFrame, i: int, h: int) -> str:
    """The trading day ``h`` bars after row ``i``: the real bar's date when it exists, else ``h`` weekdays on."""
    j = i + h
    return bars["date"].iloc[j] if j < len(bars) else add_weekdays(bars["date"].iloc[i], h)


def insert_forecast(conn, entry: dict, bars: pd.DataFrame, i: int, h: int, model: str, version: str,
                    median: float, q10: float, q90: float, p_up: float) -> int:
    """Write one daily forecast issued at the close of bars row ``i`` for ``h`` trading days ahead (prices, not
    returns). The call (long, short or no trade) comes from the median move and DIRECTION_THRESHOLD_BPS. Every
    forecaster writes through here, so all models' rows mean the same thing. Returns 1 if new, 0 if it existed."""
    date = bars["date"].iloc[i]
    target = close_ts(target_day(bars, i, h), entry)
    last_close = float(bars["close"].iloc[i])
    ret = median / last_close - 1
    thr = config.DIRECTION_THRESHOLD_BPS / 10_000
    direction = "long" if ret > thr else "short" if ret < -thr else "no_trade"
    cur = conn.execute(
        "INSERT OR IGNORE INTO forecasts (symbol, model, model_version, issued_at, horizon_bars, bar_size, "
        "target_ts, last_close, pred_close, q10, q90, p_up, direction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (entry["yahoo"], model, version, close_ts(date, entry), h, "1d", target, last_close, median, q10, q90,
         p_up, direction))
    return cur.rowcount


def insert_path(conn, entry: dict, bars: pd.DataFrame, i: int, h: int, model: str, version: str, trained_at: str,
                source: str, median: float, q10: float, q90: float) -> int:
    """Write step ``h`` of the forecast path issued at the close of bars row ``i``. Append-only: a row that
    exists is never changed, with one exception: a 'live' row replaces a 'backfill' one for the same issue day
    and step (a backtest run earlier the same day must not hide the forecast the nightly run really made).
    Returns 1 if a row was written."""
    return conn.execute(
        "INSERT INTO forecast_paths (symbol, model, issued_at, step, target_date, model_version, trained_at, "
        "source, last_close, pred_close, q10, q90, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT (symbol, model, issued_at, step) DO UPDATE SET target_date=excluded.target_date, "
        "model_version=excluded.model_version, trained_at=excluded.trained_at, source=excluded.source, "
        "last_close=excluded.last_close, pred_close=excluded.pred_close, q10=excluded.q10, q90=excluded.q90, "
        "recorded_at=excluded.recorded_at WHERE forecast_paths.source='backfill' AND excluded.source='live'",
        (entry["yahoo"], model, close_ts(bars["date"].iloc[i], entry), h, target_day(bars, i, h), version,
         trained_at, source, float(bars["close"].iloc[i]), median, q10, q90,
         _iso(datetime.now(timezone.utc)))).rowcount


def write_forecast(conn, entry: dict, bars: pd.DataFrame, i: int, h: int, model: str, version: str, trained_at: str,
                   source: str, median: float, q10: float, q90: float, p_up: float) -> int:
    """The one place a model's forecast for ``h`` days ahead is stored. It goes to ``forecasts`` when ``h`` is a
    stored horizon (what is scored and ranked) and to ``forecast_paths`` when ``h`` is within PATH_STEPS (what
    the vintage page draws). Returns the ``forecasts`` rows inserted."""
    if h <= config.PATH_STEPS:
        insert_path(conn, entry, bars, i, h, model, version, trained_at, source, median, q10, q90)
    if h in config.DAILY_HORIZONS:
        return insert_forecast(conn, entry, bars, i, h, model, version, median, q10, q90, p_up)
    return 0


def band_book(conn, refit: int) -> "bands.BandBook":
    """A ``BandBook`` holding every stock in the watchlist, not only the ones being forecast.

    The band's pooled shrink target is the all-stock variance ratio, so a run limited to one ticker must
    still see the whole watchlist or that ticker would get a different band than it gets in a full run.
    Same reasoning as the pooled ridge fit in ``run``."""
    book = bands.BandBook(refit)
    for e in config.watchlist():
        bars = load_bars(conn, e)
        if len(bars) >= models.WARMUP + 1:
            book.add_bars(e["yahoo"], bars)
    return book


def band_of(bandbook, symbol: str, h: int, i: int, median_ret: float,
            sig: float) -> tuple[float, float, float]:
    """(q10 move, q90 move, half-width) around ``median_ret``: the per-stock band when a ``bandbook`` is
    given, else the shared volatility band. Both forecasters go through here so they cannot drift apart,
    and a book that has not seen this stock falls back rather than failing."""
    if bandbook is not None and bandbook.has(symbol):
        lo, hi, half = bandbook.band_at(symbol, h, i, median_ret)
        if math.isfinite(lo) and math.isfinite(hi) and half > 0:
            return lo, hi, half
    return median_ret - Z90 * sig, median_ret + Z90 * sig, Z90 * sig


def issue(conn, entry: dict, bars: pd.DataFrame, i: int, book: models.RidgeBook | None = None,
          source: str = "backfill", bandbook: "bands.BandBook | None" = None) -> int:
    """Forecasts issued at the close of bars row ``i`` (only rows <= i are used). Without a ``book`` only the
    baselines forecast. Every model uses hourly data: with a ``book``, a day without hourly features (too few
    hourly bars) gets no forecast from any model, so all models cover the same days. A feature model that
    also lacks training data writes no row. Returns rows inserted."""
    if i + 1 < models.WARMUP:
        return 0
    if book is not None and not book.has_features(entry["yahoo"], i):
        return 0
    closes = bars["close"].to_numpy()[: i + 1]
    last_close = float(closes[-1])
    steps = config.forecast_steps()
    ridge = book.predict(entry["yahoo"], i, steps) if book is not None else None
    preds = models.forecast_all(closes, steps, ridge)
    ewma = book.ewma(entry["yahoo"], i) if book is not None else float("nan")
    issued = close_ts(bars["date"].iloc[i], entry)
    fitted = close_ts(book.fit_day(entry["yahoo"], i), entry) if book is not None else issued
    n = 0
    for h in steps:
        sig = models.sigma(closes, h, ewma)
        for name, (by_h, version) in preds.items():
            if h not in by_h:
                continue
            ret = by_h[h]
            lo, hi, half = band_of(bandbook, entry["yahoo"], h, i, ret, sig)
            # The baselines have nothing to fit: they are "trained" on the issue day. The ridge models and the
            # ensemble were fitted on the book's last refit day.
            trained = fitted if name in (*models.RIDGE, models.ENSEMBLE[0]) else issued
            n += write_forecast(conn, entry, bars, i, h, name, version, trained, source, last_close * (1 + ret),
                                last_close * (1 + lo), last_close * (1 + hi),
                                phi(ret * bands.Z80 / half) if half > 0 else 0.5)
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


def rebuild_clear(conn, symbols: list[str], names: list[str] | None = None) -> int:
    """Delete these models' daily rows (default: this forecaster's) for these symbols so a run starts clean.
    Forecasts in the paper-trade ledger are kept: they are the live record, and a backtest re-issues the
    same rows anyway."""
    marks = ",".join("?" * len(symbols))
    names = names or models.NAMES
    nm = ",".join("?" * len(names))
    args = [*symbols, *names]
    picked = (f"SELECT id FROM forecasts WHERE bar_size='1d' AND symbol IN ({marks}) AND model IN ({nm}) "
              "AND id NOT IN (SELECT forecast_id FROM paper_trades)")
    conn.execute(f"DELETE FROM forecast_evals WHERE forecast_id IN ({picked})", args)
    # Vintages issued live are the record of what the models said on the day and are never deleted; the
    # reconstructions (backtests and catch-up fills) go, because the rebuild issues them again.
    conn.execute(f"DELETE FROM forecast_paths WHERE source='backfill' AND symbol IN ({marks}) AND model IN ({nm})", args)
    return conn.execute(f"DELETE FROM forecasts WHERE id IN ({picked})", args).rowcount


def catch_up_from(conn, entry: dict, bars: pd.DataFrame, names: list[str] | None = None) -> int:
    """Index of the first bar a live run should forecast from: every close since the newest forecast these
    models (default: this forecaster's) already issued for this symbol, so nights the Pi was off are filled
    in, at most CATCHUP_MAX_DAYS back. A symbol with no forecasts yet starts at its newest close; a backtest
    is how its history is built."""
    names = names or models.NAMES
    newest = conn.execute(
        f"SELECT max(issued_at) FROM forecasts WHERE symbol=? AND bar_size='1d' AND model IN "
        f"({','.join('?' * len(names))})", (entry["yahoo"], *names)).fetchone()[0]
    first = len(bars) - 1
    if newest:
        while first > 0 and close_ts(bars["date"].iloc[first - 1], entry) > newest:
            first -= 1
    return max(first, len(bars) - config.CATCHUP_MAX_DAYS)


def run(conn, entries: list[dict], issue_days: int, rebuild: bool = False, max_age_days: int | None = None,
        today: date | None = None, live: bool = False) -> dict:
    """Issue forecasts on each of the last ``issue_days`` trading days of every symbol, then score what can be.

    ``live`` (the nightly and on-demand run, not a backtest) instead issues from every close since the last run
    (``catch_up_from``) and lists the forecasts made from the newest close in ``live_ids`` for the paper-trade
    ledger. With ``max_age_days`` set, a symbol whose newest bar is older than that is not forecast, because it
    would look current but rest on old prices; it is listed in ``stale``."""
    out = {"issued": 0, "scored": 0, "cleared": 0, "short_history": [], "stale": [], "live_ids": []}
    today = today or datetime.now(timezone.utc).date()
    # Ridge fits: nightly in a live run, every REFIT_EVERY issue days in a backtest. The pooled model learns
    # from the whole watchlist (not only ``entries``, so a one-ticker run gives the same pooled forecast), so
    # load every stock before issuing anything.
    book = models.RidgeBook(1 if live else models.REFIT_EVERY)
    # The band is fitted per stock and per hold on the same refit schedule as the ridge fits, and its
    # pooled shrink target needs every stock, so the book is filled from the whole watchlist too.
    bandbook = bands.BandBook(1 if live else models.REFIT_EVERY)
    all_bars = {}
    chosen = {e["yahoo"] for e in entries}
    for e in [*entries, *(w for w in config.watchlist() if w["yahoo"] not in chosen)]:
        bars = load_bars(conn, e)
        if e["yahoo"] in chosen:
            all_bars[e["yahoo"]] = bars
        if len(bars) >= models.WARMUP + 1:
            book.add(e["yahoo"], bars)
            bandbook.add_bars(e["yahoo"], bars)
    with conn:
        if rebuild:
            out["cleared"] = rebuild_clear(conn, [e["yahoo"] for e in entries])
        for e in entries:
            bars = all_bars[e["yahoo"]]
            if len(bars) < models.WARMUP + 1:
                out["short_history"].append(e["yahoo"])
                continue
            newest = bars["date"].iloc[-1]
            if max_age_days is not None and (today - date.fromisoformat(newest)).days > max_age_days:
                out["stale"].append(f"{e['yahoo']} (newest bar {newest})")
                out["scored"] += evaluate(conn, e, bars)  # old forecasts can still mature
                continue
            first = catch_up_from(conn, e, bars) if live else max(0, len(bars) - issue_days)
            for i in range(first, len(bars)):
                # Only the newest close of a live run is a forecast made on the day; the rest are filled in after.
                out["issued"] += issue(conn, e, bars, i, book,
                                       "live" if live and i == len(bars) - 1 else "backfill", bandbook)
            if live:
                out["live_ids"] += [r[0] for r in conn.execute(
                    "SELECT id FROM forecasts WHERE symbol=? AND bar_size='1d' AND issued_at=?",
                    (e["yahoo"], close_ts(newest, e)))]
            out["scored"] += evaluate(conn, e, bars)
        if live:
            save_params(conn, book, bandbook)
    return out


def save_params(conn, book: models.RidgeBook, bandbook: "bands.BandBook | None" = None) -> int:
    """Store the newest fit of each ridge model, and of the band, in model_params (live runs only).
    The band is now fitted rather than assumed, so it is recorded like any other fit. Returns rows."""
    now = _iso(datetime.now(timezone.utc))
    n = 0
    for (model, who, h), (_day, fit) in book.latest.items():
        if h not in config.DAILY_HORIZONS:  # the in-between path steps are not stored fits
            continue
        params = {"features": features.FEATURE_NAMES, "alpha": fit["alpha"], "mu": fit["mu"].tolist(),
                  "sd": fit["sd"].tolist(), "ym": fit["ym"], "beta": fit["beta"].tolist()}
        conn.execute("INSERT OR REPLACE INTO model_params (model, symbol, horizon_bars, fitted_at, n_rows, params) "
                     "VALUES (?,?,?,?,?,?)", (model, who, h, now, fit["n"], json.dumps(params)))
        n += 1
    for (sym, h), (_row, pr) in (bandbook.latest.items() if bandbook else []):
        if h not in config.DAILY_HORIZONS:
            continue
        conn.execute("INSERT OR REPLACE INTO model_params (model, symbol, horizon_bars, fitted_at, n_rows, params) "
                     "VALUES (?,?,?,?,?,?)", ("band", sym, h, now, pr["n_z"], json.dumps(pr)))
        n += 1
    return n


def model_status(conn, expected: list[str]) -> list[dict]:
    """One row per model: daily forecasts written, newest issue, scored trades, hits and paper-trade (ledger)
    rows. ``note`` flags an expected model that has written nothing (MISSING) or whose newest issue day is
    older than the newest of any model (BEHIND: it stopped writing). Models in the table that are not
    expected (retired, or AutoGluon without the extra) are listed after, with a plain note."""
    found = {r["model"]: dict(r) for r in conn.execute(
        "SELECT f.model, count(*) AS forecasts, max(f.issued_at) AS newest, "
        "coalesce(sum(e.status = 'scored'), 0) AS scored, coalesce(sum(e.direction_hit), 0) AS hits, "
        "count(p.forecast_id) AS ledger FROM forecasts f "
        "LEFT JOIN forecast_evals e ON e.forecast_id = f.id "
        "LEFT JOIN paper_trades p ON p.forecast_id = f.id "
        "WHERE f.bar_size = '1d' GROUP BY f.model")}
    latest = max((r["newest"][:10] for r in found.values()), default="")
    out = []
    for name in [*expected, *sorted(set(found) - set(expected))]:
        r = found.get(name) or {"model": name, "forecasts": 0, "newest": None, "scored": 0, "hits": 0, "ledger": 0}
        if name not in expected:
            note = "not a current model"
        elif not r["forecasts"]:
            note = "MISSING: no forecasts"
        elif r["newest"][:10] < latest and name not in (*models.RIDGE, models.ENSEMBLE[0]):
            note = f"BEHIND: newest issue {r['newest'][:10]}, others {latest}"
        elif r["newest"][:10] < latest:  # feature models abstain on days without hourly features: not a fault
            note = f"abstaining: no features since {r['newest'][:10]}, others {latest}"
        else:
            note = ""
        out.append({**r, "note": note})
    return out


def record_paper_trades(conn, forecast_ids: list[int], now: datetime | None = None) -> int:
    """Write live forecasts to the paper-trade ledger, marking the one from the stock's assigned model (run
    after the models are re-assigned, so the mark matches what the dashboard suggests). A forecast whose
    target has already passed is not a trade anyone could have placed, so it is left out. Returns rows added."""
    stamp = _iso(now or datetime.now(timezone.utc))
    with conn:
        cur = conn.executemany(
            "INSERT OR IGNORE INTO paper_trades (forecast_id, recorded_at, assigned) "
            "SELECT f.id, ?, CASE WHEN c.model = f.model THEN 1 ELSE 0 END FROM forecasts f "
            "LEFT JOIN champions c ON c.symbol = f.symbol AND c.bar_size = f.bar_size "
            "AND c.horizon_bars = f.horizon_bars WHERE f.id = ? AND f.target_ts > ?",
            [(stamp, i, stamp) for i in forecast_ids])
    return max(cur.rowcount, 0)
