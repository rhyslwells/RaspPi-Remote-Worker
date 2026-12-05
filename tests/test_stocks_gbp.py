"""GBP prices (fx_1d, queries.price_text) and the Suggestions evidence rule. Small fixtures only: the real-data
run (live Yahoo bars and rates in a scratch database) is recorded in the CHANGELOG."""

import pytest
from stocks.collector import config, db
from stocks.dashboard import decision, queries


@pytest.fixture
def fx_db(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    conn = db.connect(path)
    with conn:
        # Rates in the range Yahoo returned in November 2026 (units of currency per 1 GBP).
        db.upsert(conn, "fx_1d", [
            {"pair": "GBPUSD=X", "date": "2026-11-26", "close": 1.30},
            {"pair": "GBPUSD=X", "date": "2026-11-27", "close": 1.35},
            {"pair": "GBPEUR=X", "date": "2026-11-27", "close": 1.20},
        ])
    conn.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    return path


def test_schema_v5_adds_fx_table_and_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS) >= 5
    conn.close()
    conn = db.connect(tmp_path / "s.db")  # reopening changes nothing
    assert conn.execute("SELECT count(*) FROM fx_1d").fetchone()[0] == 0


def test_pence_are_divided_by_100_without_any_rate(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "missing.db")
    assert queries.gbp_price(3643.0, "GBp") == pytest.approx(36.43)
    assert queries.price_text(3643.0, "GBp") == "£36.43 (3,643.00 pence)"
    assert queries.price_text(20.0, "GBP") == "£20.00"


def test_dollar_price_uses_the_rate_on_or_before_the_day(fx_db):
    assert queries.gbp_price(270.0, "USD", "2026-11-27") == pytest.approx(270 / 1.35)
    assert queries.gbp_price(270.0, "USD", "2026-11-28") == pytest.approx(270 / 1.35)  # weekend: newest before
    assert queries.gbp_price(270.0, "USD", "2026-11-26") == pytest.approx(270 / 1.30)
    assert queries.price_text(270.0, "USD", "2026-11-27") == "£200.00 (270.00 USD)"
    assert queries.price_text(240.0, "EUR", "2026-11-27") == "£200.00 (240.00 EUR)"


def test_missing_rate_falls_back_to_the_local_price(fx_db):
    assert queries.gbp_price(100.0, "CAD", "2026-11-27") is None  # no CAD rate stored
    assert queries.price_text(100.0, "CAD", "2026-11-27") == "100.00 CAD"
    assert queries.gbp_price(100.0, "USD", "2026-01-01") is None  # nothing on or before that day
    assert queries.price_text(None, "USD") == "n/a"


def test_old_database_without_fx_table_does_not_break_prices(tmp_path, monkeypatch):
    import sqlite3

    path = tmp_path / "old.db"
    sqlite3.connect(path).close()  # an empty file: no fx_1d table at all
    monkeypatch.setattr(db, "DB_PATH", path)
    assert queries.gbp_rate("USD") is None


def test_verdict_uses_the_given_minimum_sample():
    fc = {"direction": "long", "pred_close": 101.0, "last_close": 100.0}
    rec = {"n_trades": 40, "mean_pnl": 0.05, "mean_long": 0.01}
    assert decision.verdict(fc, rec)["label"].endswith("unproven")  # default MIN_SAMPLE is 100
    assert decision.verdict(fc, rec, config.CHAMPION_STOCK_MIN_SAMPLE)["label"].endswith("backed by track record")
