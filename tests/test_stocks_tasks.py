"""
The stocks_*.py task scripts and what they share (stocks/task_support.py), the collector's daily-bar
pipeline (fetch and backfill) and the Models page, on throwaway databases (no network).
"""

import types
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
import stocks_collect
import stocks_forecast
import stocks_notify
from stocks import forecast, task_support
from stocks.collector import cli, db, fetch
from stocks.dashboard import queries
from stocks.forecaster import ag
from stocks_synth import add_hourly

ENTRY = {"yahoo": "VOD.L", "ticker": "VOD", "exchange": "LSE", "currency": "GBp", "tz": "Europe/London"}


@pytest.fixture
def stocks_db(tmp_path, monkeypatch):
    """An empty stocks.db that every stocks module opens by default, with AutoGluon treated as absent."""
    path = tmp_path / "stocks.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(ag, "available", lambda: False)
    conn = db.connect(path)
    yield conn
    conn.close()


# --- task_support.run_cli ------------------------------------------------------------------------


def test_run_cli_captures_output_and_the_exit_code():
    def entry(argv):
        print("hello", argv)
        return 3

    assert task_support.run_cli(entry, ["x"]) == (3, "hello ['x']", None)


def test_run_cli_turns_an_argparse_exit_into_a_code():
    def rejects(argv):
        raise SystemExit(2)

    def bare_exit(argv):
        raise SystemExit()

    assert task_support.run_cli(rejects, [])[0] == 2
    assert task_support.run_cli(bare_exit, [])[0] == 2  # no code at all still counts as a failure


def test_run_cli_returns_other_errors_and_keeps_what_was_printed():
    def broken(argv):
        print("partial")
        raise ValueError("Not in the watchlist: ZZZ")

    assert task_support.run_cli(broken, []) == (1, "partial", "ValueError: Not in the watchlist: ZZZ")


# --- task_support.last_run -----------------------------------------------------------------------


def test_last_run_reads_the_newest_row_and_tolerates_a_missing_database(stocks_db, tmp_path, monkeypatch):
    assert task_support.last_run("fetch") is None
    db.record_run(stocks_db, "fetch", "2026-12-01T10:00:00Z", 1.5, True, 12)
    db.record_run(stocks_db, "fetch", "2026-12-02T10:00:00Z", 2.5, False, 0, "boom")
    row = task_support.last_run("fetch")
    assert (row["rows_written"], row["duration_s"], row["error"]) == (0, 2.5, "boom")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "missing.db")
    assert task_support.last_run("fetch") is None


# --- the task scripts ----------------------------------------------------------------------------


def test_collect_reports_the_run_the_collector_recorded(stocks_db, monkeypatch):
    def fake_cli(argv):
        print("data check: nothing odd")
        db.record_run(stocks_db, "fetch", "2026-12-01T10:00:00Z", 1.5, True, 12)
        return 0

    monkeypatch.setattr(cli, "main", fake_cli)
    ok, message, details = stocks_collect.main({"job": "fetch", "symbols": "AAPL"})
    assert (ok, message) == (True, "stocks fetch ok")
    assert details.startswith("12 rows in 1.5s") and "data check: nothing odd" in details


def test_collect_failures_name_the_job(stocks_db, monkeypatch):
    monkeypatch.setattr(cli, "main", lambda argv: 1)
    assert stocks_collect.main({"job": "check"})[:2] == (False, "stocks check failed")

    def unknown_ticker(argv):
        raise ValueError("Not in the watchlist: ZZZ")

    monkeypatch.setattr(cli, "main", unknown_ticker)
    assert stocks_collect.main({"job": "fetch", "symbols": "ZZZ"}) == (
        False, "stocks fetch failed", "ValueError: Not in the watchlist: ZZZ")
    assert stocks_collect.main({"job": "backfill"})[:2] == (False, "stocks backfill failed")


