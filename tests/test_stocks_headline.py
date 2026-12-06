"""forecaster/headline.py: following the suggestions against cash and buy-and-hold. Hand-set numbers in a tiny
database, then the real replay on synthetic bars checked against the placebo tool's own measurement."""

import math
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
from stocks import forecast
from stocks.collector import config, db
from stocks.forecaster import headline

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import stocks_placebo as pl  # noqa: E402
from test_stocks_placebo import _source  # noqa: E402

STAKE = config.STAKE_GBP


@pytest.fixture
def conn(tmp_path, monkeypatch):
    path = tmp_path / "stocks.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    c = db.connect(path)
    yield c
    c.close()


def _add(conn, symbol, day, hold, action, pnl, long_pnl, target=None, source="replay", status=None):
    """One suggestion with its forecast and score. ``pnl`` and ``long_pnl`` are pounds on the £10 stake."""
    target = target or (date.fromisoformat(day) + timedelta(days=hold)).isoformat()
    direction = {"buy": "long", "sell": "short", "hold": "no_trade"}[action]
    status = status or ("no_trade" if action == "hold" else "scored")
    with conn:
        fid = conn.execute(
            "INSERT INTO forecasts (symbol, model, issued_at, horizon_bars, target_ts, last_close, pred_close, q10, q90, "
            "direction, bar_size) VALUES (?, 'naive', ?, ?, ?, 100, 100, 99, 101, ?, '1d')",
            (symbol, f"{day}T21:00:00Z", hold, f"{target}T21:00:00Z", direction)).lastrowid
        conn.execute("INSERT INTO forecast_evals (forecast_id, evaluated_at, stake_gbp, cost_bps, pnl_gbp, "
                     "baseline_long_pnl_gbp, status) VALUES (?, 'x', ?, 10, ?, ?, ?)", (fid, STAKE, pnl, long_pnl, status))
        conn.execute("INSERT INTO suggestions (symbol, bar_size, horizon_bars, issued_at, source, model, forecast_id, "
                     "action, reason_code, reason_json, reason_text, created_at) VALUES "
                     "(?, '1d', ?, ?, ?, 'naive', ?, ?, 'naive_fallback', '{}', '', 'x')",
                     (symbol, hold, f"{day}T21:00:00Z", source, fid, action))


def test_followed_buy_and_hold_and_gap_are_shares_of_the_stake(conn):
    for day, action, pnl, long_pnl in (("2025-01-06", "buy", 0.5, 0.5), ("2025-01-07", "sell", 0.3, -0.3),
                                       ("2025-01-08", "hold", 0.0, 0.2), ("2025-01-09", "hold", 0.0, -0.1)):
        _add(conn, "AAPL", day, 2, action, pnl, long_pnl)
    (r,) = headline.measure(conn)
    assert r["hold"] == 2 and r["n"] == 4 and r["days"] == 4 and (r["buys"], r["sells"]) == (1, 1)
    assert r["followed"] == pytest.approx((0.05 + 0.03) / 4)  # a hold earns nothing
    assert r["long"] == pytest.approx((0.05 - 0.03 + 0.02 - 0.01) / 4)
    cost = config.COST_BPS / 1e4  # buy-and-hold pays no cost, always-long pays it in every window
    assert r["buy_hold"] == pytest.approx(r["long"] + cost)
    assert r["gap"] == pytest.approx(r["followed"] - r["buy_hold"])
    assert r["buy_mean"] == pytest.approx(0.05) and r["sell_mean"] == pytest.approx(0.03)
    assert r["exposure"] == pytest.approx(0.5)
    # a random timer long a quarter of the days and short a quarter: the drift cancels, only costs (half the days) remain
    assert r["matched"] == pytest.approx(-0.5 * config.COST_BPS / 1e4)
    assert r["edge"] == pytest.approx(r["followed"] - r["matched"])
    assert r["followed_gbp"] == pytest.approx(0.8) and r["hold_gbp"] == pytest.approx(0.3 + 4 * STAKE * cost)


def test_a_buy_trails_buy_and_hold_by_its_cost(conn):
    for i in range(10):
        _add(conn, "AAPL", f"2025-02-{i + 3:02d}", 1, "buy", 0.1 * (i - 4), 0.1 * (i - 4))
    (r,) = headline.measure(conn)
    assert r["gap"] == pytest.approx(-config.COST_BPS / 1e4)  # owning it never pays the cost again
    assert r["edge"] == pytest.approx(0)  # but it is in the market every day, so a random timer matches it exactly
    assert not r["verdict"] and "does not beat a random timer in the market as often" in r["failures"]


