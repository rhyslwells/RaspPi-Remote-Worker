"""The forecast.py command line (backtest, run, status) and the dashboard queries that pick what to suggest
(champion, suggestions, verdict, trade_idea). Tiny throwaway databases with hand-set numbers."""

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest
from stocks import forecast
from stocks.collector import config, db
from stocks.dashboard import decision, queries
from stocks.forecaster import ag, models
from stocks_synth import add_hourly

FMT = "%Y-%m-%dT%H:%M:%SZ"


def _weekdays(end: date, n: int) -> list[str]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return out[::-1]


@pytest.fixture
def stocks_db(tmp_path, monkeypatch):
    """An empty stocks.db in tmp_path that every module opens by default, with AutoGluon treated as absent."""
    path = tmp_path / "stocks.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(ag, "available", lambda: False)
    conn = db.connect(path)
    yield conn
    conn.close()


def _bars(conn, days: list[str], symbol: str = "AAPL") -> None:
    closes = 100 * np.exp(np.cumsum(np.random.default_rng(5).normal(0.0005, 0.01, len(days))))
    with conn:
        conn.executemany("INSERT INTO bars_1d (symbol, date, close) VALUES (?, ?, ?)",
                         [(symbol, d, c) for d, c in zip(days, closes.tolist(), strict=True)])


# --- forecast.py command line --------------------------------------------------------------------


def test_backtest_then_status_lists_every_model(stocks_db, capsys):
    days = _weekdays(date.today(), 320)
    _bars(stocks_db, days)
    add_hourly(stocks_db, days)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "15"]) == 0
    assert "backtest: issued" in capsys.readouterr().out
    assert forecast.main(["status"]) == 0
    out = capsys.readouterr().out
    for name in models.NAMES:
        assert name in out
    assert "MISSING" not in out and "BEHIND" not in out
    assert "last forecast_backtest:" in out and "ok" in out


def test_status_fails_when_an_expected_model_wrote_nothing(stocks_db, capsys):
    days = _weekdays(date.today(), 320)
    _bars(stocks_db, days)
    add_hourly(stocks_db, days)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "5"]) == 0
    with stocks_db:
        stocks_db.execute("DELETE FROM forecast_evals WHERE forecast_id IN (SELECT id FROM forecasts WHERE model='ridge_stock')")
        stocks_db.execute("DELETE FROM forecasts WHERE model='ridge_stock'")
    capsys.readouterr()
    assert forecast.main(["status"]) == 1
    assert "MISSING" in capsys.readouterr().out


def test_run_fails_and_is_recorded_when_every_ticker_is_stale(stocks_db):
    _bars(stocks_db, _weekdays(date.today() - timedelta(days=60), 120))  # newest bar two months old
    assert forecast.main(["run", "--symbol", "AAPL"]) == 1
    row = stocks_db.execute("SELECT success, error FROM collector_runs WHERE job='forecast_run'").fetchone()
    assert row["success"] == 0 and "stale" in row["error"]
    assert stocks_db.execute("SELECT count(*) FROM forecasts").fetchone()[0] == 0


def test_rebuild_copies_the_database_first(stocks_db, tmp_path):
    _bars(stocks_db, _weekdays(date.today(), 120))
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "5", "--rebuild"]) == 0
    assert len(list((tmp_path / "backups").glob("pre-rebuild-*.db"))) == 1


# --- dashboard queries: which model, which suggestion ----------------------------------------------


def _scored(conn, model: str, n: int, pnl: float, long_pnl: float, symbol: str = "AAPL", h: int = 5) -> None:
    """n scored daily trades for a model in the last few days, each with the given P&L (stake £10)."""
    now = datetime.now(timezone.utc)
    with conn:
        for i in range(n):
            issued = (now - timedelta(days=10, minutes=i)).strftime(FMT)
            target = (now - timedelta(days=3, minutes=i)).strftime(FMT)
            fid = conn.execute(
                "INSERT INTO forecasts (symbol, model, model_version, issued_at, horizon_bars, bar_size, target_ts, "
                "last_close, pred_close, q10, q90, p_up, direction) VALUES (?,?,?,?,?,'1d',?,100,101,98,104,0.6,'long')",
                (symbol, model, model + "-1", issued, h, target)).lastrowid
            conn.execute("INSERT INTO forecast_evals VALUES (?,?,101,0.01,0.01,1,0,1,10,10,?,?,'scored')",
                         (fid, target, pnl, long_pnl))


