"""Per-stock model assignment (scripts/stocks/forecaster/standing.py), on a throwaway database."""

from datetime import datetime, timedelta, timezone

from stocks.collector import db
from stocks.forecaster import standing

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
_next_id = [0]


def _conn(tmp_path):
    return db.connect(tmp_path / "stocks.db")


def _trades(conn, symbol, model, pnls, long_pnl=0.0, horizon=5, days_ago=10):
    """Insert scored daily trades (stake 10) whose target fell ``days_ago`` days before NOW."""
    with conn:
        for i, pnl in enumerate(pnls):
            _next_id[0] += 1
            target = (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
            issued = (NOW - timedelta(days=days_ago + 7, minutes=_next_id[0])).strftime("%Y-%m-%dT%H:%M:%SZ")
            cur = conn.execute(
                "INSERT INTO forecasts (symbol, model, issued_at, horizon_bars, target_ts, last_close, pred_close, "
                "direction, bar_size) VALUES (?, ?, ?, ?, ?, 100, 101, 'long', '1d')",
                (symbol, model, issued, horizon, target),
            )
            conn.execute(
                "INSERT INTO forecast_evals (forecast_id, evaluated_at, stake_gbp, cost_bps, pnl_gbp, "
                "baseline_long_pnl_gbp, status) VALUES (?, ?, 10, 10, ?, ?, 'scored')",
                (cur.lastrowid, target, pnl, long_pnl),
            )


def _held(conn, symbol="AAPL", horizon=5):
    r = conn.execute("SELECT model FROM champions WHERE symbol=? AND horizon_bars=?", (symbol, horizon)).fetchone()
    return r["model"] if r else None


def test_best_qualifying_model_is_assigned_and_logged(tmp_path):
    conn = _conn(tmp_path)
    _trades(conn, "AAPL", "naive", [0.01] * 40)
    _trades(conn, "AAPL", "momentum_20", [0.10] * 40)
    _trades(conn, "AAPL", "drift_60", [0.05] * 40)
    out = standing.assign(conn, NOW)
    assert _held(conn) == "momentum_20"
    assert out == {"changed": 1, "assigned": 1}
    hist = conn.execute("SELECT model, previous_model FROM champion_history").fetchall()
    assert [(h["model"], h["previous_model"]) for h in hist] == [("momentum_20", None)]


def test_too_few_trades_or_losing_after_costs_gets_nothing(tmp_path):
    conn = _conn(tmp_path)
    _trades(conn, "AAPL", "momentum_20", [0.10] * 5)                  # too few trades
    _trades(conn, "MSFT", "drift_60", [-0.05] * 40)                   # loses after costs
    assert standing.assign(conn, NOW) == {"changed": 0, "assigned": 0}


def test_profitable_model_that_does_not_beat_naive_or_always_long_gets_nothing(tmp_path):
    """No "least bad model": the suggestion is naive's, labelled as the fallback (forecaster/suggest.py)."""
    conn = _conn(tmp_path)
    _trades(conn, "MSFT", "naive", [0.10] * 40)
    _trades(conn, "MSFT", "drift_60", [0.05] * 40)                    # worse than naive
    _trades(conn, "V", "momentum_20", [0.05] * 40, long_pnl=0.20)     # worse than always-long
    assert standing.assign(conn, NOW) == {"changed": 0, "assigned": 0}
    # A model that does beat them is still picked over a better-paying one that does not.
    assert [n for n, _ in standing.qualifying({
        "naive": {"n": 40, "mean": 0.01, "long": 0.0},
        "a": {"n": 40, "mean": 0.20, "long": 0.30},
        "b": {"n": 40, "mean": 0.05, "long": 0.0}})] == ["b"]


def test_incumbent_keeps_title_unless_beaten_by_the_margin(tmp_path):
    conn = _conn(tmp_path)
    _trades(conn, "AAPL", "momentum_20", [0.10] * 40)
    standing.assign(conn, NOW)
    # A challenger only 10% better does not take over (margin is 20%)...
    _trades(conn, "AAPL", "drift_60", [0.11] * 40)
    assert standing.assign(conn, NOW)["changed"] == 0
    assert _held(conn) == "momentum_20"
    # ...one 50% better does, and the log records who it replaced.
    _trades(conn, "AAPL", "ets", [0.15] * 80)
    assert standing.assign(conn, NOW)["changed"] == 1
    assert _held(conn) == "ets"
    last = conn.execute("SELECT model, previous_model FROM champion_history ORDER BY id DESC").fetchone()
    assert (last["model"], last["previous_model"]) == ("ets", "momentum_20")


def test_title_is_vacated_when_nobody_qualifies_any_more(tmp_path):
    conn = _conn(tmp_path)
    _trades(conn, "AAPL", "momentum_20", [0.10] * 40, days_ago=10)
    standing.assign(conn, NOW)
    assert _held(conn) == "momentum_20"
    # Ten months later those trades have left the window and nothing newer exists.
    later = NOW + timedelta(days=300)
    assert standing.assign(conn, later)["changed"] == 1
    assert _held(conn) is None
    last = conn.execute("SELECT model, previous_model FROM champion_history ORDER BY id DESC").fetchone()
    assert (last["model"], last["previous_model"]) == (None, "momentum_20")


def test_old_trades_outside_the_window_are_ignored(tmp_path):
    conn = _conn(tmp_path)
    _trades(conn, "AAPL", "momentum_20", [0.10] * 40, days_ago=400)
    assert standing.assign(conn, NOW)["assigned"] == 0


def test_baselines_are_never_assigned():
    stats = {"seasonal_naive": {"n": 40, "mean": 0.50, "long": 0.0}, "drift_60": {"n": 40, "mean": 0.05, "long": 0.0}}
    assert [n for n, _ in standing.qualifying(stats)] == ["drift_60"]


# --- the pooled winner and the fallback order (pure, no database) ------------------------------------


def _row(model, n=150, mean=0.05, long_=0.01, naive=0.0):
    return {"model": model, "n_trades": n, "mean_pnl": mean, "mean_long": long_, "mean_naive": naive}


def test_pooled_winner_needs_a_real_model_with_enough_trades_ahead_of_the_baselines():
    rows = [_row("seasonal_naive", mean=0.5), _row("trend_21", n=10, mean=0.4), _row("ets", mean=0.03, long_=0.05),
            _row("drift_60", mean=0.05), _row("momentum_20", mean=0.045)]
    win = standing.pooled_winner(rows, 60)
    assert (win["model"], win["runner_up"], win["days"]) == ("drift_60", "momentum_20", 60)
    assert win["narrow"]  # 0.05 is under 0.045 * (1 + CHAMPION_MARGIN)
    assert standing.pooled_winner([_row("drift_60", mean=0.02, long_=0.03)], 60) is None
    assert standing.pooled_winner([], 60) is None


def test_pick_model_prefers_the_assignment_then_the_pooled_winner():
    pooled = {"model": "drift_60"}
    assert standing.pick_model({"model": "ets"}, pooled) == "ets"
    assert standing.pick_model(None, pooled) == "drift_60"
    assert standing.pick_model(None, None) is None


def test_assigned_is_empty_before_the_champions_table_exists(tmp_path):
    import sqlite3
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.row_factory = sqlite3.Row
    assert standing.assigned(conn, "1d", 5) == {}