def test_collect_caps_hourly_backfill_at_700_days(stocks_db, monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "main", lambda argv: seen.append(argv) or 0)
    stocks_collect.main({"job": "backfill", "symbols": "AAPL", "days": 1500, "interval": "1h"})
    stocks_collect.main({"job": "backfill", "symbols": "AAPL", "days": 900})
    assert seen == [["backfill", "--symbol", "AAPL", "--days", "700", "--interval", "1h"],
                    ["backfill", "--symbol", "AAPL", "--days", "900", "--interval", "1d"]]


def test_forecast_task_maps_exit_codes_and_recorded_errors(stocks_db, monkeypatch):
    monkeypatch.setattr(forecast, "main", lambda argv: 1)
    assert stocks_forecast.main({"job": "status"})[:2] == (False, "stocks forecast status: a model is not writing")
    db.record_run(stocks_db, "forecast_run", "2026-12-01T10:00:00Z", 1.0, False, 0, "RuntimeError: every ticker is stale")
    assert stocks_forecast.main({"job": "run", "symbols": "AAPL"}) == (
        False, "stocks forecast run failed", "RuntimeError: every ticker is stale")
    monkeypatch.setattr(forecast, "main", lambda argv: 0)
    assert stocks_forecast.main({"job": "run", "symbols": "AAPL"})[:2] == (True, "stocks forecast run ok")


def test_forecast_task_checks_its_own_arguments(stocks_db, monkeypatch):
    seen = []
    monkeypatch.setattr(forecast, "main", lambda argv: seen.append(argv) or 0)
    for params in ({"job": "nope", "symbols": "AAPL"}, {"job": "run", "symbols": ""},
                   {"job": "backtest", "symbols": "AAPL", "holdout_days": 5000}):
        assert stocks_forecast.main(params)[:2] == (False, "stocks forecast failed")
    assert not seen
    assert stocks_forecast.main({"job": "ag_backtest", "symbols": "AAPL", "holdout_days": 60, "rebuild": "yes"})[0]
    assert seen == [["ag-backtest", "--symbol", "AAPL", "--holdout-days", "60", "--rebuild"]]


def test_notify_task_passes_the_symbol_through(monkeypatch):
    seen = []
    monkeypatch.setattr(forecast, "main", lambda argv: seen.append(argv) or 0)
    assert stocks_notify.main({"symbol": "AAPL"})[:2] == (True, "Sent suggestions for AAPL to the phone")
    assert stocks_notify.main({})[:2] == (True, "Sent suggestions for all stocks to the phone")
    assert seen == [["notify", "--symbol", "AAPL"], ["notify"]]
    monkeypatch.setattr(forecast, "main", lambda argv: 1)
    assert stocks_notify.main({})[:2] == (False, "stocks notify failed")


# --- the collector's daily-bar pipeline ----------------------------------------------------------


def _daily_frame(*symbols, days=("2026-11-30", "2026-12-01")):
    rows = [{"symbol": s, "ts": pd.Timestamp(d, tz="UTC"), "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5,
             "volume": 10.0} for s in symbols for d in days]
    return pd.DataFrame(rows, columns=["symbol", "ts", *fetch.FIELDS])


@pytest.fixture
def collector(tmp_path, monkeypatch):
    """A scratch database, one watchlist entry and a fake Yahoo that serves daily bars (and no hourly ones)."""
    conn = db.connect(tmp_path / "s.db")
    calls = []

    def fake_bars(symbols, interval, days):
        calls.append((list(symbols), interval, days))
        return _daily_frame(*symbols) if interval == "1d" else fetch._empty()

    monkeypatch.setattr(cli, "select", lambda names: [ENTRY])
    monkeypatch.setattr(fetch, "get_bars", fake_bars)
    yield conn, calls
    conn.close()


def _stored(conn):
    return (conn.execute("SELECT count(*) FROM bars_1d").fetchone()[0],
            [r[0] for r in conn.execute("SELECT yahoo FROM symbols")])


