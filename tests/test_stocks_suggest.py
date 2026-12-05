"""The stored suggestions and the walk-forward replay (scripts/stocks/forecaster/suggest.py)."""

import json
from datetime import date, datetime, timedelta, timezone

from stocks.collector import config, db
from stocks.forecaster import suggest

DAY0 = date(2026, 1, 5)


def _ts(d: date) -> str:
    return datetime(d.year, d.month, d.day, 16, 30, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fc(conn, model, day, h, pnl, pred=1.01, long_pnl=0.0, scored=True, skill=0.5):
    """One forecast issued on DAY0 + day, target h days later, with a scored trade of pnl (stake 10)."""
    issued, target = DAY0 + timedelta(days=day), DAY0 + timedelta(days=day + h)
    cur = conn.execute(
        "INSERT INTO forecasts (symbol, model, issued_at, horizon_bars, bar_size, target_ts, last_close, pred_close, "
        "q10, q90, p_up, direction) VALUES ('AAPL', ?, ?, ?, '1d', ?, 100, ?, 99, 103, 0.6, ?)",
        (model, _ts(issued), h, _ts(target), 100 * pred, "no_trade" if pred == 1.0 else "long"))
    if scored:
        actual = 0.01 * (1 + day % 5)  # naive's error; a model is closer by `skill` (naive: 0)
        conn.execute("INSERT INTO forecast_evals (forecast_id, evaluated_at, actual_return, abs_error, stake_gbp, "
                     "cost_bps, pnl_gbp, baseline_long_pnl_gbp, status) VALUES (?, ?, ?, ?, 10, 10, ?, ?, 'scored')",
                     (cur.lastrowid, _ts(target), actual, actual * (1 - skill), pnl, long_pnl))


def _db(tmp_path, days=120, h=1, good=0.5):
    """Naive earns nothing; 'strong' earns ``good`` a trade every day."""
    conn = db.connect(tmp_path / "stocks.db")
    with conn:
        for d in range(days):
            _fc(conn, "naive", d, h, 0.0, pred=1.0, skill=0.0)
            _fc(conn, "strong", d, h, good)
    return conn


def _rows(conn):
    return {r["issued_at"]: r for r in conn.execute("SELECT * FROM suggestions WHERE source='replay' ORDER BY issued_at")}


def test_no_champion_until_enough_trades_have_matured_then_the_strong_model(tmp_path):
    conn = _db(tmp_path)
    out = suggest.replay(conn)
    rows = list(_rows(conn).values())
    assert out["written"] == len(rows) == 120
    need = config.CHAMPION_STOCK_MIN_SAMPLE
    # a 1-day call issued on day d is scored at day d+1, so day d has d matured trades: champion from day `need`
    assert [r["model"] for r in rows[:need]] == ["naive"] * need
    assert {r["reason_code"] for r in rows[:need]} == {"naive_fallback"}
    assert {r["model"] for r in rows[need:]} == {"strong"} and {r["reason_code"] for r in rows[need:]} == {"champion"}
    assert out["first_champion"]["AAPL"] == rows[need]["issued_at"]


def test_a_pick_never_uses_a_call_whose_target_is_after_that_day(tmp_path):
    """Maturity lag: with a 21-day hold the first champion day is the 30th call's day plus 21, not 30."""
    conn = _db(tmp_path, days=120, h=21)
    suggest.replay(conn)
    rows = list(_rows(conn).values())
    first = next(i for i, r in enumerate(rows) if r["reason_code"] == "champion")
    assert first == (config.CHAMPION_STOCK_MIN_SAMPLE - 1) + 21  # the 30th call (day 29) matures 21 days later


def test_future_losses_do_not_change_an_earlier_day(tmp_path):
    conn = _db(tmp_path)
    suggest.replay(conn)
    before = {k: v["model"] for k, v in _rows(conn).items()}
    with conn:  # make strong lose heavily from day 100 on
        conn.execute("UPDATE forecast_evals SET pnl_gbp = -5 WHERE forecast_id IN "
                     "(SELECT id FROM forecasts WHERE model='strong' AND issued_at >= ?)",
                     (_ts(DAY0 + timedelta(days=100)),))
    suggest.replay(conn)
    after = {k: v["model"] for k, v in _rows(conn).items()}
    cutoff = _ts(DAY0 + timedelta(days=101))
    assert {k: v for k, v in before.items() if k < cutoff} == {k: v for k, v in after.items() if k < cutoff}


def test_replay_is_repeatable_and_leaves_live_rows_alone(tmp_path):
    conn = _db(tmp_path)
    fid = conn.execute("SELECT id FROM forecasts WHERE model='naive' ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert suggest.record_live(conn, [fid]) == 1
    assert suggest.replay(conn)["written"] == suggest.replay(conn)["written"] == 120
    assert conn.execute("SELECT count(*) FROM suggestions WHERE source='replay'").fetchone()[0] == 120
    assert conn.execute("SELECT count(*) FROM suggestions WHERE source='live'").fetchone()[0] == 1
    assert suggest.record_live(conn, [fid]) == 0  # live rows are written once


def test_reason_is_stored_as_fields_and_a_sentence(tmp_path):
    conn = _db(tmp_path)
    suggest.replay(conn)
    last = list(_rows(conn).values())[-1]
    fields = json.loads(last["reason_json"])
    assert fields["model"] == "strong" and fields["champion_trades"] >= config.CHAMPION_STOCK_MIN_SAMPLE
    assert fields["champion_mean_gbp"] == 0.5 and fields["window_days"] == config.CHAMPION_STOCK_WINDOW_DAYS
    assert last["action"] == "buy" and last["reason_text"].startswith("Buy: strong expects +1.00%")
    first = list(_rows(conn).values())[0]
    assert first["action"] == "hold" and "No model has shown forecasting skill" in first["reason_text"]


def test_a_losing_model_leaves_naive_as_the_labelled_fallback(tmp_path):
    conn = _db(tmp_path, good=-0.5)
    suggest.replay(conn)
    assert {r["reason_code"] for r in _rows(conn).values()} == {"naive_fallback"}


def test_champion_that_made_no_forecast_that_day_falls_back_to_naive(tmp_path):
    conn = _db(tmp_path)
    with conn:  # strong abstains on the last day
        last = _ts(DAY0 + timedelta(days=119))
        conn.execute("DELETE FROM forecast_evals WHERE forecast_id IN (SELECT id FROM forecasts WHERE model='strong' "
                     "AND issued_at = ?)", (last,))
        conn.execute("DELETE FROM forecasts WHERE model='strong' AND issued_at = ?", (last,))
    suggest.replay(conn)
    row = list(_rows(conn).values())[-1]
    assert (row["model"], row["reason_code"]) == ("naive", "champion_abstained")
