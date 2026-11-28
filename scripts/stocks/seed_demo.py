#!/usr/bin/env python3
"""
Fill a demo stocks database with synthetic bars, forecasts and scores so the dashboard
can be tested without network access or the real collector.

The data is made up (random-walk prices, models with invented skill). It is written to
data/stocks_demo.db, which is gitignored, and never to data/stocks.db unless you pass
--db explicitly. Run from the repo root:

    python scripts/stocks/seed_demo.py [--days 15] [--db data/stocks_demo.db]
    python tools/dev.py stocks --demo
"""

import argparse
import math
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils import collector_base as base  # noqa: E402
from stocks.collector import config, db  # noqa: E402

FMT = base.UTC_FMT
STEP = timedelta(minutes=5)
HORIZON = 12
DAILY_HORIZONS = [1, 2, 5, 10, 21]  # trading days; must not include 12 (see schema v3)
HISTORY_DAYS = 260  # daily sessions of synthetic history before the 5-minute bars
DEMO_TICKERS = ["AAPL", "MSFT", "JPM", "SHEL", "SAP", "CSU"]
# model -> (skill: share of the true move the model "sees", noise sd of its call, version)
MODELS = {
    "naive": (0.0, 0.0, "naive"),
    "ag_ETS": (0.0, 0.0016, "AutoGluon ETS demo"),
    "ag_DirectTabularLGB": (0.20, 0.0011, "demo-lgb-2026-11-01"),
    "ag_WeightedEnsemble": (0.35, 0.0010, "demo-ens-2026-11-01"),
}


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(FMT)


def phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def session_bars(rng, entry, days, now, start_price):
    """Random-walk 5m bars over the last ``days`` weekdays, ending no later than ``now``."""
    tz = ZoneInfo(entry["tz"])
    open_h, close_h = config.SESSIONS[entry["exchange"]]
    bars, price = [], start_price
    day = (now.astimezone(tz) - timedelta(days=days * 7 // 5 + 2)).date()
    while day <= now.astimezone(tz).date():
        if day.weekday() < 5:
            t = datetime.combine(day, datetime.min.time(), tzinfo=tz) + timedelta(hours=open_h)
            end = datetime.combine(day, datetime.min.time(), tzinfo=tz) + timedelta(hours=close_h)
            while t < end and t.astimezone(timezone.utc) <= now:
                o = price
                price = max(0.5, price * (1 + rng.gauss(0, 0.0006)))
                bars.append({"ts": iso(t), "open": o, "high": max(o, price) * 1.0003,
                             "low": min(o, price) * 0.9997, "close": price,
                             "volume": float(rng.randint(20_000, 400_000))})
                t += STEP
        day += timedelta(days=1)
    return bars[-days * 80:]  # keep the last ~days sessions of bars


def add_forecasts(conn, e, rng, issued, target, last_close, actual, horizon, bar_size, now,
                  sigma, noise_scale=1.0):
    """Insert one forecast per model (and its score when the target price is known)."""
    stake, cost = config.STAKE_GBP, config.STAKE_GBP * config.COST_BPS / 10_000
    thr = config.DIRECTION_THRESHOLD_BPS / 10_000
    true_ret = (actual / last_close - 1) if actual else None
    for model, (skill, noise, version) in MODELS.items():
        if true_ret is not None:
            pred_ret = skill * true_ret + rng.gauss(0, noise * noise_scale)
        else:
            pred_ret = rng.gauss(0, (noise or 0.0) * noise_scale)
        pred = last_close * (1 + pred_ret)
        q10, q90 = last_close * (1 + pred_ret - 1.2816 * sigma), last_close * (1 + pred_ret + 1.2816 * sigma)
        direction = "long" if pred_ret > thr else "short" if pred_ret < -thr else "no_trade"
        cur = conn.execute(
            "INSERT INTO forecasts (symbol, model, model_version, issued_at, horizon_bars, bar_size, target_ts, "
            "last_close, pred_close, q10, q90, p_up, direction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (e["yahoo"], model, version, issued, horizon, bar_size, target, last_close, pred, q10, q90,
             phi(pred_ret / sigma), direction))
        if actual is None:
            continue  # pending
        sign = {"long": 1, "short": -1}.get(direction, 0)
        hit = None if sign == 0 else int((true_ret > 0) == (sign > 0))
        conn.execute(
            "INSERT INTO forecast_evals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cur.lastrowid, iso(now), actual, true_ret, pred_ret, hit, abs(true_ret - pred_ret),
             int(q10 <= actual <= q90), stake, config.COST_BPS,
             0.0 if sign == 0 else stake * sign * true_ret - cost,
             stake * true_ret - cost, "no_trade" if sign == 0 else "scored"))