def test_champion_skips_baselines_thin_records_and_models_behind_always_long(stocks_db):
    _scored(stocks_db, "seasonal_naive", 120, 0.50, 0.01)  # best numbers, but a baseline
    _scored(stocks_db, "trend_21", 50, 0.40, 0.01)  # too few trades
    _scored(stocks_db, "ets", 120, 0.03, 0.05)  # profitable, but behind always-long
    _scored(stocks_db, "drift_60", 120, 0.05, 0.01)
    _scored(stocks_db, "momentum_20", 120, 0.045, 0.01)
    win = queries.champion("1d:5")
    assert win["model"] == "drift_60" and win["runner_up"] == "momentum_20"
    assert win["narrow"]  # 0.05 is under 0.045 * (1 + CHAMPION_MARGIN)


def test_no_champion_when_nobody_beats_always_long(stocks_db):
    _scored(stocks_db, "drift_60", 150, 0.02, 0.03)
    assert queries.champion("1d:5") is None
    assert queries.best_model("1d:5") is None


def test_model_for_a_stock_is_its_assignment_else_naive_and_never_the_pooled_winner(stocks_db):
    _scored(stocks_db, "drift_60", 120, 0.05, 0.01)  # pooled winner
    with stocks_db:
        stamp = datetime.now(timezone.utc).strftime(FMT)
        stocks_db.execute("INSERT INTO champions VALUES ('AAPL', '1d', 5, 'ets', ?, ?, 0.01, 40)", (stamp, stamp))
    assert queries.best_model("1d:5", "AAPL") == "ets"  # assigned beats pooled
    assert queries.best_model("1d:5", "MSFT") == "naive"  # no assignment: the labelled fallback
    assert queries.best_model("1d:5") == "drift_60"  # no stock: the pooled winner (Models page)
    assert queries.resolve_model(queries.AUTO_MODEL, "1d:5", "AAPL") == ("ets", True)
    assert queries.resolve_model(queries.AUTO_MODEL, None) == (None, True)
    assert queries.resolve_model("momentum_20", "1d:5", "AAPL") == ("momentum_20", False)


def _upcoming(conn, symbol: str, model: str, pred: float) -> None:
    """A not-yet-scored daily forecast whose target is tomorrow."""
    now = datetime.now(timezone.utc)
    with conn:
        conn.execute(
            "INSERT INTO forecasts (symbol, model, model_version, issued_at, horizon_bars, bar_size, target_ts, "
            "last_close, pred_close, q10, q90, p_up, direction) VALUES (?,?,?,?,5,'1d',?,100,?,95,105,0.6,?)",
            (symbol, model, model + "-1", now.strftime(FMT), (now + timedelta(days=1)).strftime(FMT), pred,
             "long" if pred > 100.15 else "short" if pred < 99.85 else "no_trade"))


def test_suggestions_use_each_stocks_assigned_model_and_list_the_rest(stocks_db):
    with stocks_db:
        for yahoo in ("AAPL", "MSFT", "NFLX"):
            stocks_db.execute("INSERT INTO symbols VALUES (?, ?, 'NASDAQ', 'USD', 'America/New_York')", (yahoo, yahoo))
        stamp = datetime.now(timezone.utc).strftime(FMT)
        for yahoo, model in (("AAPL", "drift_60"), ("NFLX", "ets")):
            stocks_db.execute("INSERT INTO champions VALUES (?, '1d', 5, ?, ?, ?, 0.01, 40)", (yahoo, model, stamp, stamp))
    _upcoming(stocks_db, "AAPL", "drift_60", 102.0)
    _upcoming(stocks_db, "AAPL", "momentum_20", 110.0)  # not AAPL's model: ignored
    _upcoming(stocks_db, "NFLX", "ets", 100.05)  # inside the threshold: no trade
    _upcoming(stocks_db, "MSFT", "drift_60", 103.0)  # MSFT has no model and there is no pooled winner
    _upcoming(stocks_db, "MSFT", "naive", 100.0)  # so naive's forecast is shown, labelled the fallback
    out = queries.suggestions(None, "1d:5")
    assert [(t["sym"]["ticker"], t["fc"]["model"]) for t in out["trades"]] == [("AAPL", "drift_60")]
    assert out["no_trade"] == ["MSFT", "NFLX"] and out["fallback"] == ["MSFT"]
    expected = config.STAKE_GBP * 0.02 - config.STAKE_GBP * config.COST_BPS / 10_000
    assert out["trades"][0]["expected"] == pytest.approx(expected)

    picked = queries.suggestions("drift_60", "1d:5")  # a model chosen by hand covers every stock it forecast
    assert sorted(t["sym"]["ticker"] for t in picked["trades"]) == ["AAPL", "MSFT"]


