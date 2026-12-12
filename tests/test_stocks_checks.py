"""Bar quality checks (scripts/stocks/collector/checks.py) and the check job, on synthetic data (no network)."""

from datetime import date, timedelta

import pytest
import stocks_collect
from stocks.collector import checks, cli, config, db


def _bar(sym, day, close, volume=1000, high=None, low=None):
    return {"symbol": sym, "date": day, "open": close, "high": high or close * 1.01, "low": low or close * 0.99,
            "close": close, "volume": volume}


def _clean(sym="AAPL", n=10, start="2026-11-02"):
    d, rows = date.fromisoformat(start), []
    while len(rows) < n:
        if d.weekday() < 5:
            rows.append(_bar(sym, d.isoformat(), 100 + len(rows)))
        d += timedelta(days=1)
    return rows


def _kinds(issues):
    return [i.kind for i in issues]


def test_clean_bars_have_no_flags():
    assert checks.check_series(_clean()) == []


def _scale_from(rows, i, factor):
    for r in rows[i:]:
        for k in ("open", "high", "low", "close"):
            r[k] *= factor


def test_a_split_ratio_is_serious_and_flagged_once():
    rows = _clean()
    _scale_from(rows, 5, 0.5)  # a 2-for-1 split that is not restated in the history
    issues = checks.check_series(rows)
    assert _kinds(issues) == ["split"] and issues[0].serious and issues[0].date == rows[5]["date"]


def test_an_earnings_sized_move_is_only_a_minor_note():
    rows = _clean()
    _scale_from(rows, 5, 0.65)  # -35%, like NFLX in April 2022: not a split ratio
    issues = checks.check_series(rows)
    assert _kinds(issues) == ["big_move"] and not issues[0].serious


def test_pence_pounds_switch_has_its_own_flag():
    rows = _clean("SHEL.L")
    for r in rows[5:]:
        for k in ("open", "high", "low", "close"):
            r[k] /= 100
    issues = checks.check_series(rows)
    assert _kinds(issues) == ["pence_pounds"] and issues[0].date == rows[5]["date"]


def test_bad_ohlc_is_flagged():
    rows = _clean()
    rows[3]["high"], rows[3]["low"] = 90.0, 95.0  # high below low
    assert _kinds(checks.check_series(rows)) == ["bad_ohlc"]


def test_zero_volume_is_one_minor_flag_per_symbol():
    rows = _clean()
    rows[2]["volume"] = rows[4]["volume"] = 0
    issues = checks.check_series(rows)
    assert _kinds(issues) == ["zero_volume"] and "2 bar" in issues[0].detail and not issues[0].serious


def test_gap_is_flagged():
    rows = _clean(n=10)
    for r in rows[5:]:
        r["date"] = (date.fromisoformat(r["date"]) + timedelta(days=10)).isoformat()
    assert _kinds(checks.check_series(rows)) == ["gap"]


def test_restated_close_is_flagged_but_identical_overlap_is_not():
    new = [_bar("AAPL", "2026-11-02", 100.0), _bar("AAPL", "2026-11-03", 101.0)]
    stored = {("AAPL", "2026-11-02"): 100.0, ("AAPL", "2026-11-03"): 202.0}  # a 2-for-1 split in between
    issues = checks.check_restated(new, stored)
    assert _kinds(issues) == ["restated"] and issues[0].date == "2026-11-03"
    assert checks.check_restated(new, {("AAPL", "2026-11-02"): 100.0, ("AAPL", "2026-11-03"): 101.2}) == []


def test_summary_caps_lines_and_puts_serious_first():
    issues = [checks.Issue("gap", "A", f"2026-01-{d:02d}", "x") for d in range(1, 15)] + [
        checks.Issue("split", "Z", "2026-02-01", "y")]
    lines = checks.summary(issues, limit=10)
    assert len(lines) == 11 and "split" in lines[0] and lines[-1] == "... and 5 more"


@pytest.fixture
def stocks_db(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(cli.config, "LOCK_DIR", tmp_path)
    monkeypatch.setattr(cli.config, "LOG_DIR", tmp_path / "logs")
    return path


def _store(path, rows):
    conn = db.connect(path)
    with conn:
        db.upsert(conn, "bars_1d", rows)
    conn.close()


def test_check_job_passes_when_only_minor_notes(stocks_db):
    rows = _clean("NFLX")
    _scale_from(rows, 5, 0.65)
    _store(stocks_db, rows)
    ok, _, details = stocks_collect.main({"job": "check", "symbols": "NFLX"})
    assert ok and "big_move" in details


def _bars_dump(path):
    conn = db.connect(path)
    try:
        return [tuple(r) for r in conn.execute("SELECT * FROM bars_1d ORDER BY symbol, date")]
    finally:
        conn.close()


def test_check_job_clean_and_dirty(stocks_db, monkeypatch, capsys):
    _store(stocks_db, _clean("AAPL"))
    ok, message, details = stocks_collect.main({"job": "check", "symbols": "AAPL"})
    assert ok and message == "stocks check ok" and "AAPL: 10 bars" in details and "clean" in details

    bad = _clean("MSFT")
    _scale_from(bad, 4, 0.5)  # an unadjusted 2-for-1 split
    _store(stocks_db, bad)
    before = _bars_dump(stocks_db)
    ok, message, details = stocks_collect.main({"job": "check", "symbols": "MSFT"})
    assert not ok and "serious data issue" in details and "split" in details
    assert _bars_dump(stocks_db) == before  # the check never changes the bars


def test_fetch_audit_flags_a_split_in_the_overlap_but_still_writes(stocks_db, capsys):
    stored = _clean("AAPL")
    _store(stocks_db, stored)
    # Yahoo now returns the last 3 bars on a halved basis (a 2-for-1 split).
    new = [dict(r, close=r["close"] / 2, open=r["open"] / 2, high=r["high"] / 2, low=r["low"] / 2)
           for r in stored[-3:]]
    conn = db.connect(stocks_db)
    issues = cli._audit(conn, new)
    conn.close()
    assert "restated" in _kinds(issues)
    assert "data check:" in capsys.readouterr().out


# --- the watchlist and a backfill that needs no tickers ------------------------------------------


def test_watchlist_is_the_chosen_ten():
    tickers = [t for t, _ in config.WATCHLIST]
    assert sorted(tickers) == sorted(["AMZN", "MSFT", "GOOGL", "NFLX", "AAPL", "V", "SAP", "JPM", "SHEL", "COST"])
    assert all(exchange in config.EXCHANGES for _, exchange in config.WATCHLIST)


def test_backfill_without_symbol_covers_the_whole_watchlist(stocks_db, monkeypatch):
    seen = []
    monkeypatch.setattr(cli.fetch, "get_bars", lambda syms, interval, days: seen.append(syms) or {})
    cli.main(["backfill", "--days", "5"])
    assert len(seen[0]) == 10