def daily_history(rng, first_date, first_open, n):
    """n weekday sessions of random-walk daily bars ending the day before first_date,
    scaled so the last close equals first_open (continuous with the 5-minute bars)."""
    dates, d = [], first_date
    while len(dates) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            dates.append(d)
    dates.reverse()
    price, closes = 100.0, []
    for _ in dates:
        price *= 1 + rng.gauss(0.0003, 0.011)
        closes.append(price)
    k = first_open / closes[-1]
    rows, prev = [], closes[0] * k
    for d, c in zip(dates, closes):
        c *= k
        rows.append({"date": d.isoformat(), "open": prev, "high": max(prev, c) * 1.004,
                     "low": min(prev, c) * 0.996, "close": c, "volume": float(rng.randint(2_000_000, 9_000_000))})
        prev = c
    return rows


def next_weekdays(date, n):
    d = date
    while n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def build_daily(conn, e, rng, daily, now):
    """Daily forecasts at each DAILY_HORIZONS horizon, issued every h sessions (non-overlapping),
    plus one pending forecast per horizon issued at the latest close."""
    tz = ZoneInfo(e["tz"])
    close_h = config.SESSIONS[e["exchange"]][1]

    def close_ts(date_iso):
        local = datetime.combine(datetime.fromisoformat(date_iso).date(), datetime.min.time(), tzinfo=tz)
        return iso(local + timedelta(hours=close_h))

    for h in DAILY_HORIZONS:
        last = len(daily) - 1
        for i in sorted(set(range(last % h, len(daily), h)) | {last}):
            j = i + h
            issued, last_close = close_ts(daily[i]["date"]), daily[i]["close"]
            if j <= last:
                target, actual = close_ts(daily[j]["date"]), daily[j]["close"]
            else:
                target = close_ts(next_weekdays(datetime.fromisoformat(daily[i]["date"]).date(), h).isoformat())
                actual = None
            if i != last and actual is None:
                continue
            add_forecasts(conn, e, rng, issued, target, last_close, actual, h, "1d", now,
                          sigma=0.011 * h ** 0.5, noise_scale=7 * h ** 0.5)


def build(conn, days: int, seed: int = 7) -> None:
    rng = random.Random(seed)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    now -= timedelta(minutes=now.minute % 5)
    entries = [e for e in config.watchlist() if e["ticker"] in DEMO_TICKERS]

    with conn:
        db.upsert(conn, "symbols", [{k: e[k] for k in ("yahoo", "ticker", "exchange", "currency", "tz")}
                                    for e in entries])
        for run in range(1, 8):
            conn.execute(
                "INSERT INTO collector_runs (job, started_at, finished_at, duration_s, success, rows_written) "
                "VALUES ('fetch', ?, ?, ?, 1, ?)",
                (iso(now - timedelta(days=run)), iso(now - timedelta(days=run) + timedelta(seconds=9)), 8.7, 1800))

        for e in entries:
            start = 150.0 if e["currency"] != "GBp" else 2800.0
            bars = session_bars(rng, e, days, now, start * rng.uniform(0.7, 1.4))
            db.upsert(conn, "bars_5m", [{"symbol": e["yahoo"], **b} for b in bars])
            by_day = {}
            for b in bars:
                by_day.setdefault(b["ts"][:10], []).append(b)
            recent = [{"date": d, "open": v[0]["open"], "high": max(x["high"] for x in v),
                       "low": min(x["low"] for x in v), "close": v[-1]["close"],
                       "volume": sum(x["volume"] for x in v)} for d, v in by_day.items()]
            first_date = datetime.fromisoformat(recent[0]["date"]).date()
            daily = daily_history(rng, first_date, recent[0]["open"], HISTORY_DAYS) + recent
            db.upsert(conn, "bars_1d", [{"symbol": e["yahoo"], **r} for r in daily])
            build_daily(conn, e, rng, daily, now)

            index = {b["ts"]: b for b in bars}
            times = [b["ts"] for b in bars]
            # Issue a forecast every 12 bars (non-overlapping) wherever the target bar exists.
            for i in range(0, len(times) - 1, HORIZON):
                issued = times[i]
                t_dt = datetime.strptime(issued, FMT).replace(tzinfo=timezone.utc)
                target = iso(t_dt + HORIZON * STEP)
                last_close = index[issued]["close"]
                actual = index[target]["close"] if target in index else None
                if actual is None and t_dt + HORIZON * STEP <= now:
                    continue  # target fell in a gap (overnight), skip
                if actual is not None and index[target]["ts"][:10] != issued[:10]:
                    continue
                add_forecasts(conn, e, rng, issued, target, last_close, actual, HORIZON, "5m", now, sigma=0.0022)


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed a demo stocks database")
    parser.add_argument("--days", type=int, default=15, help="trading days of history")
    parser.add_argument("--db", help="database file (default: data/stocks_demo.db)")
    args = parser.parse_args()

    path = Path(args.db) if args.db else config.DATA_DIR / "stocks_demo.db"
    if not args.db and "demo" not in path.name:
        sys.exit("Refusing to overwrite a non-demo database; pass --db explicitly.")
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    conn = db.connect(path)
    try:
        build(conn, args.days)
        counts = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                  for t in ("bars_5m", "forecasts", "forecast_evals")}
    finally:
        conn.close()
    print(f"Demo database {path}: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