def test_notify_text_lists_each_hold_length_for_the_champion_model(stocks_db, monkeypatch):
    from stocks import digest

    with stocks_db:
        for yahoo in ("AAPL", "MSFT"):
            stocks_db.execute("INSERT INTO symbols VALUES (?, ?, 'NASDAQ', 'USD', 'America/New_York')", (yahoo, yahoo))
        stamp = datetime.now(timezone.utc).strftime(FMT)
        stocks_db.execute("INSERT INTO champions VALUES ('AAPL', '1d', 5, 'drift_60', ?, ?, 0.01, 40)", (stamp, stamp))
    _upcoming(stocks_db, "AAPL", "drift_60", 102.0)
    title, message, n = digest.build("AAPL")
    assert title == "AAPL suggestions" and n == 1
    assert "AAPL (drift_60)" in message and "5d: Buy +2.0%" in message and "1d: no forecast" in message
    assert "MSFT" not in message
    assert digest.build()[2] == 1
    with pytest.raises(ValueError):
        digest.build("NOPE")

    sent = []
    monkeypatch.setattr(forecast, "notify", lambda title, message, **kw: sent.append((title, message)) or (True, "HTTP 200"))
    assert forecast.main(["notify", "--symbol", "AAPL"]) == 0 and sent[0][0] == "AAPL suggestions"
    assert forecast.main(["notify", "--symbol", "NOPE"]) == 1 and len(sent) == 1


# --- pure helpers ------------------------------------------------------------------------------------


def test_trade_idea_for_a_short_uses_the_low_price_as_the_good_case():
    fc = {"direction": "short", "last_close": 100.0, "pred_close": 98.0, "q10": 95.0, "q90": 101.0, "p_up": 0.3}
    idea = decision.trade_idea(fc, stake=10)
    cost = 10 * config.COST_BPS / 10_000
    assert idea["action"] == "Sell short" and idea["p_win"] == pytest.approx(0.7)
    assert [c["price"] for c in idea["cases"]] == [95.0, 98.0, 101.0]
    assert idea["cases"][0]["pnl"] == pytest.approx(0.5 - cost)
    assert decision.trade_idea({**fc, "direction": "no_trade"}) is None


@pytest.mark.parametrize("n, mean, long_, label", [
    (10, 0.05, 0.01, "unproven"),
    (200, 0.05, 0.01, "backed by track record"),
    (200, 0.05, 0.08, "no better than always-long"),
    (200, -0.02, 0.01, "track record not positive"),
])
def test_verdict_only_backs_a_trade_with_enough_profitable_trades(n, mean, long_, label):
    fc = {"direction": "long", "pred_close": 102.0, "last_close": 100.0}
    v = decision.verdict(fc, {"n_trades": n, "mean_pnl": mean, "mean_long": long_}, min_sample=100)
    assert label in v["label"]
    assert (v["colour"] == "success") == (label == "backed by track record")


def test_verdict_for_no_forecast_and_no_trade():
    assert decision.verdict(None, {})["label"] == "No forecast yet"
    fc = {"direction": "no_trade", "pred_close": 100.05, "last_close": 100.0}
    assert decision.verdict(fc, {"n_trades": 0, "mean_pnl": None, "mean_long": None})["label"] == "No trade"


# --- pi_sync dependencies (broken in 0.22.0: it named an undefined constant) --------------------------


def test_pi_sync_dependencies_keeps_the_standard_extras_and_adds_autogluon(monkeypatch):
    import subprocess

    import git_pull_update
    import pi_sync

    calls = []
    monkeypatch.setattr(git_pull_update, "OPTIONAL_EXTRAS", {})  # as if AutoGluon is not installed
    monkeypatch.setattr(pi_sync, "_find_uv", lambda: "uv")
    monkeypatch.setattr(pi_sync, "_run", lambda args, timeout: calls.append((args, timeout))
                        or subprocess.CompletedProcess(args, 0, "", ""))
    ok, message, _ = pi_sync.dependencies()
    assert ok and message == "Dependencies synced (extras: stocks, notebooks)"
    assert calls[-1] == (["uv", "sync", "--locked", "--extra", "stocks", "--extra", "notebooks"], 600)
    ok, message, _ = pi_sync.dependencies(add=("autogluon",))
    assert ok and calls[-1][0][-2:] == ["--extra", "autogluon"] and calls[-1][1] > 600


def test_days_since_counts_whole_calendar_days_from_a_date_string():
    today = datetime.now(timezone.utc).date()
    assert queries.days_since(today.isoformat()) == 0
    assert queries.days_since((today - timedelta(days=3)).isoformat() + "T21:00:00Z") == 3


def test_pi_sync_grid_leftovers(tmp_path, monkeypatch):
    import pi_sync

    monkeypatch.setattr(pi_sync, "UNIT_DIR", tmp_path)
    assert pi_sync.remove_grid()[0] is True and "No grid units" in pi_sync.remove_grid()[1]
    (tmp_path / "grid-elexon.timer").write_text("")
    (tmp_path / "stocks-nightly.timer").write_text("")
    assert pi_sync._grid_units() == ["grid-elexon.timer"]