def _market(conn, outcomes, actions, hold=1):
    """One stock, one suggestion a day: day k has the market outcome ``outcomes[k]`` (the share of the stake
    buy-and-hold made, before cost) and the action ``actions[k]``, paid as the engine would pay it."""
    cost = config.COST_BPS / 1e4
    for k, (move, action) in enumerate(zip(outcomes, actions, strict=True)):
        pnl = {"buy": move - cost, "sell": -move - cost, "hold": 0.0}[action] * STAKE
        _add(conn, "AAPL", (date(2025, 1, 6) + timedelta(days=k)).isoformat(), hold, action, pnl, (move - cost) * STAKE)


def test_a_rule_with_no_timing_has_no_edge_however_it_leans(conn):
    # every action meets every market outcome once, so nothing about when to trade is known
    outcomes = [0.04, 0.02, -0.01, 0.03] * 3
    actions = ["buy", "sell", "hold"] * 4
    _market(conn, outcomes, actions)
    (r,) = headline.measure(conn)
    assert r["edge"] == pytest.approx(0, abs=1e-12) and not r["verdict"]


def test_being_long_in_a_rising_market_earns_no_credit(conn):
    _market(conn, [0.02] * 40, ["buy"] * 40)  # the market rose 2% a day and the rule just owned it
    (r,) = headline.measure(conn)
    assert r["followed"] > 0.018 and r["edge"] == pytest.approx(0, abs=1e-12)


def test_buying_the_best_day_and_sitting_out_the_rest_is_timing_but_trails_owning_it(conn):
    # a rising market where every fourth day is the big one: the rule buys only that day
    _market(conn, [0.05, 0.02, 0.02, 0.02] * 30, ["buy", "hold", "hold", "hold"] * 30)
    (r,) = headline.measure(conn)
    assert r["followed"] > 0 and r["gap"] < 0  # far less than owning the stock through every rise
    assert r["edge"] > 0.004 and r["edge_lo"] > 0  # but better than being in the market on a random quarter of days


def test_cutting_costs_by_not_trading_is_not_beating_buy_and_hold(conn):
    # always-long loses its cost every day, so staying in cash looks ahead of it; buy-and-hold pays nothing
    for i in range(40):
        _add(conn, "AAPL", (date(2025, 3, 3) + timedelta(days=i)).isoformat(), 1, "hold", 0.0, -config.STAKE_GBP * 0.001)
    (r,) = headline.measure(conn)
    assert r["followed"] - r["long"] == pytest.approx(0.001)  # ahead of always-long by exactly its cost
    assert r["gap"] == pytest.approx(0)  # level with buy-and-hold on a flat market
    assert r["exposure"] == 0 and r["matched"] == 0 and r["edge"] == 0  # all cash: nothing to beat, nothing earned
    assert "does not beat cash" in r["failures"]


def test_only_scored_calls_of_the_asked_source_and_stocks_count(conn):
    _add(conn, "AAPL", "2025-01-06", 1, "sell", 0.2, -0.2)
    _add(conn, "AAPL", "2025-01-07", 1, "buy", 0.0, 0.0, status="skipped_no_bar")  # never scored
    _add(conn, "AAPL", "2025-01-08", 1, "sell", 9.0, -9.0, source="live")
    _add(conn, "MSFT", "2025-01-06", 1, "buy", 5.0, 5.0)
    _add(conn, "AAPL", "2025-01-06", 5, "hold", 0.0, 0.1)
    out = headline.measure(conn, "replay")
    assert [r["hold"] for r in out] == [1, 5] and out[0]["n"] == 2  # the skipped call and the live one are out
    assert headline.measure(conn, "replay", ["AAPL"])[0]["n"] == 1
    assert headline.measure(conn, "live")[0]["followed_gbp"] == pytest.approx(9.0)
    with pytest.raises(ValueError):
        headline.measure(conn, "paper")


def test_independent_trades_wait_for_the_last_one_to_close():
    def row(symbol, day, target, action="buy"):
        return {"symbol": symbol, "day": day, "target_ts": target + "T21:00:00Z", "action": action}

    # a 5-day hold issued daily: day 1 is taken (free again on day 6), days 2 to 5 overlap it, day 6 is taken
    rows = [row("A", f"2025-01-{d:02d}", f"2025-01-{d + 5:02d}") for d in range(1, 9)]
    assert headline.independent_trades(rows) == 2
    rows += [row("B", f"2025-01-{d:02d}", f"2025-01-{d + 5:02d}") for d in range(1, 9)]  # each stock has its own clock
    assert headline.independent_trades(rows) == 4
    assert headline.independent_trades([row("A", "2025-01-01", "2025-01-06", "hold")]) == 0  # a hold is no trade
    assert headline.independent_trades([]) == 0


def test_the_standard_error_grows_when_days_are_correlated():
    iid = np.random.default_rng(3).normal(0, 1, 200)
    assert headline.newey_west_se(iid, 0) == pytest.approx(iid.std() / math.sqrt(200))  # no lag: the plain error
    slow = np.repeat(np.random.default_rng(3).normal(0, 1, 40), 5)  # each value lasts a 5-day window
    assert headline.newey_west_se(slow, 5) > 1.5 * headline.newey_west_se(slow, 0)
    assert math.isnan(headline.newey_west_se([1.0], 3))


