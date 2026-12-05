"""Paper-trade ledger and catch-up: live runs record their forecasts, backtests never do, a rebuild keeps them."""

from datetime import date, datetime, timedelta, timezone

import numpy as np

from stocks.collector import config, db
from stocks.forecaster import engine, models
from stocks_synth import add_hourly

AAPL = next(e for e in config.watchlist() if e["yahoo"] == "AAPL")


def _weekdays(start: date, n: int) -> list[str]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _db(tmp_path, days):
    conn = db.connect(tmp_path / "stocks.db")
    closes = 100 * np.exp(np.cumsum(np.random.default_rng(3).normal(0.0005, 0.01, len(days))))
    conn.executemany("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', ?, ?)",
                     list(zip(days, closes.tolist(), strict=True)))
    conn.commit()
    add_hourly(conn, days)  # every model needs hourly bars, so a day without them gets no forecast
    return conn


def _ledger(conn):
    return conn.execute("SELECT count(*), sum(assigned) FROM paper_trades").fetchone()


def test_live_run_records_newest_close_and_backtest_does_not(tmp_path):
    days = _weekdays(date(2026, 1, 5), 120)
    conn = _db(tmp_path, days)
    today = date.fromisoformat(days[-1])
    engine.run(conn, [AAPL], issue_days=30)  # a backtest
    assert _ledger(conn)[0] == 0

    out = engine.run(conn, [AAPL], 1, max_age_days=5, today=today, live=True)
    issued_newest = conn.execute("SELECT count(*) FROM forecasts WHERE issued_at=?",
                                 (engine.close_ts(days[-1], AAPL),)).fetchone()[0]
    assert len(out["live_ids"]) == issued_newest > 0
    as_of = datetime.fromisoformat(days[-1]).replace(tzinfo=timezone.utc)  # before every target day
    assert engine.record_paper_trades(conn, out["live_ids"], now=as_of) == issued_newest
    assert engine.record_paper_trades(conn, out["live_ids"], now=as_of) == 0  # idempotent


def test_forecast_whose_target_has_passed_is_not_recorded(tmp_path):
    days = _weekdays(date(2026, 1, 5), 120)
    conn = _db(tmp_path, days)
    out = engine.run(conn, [AAPL], 1, max_age_days=5, today=date.fromisoformat(days[-1]), live=True)
    much_later = datetime(2030, 1, 1, tzinfo=timezone.utc)
    assert engine.record_paper_trades(conn, out["live_ids"], now=much_later) == 0


def test_live_run_catches_up_missed_days(tmp_path):
    days = _weekdays(date(2026, 1, 5), 120)
    conn = _db(tmp_path, days[:-3])
    engine.run(conn, [AAPL], 1, live=True)  # first live run: only the newest close
    conn.executemany("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', ?, 100)", [(d,) for d in days[-3:]])
    conn.commit()
    add_hourly(conn, days[-3:])
    engine.run(conn, [AAPL], 1, live=True)  # the Pi was off for three nights
    issued = {r[0] for r in conn.execute("SELECT DISTINCT issued_at FROM forecasts")}
    assert {engine.close_ts(d, AAPL) for d in days[-4:]} <= issued


def test_rebuild_keeps_ledger_forecasts(tmp_path):
    days = _weekdays(date(2026, 1, 5), 120)
    conn = _db(tmp_path, days)
    out = engine.run(conn, [AAPL], 1, live=True)
    as_of = datetime.fromisoformat(days[-1]).replace(tzinfo=timezone.utc)
    kept = engine.record_paper_trades(conn, out["live_ids"], now=as_of)
    engine.run(conn, [AAPL], issue_days=10, rebuild=True)
    alive = conn.execute("SELECT count(*) FROM paper_trades p JOIN forecasts f ON f.id = p.forecast_id").fetchone()[0]
    assert alive == kept > 0


def test_model_status_flags_missing_and_behind_models(tmp_path):
    days = _weekdays(date(2025, 1, 6), 320)
    conn = _db(tmp_path, days)
    add_hourly(conn, days)
    engine.run(conn, [AAPL], issue_days=5)  # a short history, so a model that stops writing still has older rows
    out = engine.run(conn, [AAPL], 1, max_age_days=5, today=date.fromisoformat(days[-1]), live=True)
    engine.record_paper_trades(conn, out["live_ids"], now=datetime.fromisoformat(days[-1]).replace(tzinfo=timezone.utc))
    newest = engine.close_ts(days[-1], AAPL)
    conn.execute("DELETE FROM forecasts WHERE model='seasonal_naive' AND issued_at=?", (newest,))  # it stopped writing
    conn.execute("DELETE FROM forecasts WHERE model='ridge_stock' AND issued_at=?", (newest,))  # abstained: no fault
    conn.execute("UPDATE forecasts SET model='retired_model' WHERE model='ensemble'")
    rows = {r["model"]: r for r in engine.model_status(conn, [*models.NAMES, "ghost_model"])}
    assert rows["naive"]["note"] == "" and rows["naive"]["forecasts"] > 0 and rows["naive"]["ledger"] > 0
    assert rows["seasonal_naive"]["note"].startswith("BEHIND")
    assert rows["ridge_stock"]["note"].startswith("abstaining")
    assert rows["ensemble"]["note"].startswith("MISSING") and rows["ghost_model"]["note"].startswith("MISSING")
    assert rows["retired_model"]["note"] == "not a current model"