def test_fetch_and_backfill_store_daily_bars_the_same_way(collector):
    conn, calls = collector
    assert cli._run_fetch(conn, types.SimpleNamespace(symbol=None)) == 2  # the hourly step is best effort
    assert _stored(conn) == (2, ["VOD.L"])
    assert calls[0] == (["VOD.L"], "1d", cli.config.DAILY_LOOKBACK_DAYS)

    calls.clear()
    assert cli._run_backfill(conn, types.SimpleNamespace(symbol=None, interval="1d", days=300)) == 2
    assert _stored(conn) == (2, ["VOD.L"])  # same bars again: replaced, not duplicated
    assert calls == [(["VOD.L"], "1d", 300)]


def test_fetch_and_backfill_fail_when_no_ticker_returns_anything(collector, monkeypatch):
    conn, _ = collector
    monkeypatch.setattr(fetch, "get_bars", lambda symbols, interval, days: fetch._empty())
    with pytest.raises(RuntimeError, match="no ticker returned any data"):
        cli._run_fetch(conn, types.SimpleNamespace(symbol=None))
    with pytest.raises(RuntimeError, match="no ticker returned any data"):
        cli._run_backfill(conn, types.SimpleNamespace(symbol=None, interval="1d", days=300))
    assert _stored(conn) == (0, [])


def test_daily_lookback_widens_to_fill_a_gap_but_never_past_the_cap(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    assert cli.daily_lookback(conn, ["AAPL"]) == cli.config.DAILY_LOOKBACK_DAYS  # nothing stored: the usual window
    with conn:
        conn.execute("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', '2015-01-02', 100)")
    assert cli.daily_lookback(conn, ["AAPL"]) == cli.config.DAILY_BACKFILL_MAX_DAYS
    stale = (datetime.now(timezone.utc).date() - timedelta(days=30)).isoformat()
    with conn:
        conn.execute("INSERT INTO bars_1d (symbol, date, close) VALUES ('MSFT', ?, 100)", (stale,))
    assert cli.daily_lookback(conn, ["MSFT"]) == 33  # the 30 day gap plus 3 days of overlap


# --- the dashboard ---------------------------------------------------------------------------------


def _backtested(stocks_db):
    from test_stocks_cli_queries import _bars, _weekdays

    days = _weekdays(date.today(), 320)
    _bars(stocks_db, days)
    add_hourly(stocks_db, days)
    with stocks_db:
        stocks_db.execute("INSERT INTO symbols VALUES ('AAPL', 'AAPL', 'NASDAQ', 'USD', 'America/New_York')")
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "40"]) == 0


def test_models_page_shows_the_band_quality_table(stocks_db):
    """The page, the changelog and docs/stocks.md all say it does; it computed the numbers and never drew them."""
    import importlib

    importlib.import_module("stocks.dashboard.app")
    from stocks.dashboard.pages import models as models_page

    _backtested(stocks_db)
    body, status = models_page.body("1d:5", "naive", None)
    page = str(body)
    assert "Band quality" in page and "In the band (aim 80%)" in page and "Pinball skill vs naive" in page
    assert "winner" in status.lower()  # the hidden status line says who is winning (or that nobody is yet)


def test_suggestions_report_trades_no_trade_and_fallback_only(stocks_db):
    _backtested(stocks_db)
    assert set(queries.suggestions(None, "1d:5")) == {"trades", "no_trade", "fallback"}


# --- replay from the phone, and a backfill that fits its timeout ---------------------------------


def test_forecast_task_runs_replay(stocks_db, monkeypatch):
    seen = []
    monkeypatch.setattr(forecast, "main", lambda argv: seen.append(argv) or 0)
    ok, _, _ = stocks_forecast.main({"job": "replay", "symbols": "AAPL"})
    assert ok and seen[0] == ["replay", "--symbol", "AAPL"]


def test_replay_without_tickers_covers_every_stock(stocks_db, monkeypatch):
    seen = []
    monkeypatch.setattr(forecast, "main", lambda argv: seen.append(argv) or 0)
    ok, _, _ = stocks_forecast.main({"job": "replay", "symbols": ""})
    assert ok and seen[0] == ["replay"]


def test_backfill_timeout_allows_a_full_history_load():
    assert stocks_collect.TIMEOUT_S >= 3600