def _winning_history(conn, hold=1, days=80, sells=True):
    """Buys that track buy-and-hold, holds when it fell, and sells that earn: the history that should pass."""
    rng = np.random.default_rng(1)
    for i in range(days):
        day = (date(2025, 1, 6) + timedelta(days=i)).isoformat()
        move = float(rng.normal(0, 0.3))
        if i % 3 == 0:
            _add(conn, "AAPL", day, hold, "buy", move, move)
        elif i % 3 == 1:
            _add(conn, "AAPL", day, hold, "hold", 0.0, -abs(move) - 0.1)  # cash while buy-and-hold lost
        elif sells:
            _add(conn, "AAPL", day, hold, "sell", abs(move) + 0.1, -abs(move) - 0.1)


def test_a_history_that_beats_cash_and_buy_and_hold_with_earning_sells_meets_the_tests(conn):
    _winning_history(conn)
    (r,) = headline.measure(conn)
    assert r["followed"] > 0 and r["gap"] > 0 and r["gap_lo"] > 0 and r["independent"] >= config.HEADLINE_MIN_TRADES
    assert r["verdict"] and r["failures"] == []


def test_each_failed_test_is_named(conn):
    _winning_history(conn, days=12)  # too few independent trades to count
    (r,) = headline.measure(conn)
    assert not r["verdict"] and any("independent trades" in f for f in r["failures"])
    for i in range(40):  # then sells that lose, which a good run of buys cannot hide
        _add(conn, "MSFT", (date(2025, 6, 2) + timedelta(days=i)).isoformat(), 1, "sell", -0.3, 0.3)
    (r,) = headline.measure(conn)
    assert "the sells lose money" in r["failures"] and not r["verdict"]


def test_empty_database_says_so(conn, capsys):
    assert headline.measure(conn) == []
    assert forecast.main(["headline"]) == 0
    assert "no scored replay suggestions yet" in capsys.readouterr().out


def test_report_prints_each_hold_with_its_verdict(conn, capsys):
    _winning_history(conn)
    _add(conn, "AAPL", "2025-01-06", 5, "hold", 0.0, 0.2)
    assert forecast.main(["headline"]) == 0
    out = capsys.readouterr().out
    assert "1 day" in out and "5 days" in out and "MEETS the four tests" in out
    assert "does not beat cash" in out and "tools/stocks_placebo.py" in out
    assert forecast.main(["headline", "--source", "live"]) == 0
    assert "no scored live suggestions yet" in capsys.readouterr().out


def test_agrees_with_the_placebo_tools_reading_of_the_same_replay(tmp_path):
    conn, _entry, _ = _source(tmp_path / "s.db")
    real = pl.measure(conn)  # runs the replay, then sums followed and always-long its own way
    results = {r["hold"]: r for r in headline.measure(conn)}
    assert set(results) == set(real["holds"]) == set(config.DAILY_HORIZONS)
    for h, p in real["holds"].items():
        assert results[h]["n"] == p["n"] and results[h]["sells"] == p["sells"]
        assert results[h]["followed"] == pytest.approx(p["followed"])
        assert results[h]["long"] == pytest.approx(p["long"])  # the placebo tool's yardstick is always-long
    # the oracle knows the future, so following the champion has to beat cash somewhere
    assert max(r["followed"] for r in results.values()) > 0
    assert max(r["edge"] for r in results.values()) > 0  # and beat a random timer who is in the market as often


def test_the_ledger_page_shows_the_headline_for_replay_and_live(conn):
    import importlib

    importlib.import_module("stocks.dashboard.app")
    from stocks.dashboard.pages import ledger

    _winning_history(conn)
    _add(conn, "AAPL", "2025-01-06", 5, "hold", 0.0, 0.2, source="live")
    text = str(ledger._headline_section())
    assert "Walk-forward replay of the champion rule" in text and "meets the four tests" in text
    assert "Live: the nightly run" in text and "does not beat cash" in text
    page = str(ledger.body("1d:1", None))  # no live ledger yet: the headline still shows, with the reason
    assert "buy-and-hold" in page and "Nothing recorded yet" in page


def test_the_ledger_page_without_a_database_table_says_nothing_scored(tmp_path, monkeypatch):
    import importlib

    importlib.import_module("stocks.dashboard.app")
    from stocks.dashboard.pages import ledger

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old.db")
    import sqlite3

    c = sqlite3.connect(tmp_path / "old.db")  # an old database: no suggestions table at all
    c.execute("CREATE TABLE forecasts (id INTEGER)")
    c.close()
    text = str(ledger._headline_section())
    assert text.count("No scored suggestions yet.") == 1 and "No replay yet" in text
