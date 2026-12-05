"""Hourly bars: migration v7, rows_1h, hourly checks and the hourly fetch, on synthetic data (no network)."""

from datetime import date, timedelta

import pandas as pd
from stocks.collector import checks, cli, db, fetch
from stocks_synth import add_hourly

NY = ("America/New_York", 9.5, 16.0)


def _hour_ts(day, hour_utc):
    return f"{day}T{hour_utc:02d}:00:00Z"


def _bar(sym, ts, close=100.0, volume=1000):
    return {"symbol": sym, "ts": ts, "open": close, "high": close * 1.01, "low": close * 0.99,
            "close": close, "volume": volume}


def _day(sym, day, n=7, start_utc=14, close=100.0):
    return [_bar(sym, _hour_ts(day, start_utc + i), close + i * 0.1) for i in range(n)]


def test_v6_db_upgrades_to_v7_with_data_intact(tmp_path):
    path = tmp_path / "old.db"
    old = db.base.connect(path, db.MIGRATIONS[:6], "stocks.db", db.logger)
    with old:
        old.execute("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', '2026-11-02', 100)")
    assert old.execute("PRAGMA user_version").fetchone()[0] == 6
    old.close()

    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS) >= 7
    assert conn.execute("SELECT close FROM bars_1d WHERE symbol='AAPL'").fetchone()[0] == 100
    assert conn.execute("SELECT count(*) FROM bars_1h").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM model_params").fetchone()[0] == 0


def test_rows_1h_format_and_drops_forming_bars():
    ts = pd.to_datetime(["2026-11-02 14:30:00", "2026-11-02 15:30:00", "2026-11-02 16:30:00"], utc=True)
    df = pd.DataFrame({"symbol": "AAPL", "ts": ts, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5,
                       "volume": 10.0})
    now = pd.Timestamp("2026-11-02 16:40:00", tz="UTC")
    rows = fetch.rows_1h(df, now)
    assert [r["ts"] for r in rows] == ["2026-11-02T14:30:00Z", "2026-11-02T15:30:00Z"]
    assert rows[0]["close"] == 1.5 and rows[0]["symbol"] == "AAPL"
    # A bar starting in the future is dropped too.
    assert fetch.rows_1h(df, pd.Timestamp("2026-11-02 14:10:00", tz="UTC")) == []


def test_clean_hourly_day_has_no_flags():
    assert checks.check_hourly(_day("AAPL", "2026-11-02"), {"AAPL": NY}) == []


def test_hourly_checks_flag_problems():
    rows = _day("AAPL", "2026-11-02")
    rows += _day("AAPL", "2026-11-03", n=2)  # short day
    rows += [_bar("AAPL", _hour_ts("2026-11-04", 15), close=10000.0)]  # unit switch (and a short day)
    bad = _bar("AAPL", _hour_ts("2026-11-05", 15), close=100.0)
    bad["high"], bad["low"] = 90.0, 95.0
    rows += [bad, _bar("AAPL", _hour_ts("2026-11-06", 15), volume=0), rows[0]]
    kinds = {i.kind for i in checks.check_hourly(rows, {"AAPL": NY})}
    assert {"short_day", "pence_pounds", "bad_ohlc", "zero_volume", "duplicate"} <= kinds


def test_long_day_and_local_date_grouping():
    # 8 bars in a 6.5 hour session is flagged; 21:00 UTC is still the same New York day (4pm, EST).
    rows = _day("AAPL", "2026-11-02", n=8, start_utc=14)
    issues = checks.check_hourly(rows, {"AAPL": NY})
    assert [(i.kind, i.date) for i in issues] == [("long_day", "2026-11-02")]
    assert checks.bars_per_day(rows, "America/New_York") == {"2026-11-02": 8}


def test_hourly_lookback_and_fetch_write(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "h.db")
    assert cli.hourly_lookback(conn, ["AAPL"]) == cli.config.HOURLY_LOOKBACK_DAYS
    entry = {"yahoo": "AAPL", "ticker": "AAPL", "exchange": "NASDAQ", "currency": "USD",
             "tz": "America/New_York"}
    frame = pd.DataFrame(_day("AAPL", "2026-11-02"))
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True)
    monkeypatch.setattr(fetch, "get_bars", lambda symbols, interval, days: frame)
    assert cli._fetch_hourly(conn, [entry], 5) == 7
    assert conn.execute("SELECT count(*) FROM bars_1h").fetchone()[0] == 7
    # Stored hourly bars are 2026-11-02, long ago: the lookback widens but never passes the cap.
    assert cli.config.HOURLY_LOOKBACK_DAYS < cli.hourly_lookback(conn, ["AAPL"]) <= 700


def test_baselines_forecast_only_on_days_with_hourly_bars(tmp_path):
    """Every model uses hourly data: a day without hourly features gets no forecast from any model."""
    import numpy as np

    from stocks.collector import config, db
    from stocks.forecaster import engine, models

    conn = db.connect(tmp_path / "stocks.db")
    days, d = [], date(2025, 1, 1)
    while len(days) < 200:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)
    closes = 100 * np.exp(np.cumsum(np.random.default_rng(3).normal(0.0005, 0.01, len(days))))
    with conn:
        conn.executemany("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', ?, ?)",
                         list(zip(days, closes.tolist(), strict=True)))
    add_hourly(conn, days[100:])  # hourly bars only for the second half
    entry = next(e for e in config.watchlist() if e["yahoo"] == "AAPL")
    out = engine.run(conn, [entry], 190)
    assert out["issued"] > 0
    issued = {r[0][:10] for r in conn.execute("SELECT DISTINCT issued_at FROM forecasts WHERE model='naive'")}
    assert issued and min(issued) >= days[100] and models.WARMUP < 100