def test_wipe_needs_yes_and_clears_only_the_forecast_tables(stocks_db, capsys):
    days = _weekdays(date.today(), 320)
    _bars(stocks_db, days)
    add_hourly(stocks_db, days)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "10"]) == 0
    assert forecast.main(["wipe"]) == 1  # refused without --yes
    assert stocks_db.execute("SELECT count(*) FROM forecasts").fetchone()[0] > 0
    assert forecast.main(["wipe", "--yes"]) == 0
    for table in ("forecasts", "forecast_evals", "paper_trades", "champions", "champion_history"):
        assert stocks_db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
    assert stocks_db.execute("SELECT count(*) FROM bars_1d").fetchone()[0] == 320
    assert stocks_db.execute("SELECT count(*) FROM bars_1h").fetchone()[0] == 320 * 7


# --- stored suggestions: replay command and dashboard history ----------------------------------------


def test_replay_command_writes_suggestions_the_dashboard_reads(stocks_db, capsys):
    days = _weekdays(date.today(), 320)
    _bars(stocks_db, days)
    add_hourly(stocks_db, days)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "40"]) == 0
    assert forecast.main(["replay", "--symbol", "AAPL"]) == 0
    assert "replay: wrote" in capsys.readouterr().out
    rows = queries.recent_forecasts("AAPL", "naive", "1d:5", 100, auto=True)  # each day's suggested forecast
    assert rows and {r["action"] for r in rows} <= {"buy", "sell", "hold"}
    assert all(r["reason_text"] for r in rows) and rows == sorted(rows, key=lambda r: r["issued_at"], reverse=True)
    one = queries.recent_forecasts("AAPL", "naive", "1d:5", 100)  # a chosen model: reason only where it was suggested
    assert one and {r["model"] for r in one} == {"naive"}
    assert queries.recent_forecasts("MSFT", "naive", "1d:5", auto=True) == []


def test_model_health_reports_trained_and_suggested_per_stock(stocks_db):
    assert queries.model_health() == {}
    with stocks_db:
        stocks_db.execute("INSERT INTO model_params VALUES ('ridge_stock', 'AAPL', 5, '2026-12-01T22:15:00Z', 200, '{}')")
        stocks_db.execute("INSERT INTO model_params VALUES ('ridge_pooled', 'ALL', 5, '2026-12-02T22:15:00Z', 900, '{}')")
        stocks_db.execute("INSERT INTO suggestions (symbol, horizon_bars, issued_at, source, model, action, reason_code, "
                          "reason_json, reason_text, created_at) VALUES ('AAPL', 5, '2026-12-01T21:00:00Z', 'live', "
                          "'naive', 'hold', 'naive_fallback', '{}', 'x', '2026-12-01T22:15:00Z')")
    assert queries.model_health() == {"AAPL": {"trained": "2026-12-01T22:15:00Z", "suggested": "2026-12-01T21:00:00Z"}}


def test_every_dashboard_page_and_the_app_import(stocks_db):
    """The page modules are not otherwise imported by the tests, so a typo in one would only show in a browser."""
    import importlib

    app_module = importlib.import_module("stocks.dashboard.app")
    assert app_module.app is not None or hasattr(app_module, "server")
    # Dash's template has a bare <html>; the dashboard sets the page language (WCAG 3.1.1). A Dash upgrade that
    # changes the template would make that replace match nothing.
    assert '<html lang="en">' in app_module.app.index_string


def test_suggestions_and_faq_pages_render_with_stored_reasons(stocks_db):
    import importlib

    importlib.import_module("stocks.dashboard.app")
    from stocks.dashboard.pages import faq, suggestions

    days = _weekdays(date.today(), 320)
    _bars(stocks_db, days)
    add_hourly(stocks_db, days)
    with stocks_db:
        stocks_db.execute("INSERT INTO symbols VALUES ('AAPL', 'AAPL', 'NASDAQ', 'USD', 'America/New_York')")
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "40"]) == 0
    assert forecast.main(["replay", "--symbol", "AAPL"]) == 0
    assert queries.latest_reasons("1d:5").get("AAPL")
    for h in queries.horizons():
        assert suggestions.body(h, 10, 0, None) is not None
    text = str(faq.layout())
    assert "ridge_stock" in text and text.index("The models") < text.index("Common terms")
    from stocks.dashboard.pages import decide

    assert "Why " in str(decide._history_table(queries.recent_forecasts("AAPL", "naive", "1d:5", 5, auto=True)))
