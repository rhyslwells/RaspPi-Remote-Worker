"""Stale-bar guard, pre-rebuild backup and the stocks_update task, on throwaway databases (no network)."""

import sqlite3
from datetime import date, timedelta

import stocks_update
from stocks_synth import add_hourly
from stocks import forecast, task_support
from stocks.collector import cli, db
from stocks.forecaster import engine, models

TODAY = date(2026, 11, 30)
ENTRY = {"yahoo": "AAPL", "ticker": "AAPL", "exchange": "NASDAQ", "currency": "USD", "tz": "America/New_York"}


def _entry(sym):
    return {**ENTRY, "yahoo": sym, "ticker": sym}


def _bars(conn, symbol, last, n=None):
    """n weekday bars ending on ``last``."""
    n = n or models.WARMUP + 5
    d, days = date.fromisoformat(last), []
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d -= timedelta(days=1)
    with conn:
        for i, day in enumerate(sorted(days)):
            conn.execute("INSERT INTO bars_1d (symbol, date, close) VALUES (?,?,?)", (symbol, day, 100 + i * 0.1))
    add_hourly(conn, sorted(days), symbol=symbol)  # every model forecasts only on days with hourly bars


def _count(path, table="forecasts"):
    conn = db.base.connect(path, db.MIGRATIONS, "stocks.db", db.logger)
    try:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def test_stale_ticker_is_skipped_and_fresh_one_issued(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    _bars(conn, "OLD", "2026-11-10")
    _bars(conn, "NEW", "2026-11-27")
    out = engine.run(conn, [_entry("OLD"), _entry("NEW")], 1, max_age_days=5, today=TODAY)
    assert out["stale"] == ["OLD (newest bar 2026-11-10)"]
    assert out["issued"] > 0
    assert conn.execute("SELECT count(*) FROM forecasts WHERE symbol='OLD'").fetchone()[0] == 0


def test_backtest_ignores_staleness(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    _bars(conn, "OLD", "2026-11-10")
    out = engine.run(conn, [_entry("OLD")], 3, max_age_days=None, today=TODAY)
    assert out["stale"] == [] and out["issued"] > 0


def test_pre_rebuild_backup_keeps_three_and_leaves_weekly_alone(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    _bars(conn, "AAPL", "2026-11-27")
    for stamp in ("20261101-000001", "20261101-000002", "20261101-000003", "20261101-000004"):
        copy = db.backup(conn, "pre-rebuild", 3, stamp)
    names = sorted(p.name for p in (tmp_path / "backups").glob("pre-rebuild-*.db"))
    assert names == [f"pre-rebuild-20261101-00000{i}.db" for i in (2, 3, 4)]
    assert sqlite3.connect(copy).execute("SELECT count(*) FROM bars_1d").fetchone()[0] > 0
    for day in range(1, 7):  # weekly job keeps 4 and never touches the pre-rebuild copies
        db.backup(conn, "stocks", 4, f"2026110{day}")
    assert len(list((tmp_path / "backups").glob("stocks-*.db"))) == 4
    assert len(list((tmp_path / "backups").glob("pre-rebuild-*.db"))) == 3


def _point_forecast_at(monkeypatch, path):
    monkeypatch.setattr(db, "connect", lambda p=None: db.base.connect(path, db.MIGRATIONS, "stocks.db", db.logger))
    monkeypatch.setattr(forecast, "select", lambda syms: [_entry("AAPL")])


def test_rebuild_makes_a_backup_first(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    conn = db.connect(path)
    _bars(conn, "AAPL", "2026-11-27", n=models.WARMUP + 30)
    conn.close()
    _point_forecast_at(monkeypatch, path)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "3"]) == 0
    assert not (tmp_path / "backups").exists()  # no rebuild, no copy
    n = _count(path)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "3", "--rebuild"]) == 0
    (copy,) = (tmp_path / "backups").glob("pre-rebuild-*.db")
    assert sqlite3.connect(copy).execute("SELECT count(*) FROM forecasts").fetchone()[0] == n


def test_rebuild_aborts_without_deleting_when_backup_fails(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    conn = db.connect(path)
    _bars(conn, "AAPL", "2026-11-27", n=models.WARMUP + 30)
    engine.run(conn, [_entry("AAPL")], 3)
    conn.close()
    before = _count(path)
    _point_forecast_at(monkeypatch, path)

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(db, "backup", boom)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--rebuild", "--holdout-days", "3"]) == 1
    assert _count(path) == before > 0


def test_run_fails_when_every_ticker_is_stale(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    conn = db.connect(path)
    _bars(conn, "AAPL", "2026-01-09", n=models.WARMUP + 30)
    conn.close()
    _point_forecast_at(monkeypatch, path)
    assert forecast.main(["run", "--symbol", "AAPL"]) == 1
    assert _count(path) == 0


def test_update_stops_when_fetch_fails(monkeypatch):
    called = []
    monkeypatch.setattr(cli, "main", lambda argv: 1)
    monkeypatch.setattr(forecast, "main", lambda argv: called.append(argv) or 0)
    ok, message, _ = stocks_update.main({"symbols": "AAPL"})
    assert (ok, message) == (False, "stocks update failed at fetch") and not called


def test_update_runs_fetch_then_forecast(monkeypatch):
    order = []
    monkeypatch.setattr(cli, "main", lambda argv: order.append(("fetch", argv)) or 0)
    monkeypatch.setattr(forecast, "main", lambda argv: order.append(("forecast", argv)) or 0)
    ok, message, details = stocks_update.main({"symbols": "AAPL MSFT"})
    assert ok and message == "stocks update ok" and "Fetch ok" in details
    assert order == [("fetch", ["fetch", "--symbol", "AAPL", "MSFT"]),
                     ("forecast", ["run", "--symbol", "AAPL", "MSFT"])]


def test_update_reports_forecast_failure(monkeypatch):
    monkeypatch.setattr(cli, "main", lambda argv: 0)
    monkeypatch.setattr(forecast, "main", lambda argv: 1)
    monkeypatch.setattr(task_support, "last_run", lambda job: {"error": "every ticker is stale"})
    ok, message, details = stocks_update.main({})
    assert not ok and message == "stocks update failed at forecast" and "stale" in details
