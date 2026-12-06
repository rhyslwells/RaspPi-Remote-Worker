"""Forecast vintages: the stored forecast paths (schema v9, written beside the forecasts), the scoring maths and
the Vintages page. Hand-set numbers on tiny throwaway databases."""

import importlib
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from stocks import forecast
from stocks.collector import config, db
from stocks.dashboard import queries, vintages
from stocks.forecaster import ag, engine, models
from stocks_synth import add_hourly


def _weekdays(end: date, n: int) -> list[str]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return out[::-1]


@pytest.fixture
def stocks_db(tmp_path, monkeypatch):
    path = tmp_path / "stocks.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(ag, "available", lambda: False)
    conn = db.connect(path)
    yield conn
    conn.close()


def _seed(conn, n=320, symbol="AAPL"):
    days = _weekdays(date.today(), n)
    closes = 100 * np.exp(np.cumsum(np.random.default_rng(5).normal(0.0005, 0.01, n)))
    with conn:
        conn.executemany("INSERT INTO bars_1d (symbol, date, close) VALUES (?, ?, ?)",
                         [(symbol, d, c) for d, c in zip(days, closes.tolist(), strict=True)])
    add_hourly(conn, days, symbol)
    return days


def _entry():
    return next(e for e in config.watchlist() if e["yahoo"] == "AAPL")


def _plain_bars(n=70):
    """Closes only (no hourly features): enough for the baselines, which need 61 closes."""
    days = _weekdays(date(2026, 11, 27), n)
    close = 100 + np.cumsum(np.random.default_rng(3).normal(0, 1, n))
    return pd.DataFrame({"date": days, "close": close})


# --- storage ---------------------------------------------------------------------------------------------


def test_v8_db_upgrades_to_v9_with_data_intact(tmp_path):
    path = tmp_path / "old.db"
    old = db.base.connect(path, db.MIGRATIONS[:8], "stocks.db", db.logger)
    with old:
        old.execute("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', '2026-11-02', 100)")
    assert old.execute("PRAGMA user_version").fetchone()[0] == 8
    old.close()
    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS) >= 9
    assert conn.execute("SELECT close FROM bars_1d").fetchone()[0] == 100
    assert conn.execute("SELECT count(*) FROM forecast_paths").fetchone()[0] == 0


def test_issue_writes_every_step_and_the_stored_horizons_agree(stocks_db):
    bars = _plain_bars()
    i = len(bars) - 1
    with stocks_db:
        stored = engine.issue(stocks_db, _entry(), bars, i, None, "live")
    rows = stocks_db.execute("SELECT * FROM forecast_paths WHERE model='naive' ORDER BY step").fetchall()
    assert [r["step"] for r in rows] == list(range(1, config.PATH_STEPS + 1))
    assert stored == len(config.DAILY_HORIZONS) * len(models.BASELINES)  # the forecasts table is unchanged
    last = float(bars["close"].iloc[i])
    assert all(r["pred_close"] == r["last_close"] == last and r["source"] == "live" for r in rows)
    assert rows[0]["target_date"] == engine.add_weekdays(bars["date"].iloc[i], 1)
    assert rows[0]["trained_at"] == rows[0]["issued_at"]  # a baseline has nothing to fit: trained the day it issued
    same = stocks_db.execute(
        "SELECT count(*) FROM forecasts f JOIN forecast_paths p ON p.symbol=f.symbol AND p.model=f.model "
        "AND p.issued_at=f.issued_at AND p.step=f.horizon_bars WHERE f.pred_close = p.pred_close "
        "AND substr(f.target_ts, 1, 10) = p.target_date").fetchone()[0]
    assert same == stocks_db.execute("SELECT count(*) FROM forecasts").fetchone()[0] > 0


def test_a_path_is_never_edited_except_live_replacing_backfill(stocks_db):
    bars = _plain_bars()
    i = len(bars) - 1
    with stocks_db:
        engine.insert_path(stocks_db, _entry(), bars, i, 1, "m", "v1", "T1", "backfill", 101.0, 99.0, 103.0)
        engine.insert_path(stocks_db, _entry(), bars, i, 1, "m", "v2", "T2", "backfill", 150.0, 99.0, 103.0)
        row = stocks_db.execute("SELECT * FROM forecast_paths").fetchone()
        assert (row["model_version"], row["pred_close"]) == ("v1", 101.0)  # a second backfill write changes nothing
        engine.insert_path(stocks_db, _entry(), bars, i, 1, "m", "v3", "T3", "live", 102.0, 99.0, 103.0)
        row = stocks_db.execute("SELECT * FROM forecast_paths").fetchone()
        assert (row["source"], row["model_version"], row["pred_close"]) == ("live", "v3", 102.0)
        engine.insert_path(stocks_db, _entry(), bars, i, 1, "m", "v4", "T4", "live", 999.0, 99.0, 103.0)
        engine.insert_path(stocks_db, _entry(), bars, i, 1, "m", "v5", "T5", "backfill", 888.0, 99.0, 103.0)
        row = stocks_db.execute("SELECT * FROM forecast_paths").fetchone()
        assert (row["source"], row["pred_close"]) == ("live", 102.0)  # live is final
    assert stocks_db.execute("SELECT count(*) FROM forecast_paths").fetchone()[0] == 1


def test_rebuild_clears_backfilled_paths_but_keeps_live_ones(stocks_db):
    bars = _plain_bars()
    with stocks_db:
        engine.issue(stocks_db, _entry(), bars, len(bars) - 2, None, "backfill")
        engine.issue(stocks_db, _entry(), bars, len(bars) - 1, None, "live")
        engine.rebuild_clear(stocks_db, ["AAPL"])
    left = stocks_db.execute("SELECT DISTINCT source FROM forecast_paths").fetchall()
    assert [r["source"] for r in left] == ["live"]


def test_live_run_marks_only_the_newest_close_live_and_records_the_fit_day(stocks_db):
    days = _seed(stocks_db)
    out = engine.run(stocks_db, [_entry()], 1, live=True)  # a new symbol: it starts at its newest close
    assert out["issued"] > 0
    sources = stocks_db.execute("SELECT DISTINCT source FROM forecast_paths").fetchall()
    assert [r["source"] for r in sources] == ["live"]
    ridge = stocks_db.execute("SELECT DISTINCT issued_at, trained_at FROM forecast_paths WHERE model='ridge_stock'").fetchall()
    assert len(ridge) == 1 and ridge[0]["trained_at"] == ridge[0]["issued_at"]  # a live run refits every night
    n_models = stocks_db.execute("SELECT count(DISTINCT model) FROM forecast_paths").fetchone()[0]
    assert n_models == len(models.NAMES)
    assert days  # the seed produced bars


def test_backtest_vintages_show_the_older_fit_day(stocks_db, capsys):
    _seed(stocks_db)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "30"]) == 0
    capsys.readouterr()
    rows = stocks_db.execute("SELECT DISTINCT issued_at, trained_at FROM forecast_paths WHERE model='ridge_stock' "
                             "ORDER BY issued_at").fetchall()
    assert len(rows) > 5 and all(r["trained_at"] <= r["issued_at"] for r in rows)
    assert len({r["trained_at"] for r in rows}) < len(rows)  # refit every REFIT_EVERY days: several days share a fit
    assert {r["source"] for r in stocks_db.execute("SELECT DISTINCT source FROM forecast_paths")} == {"backfill"}


# --- scoring maths ---------------------------------------------------------------------------------------


def _path(issued, last, preds, start=1, band=5.0):
    """One vintage: ``preds`` are the median for steps start.. ; target dates are consecutive dates d1, d2, ..."""
    rows = []
    for k, p in enumerate(preds):
        step = start + k
        rows.append({"issued_at": issued, "step": step, "target_date": f"d{int(issued[-1]) + step}",
                     "model_version": "v", "trained_at": issued, "source": "live", "last_close": last,
                     "pred_close": p, "q10": p - band, "q90": p + band})
    return rows


def test_score_and_summary_on_shared_dates_only():
    # Vintage "...1" issued at close 100 predicts d2..d5; vintage "...3" issued at close 110 predicts d4..d7.
    old = _path("T1", 100.0, [102.0, 104.0, 106.0, 108.0])
    new = _path("T3", 110.0, [111.0, 112.0, 113.0, 114.0])
    actual = {"d2": 101.0, "d3": 103.0, "d4": 105.0, "d5": 107.0}  # d6, d7 are still in the future
    scored = vintages.score(pd.DataFrame(old + new), actual)
    assert scored["scored"].sum() == 6  # old: d2-d5; new: d4, d5
    assert vintages.shared_dates(scored) == ["d4", "d5"]
    a, b = vintages.summary(scored, vintages.shared_dates(scored))
    assert (a["issued_at"], a["n"], b["n"]) == ("T1", 2, 2)
    assert a["mae"] == pytest.approx((abs(106 / 105 - 1) + abs(108 / 107 - 1)) / 2)
    assert b["mae"] == pytest.approx((abs(111 / 105 - 1) + abs(112 / 107 - 1)) / 2)
    assert a["naive_mae"] == pytest.approx((abs(100 / 105 - 1) + abs(100 / 107 - 1)) / 2)  # no change from its own close
    assert a["coverage"] == 1.0 and a["few"] and b["few"]  # both inside their +-5 band; 2 points is too few
    assert a["skill"] == pytest.approx(1 - a["mae"] / a["naive_mae"]) and a["skill"] > 0
    assert b["skill"] < 0  # 111 and 112 are further from 105 and 107 than no change from 110 is
    assert b["naive_mae"] == pytest.approx((abs(110 / 105 - 1) + abs(110 / 107 - 1)) / 2)


def test_verdict_refuses_small_samples_and_names_the_closer_vintage():
    base = {"issued_at": "2026-12-01T21:00:00Z", "mae": 0.02, "skill": 0.1, "few": False, "n": 8}
    newer = {**base, "issued_at": "2026-12-03T21:00:00Z", "mae": 0.01}
    assert "nothing can be scored" in vintages.verdict([{**base, "n": 0}, {**newer, "n": 0}])
    assert "too few" in vintages.verdict([{**base, "n": 3}, {**newer, "n": 3}])
    text = vintages.verdict([base, newer])
    assert "the newer vintage (2026-12-03)" in text and "50% less" in text and "lead time" in text
    assert "Pick two" in vintages.verdict([base])
    assert "too close to call" in vintages.verdict([base, {**newer, "mae": 0.0198}])  # 1% apart


def test_lead_errors_pivot_by_step():
    scored = vintages.score(pd.DataFrame(_path("T1", 100.0, [102.0, 104.0])), {"d2": 101.0, "d3": 104.0})
    lead = vintages.lead_errors(scored)
    assert list(lead.index) == [1, 2]
    assert lead.loc[1, "T1"] == pytest.approx(abs(102 / 101 - 1)) and lead.loc[2, "T1"] == 0.0


# --- queries and the page ---------------------------------------------------------------------------------


def test_queries_and_page_on_a_backtest(stocks_db, capsys):
    _seed(stocks_db)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "40"]) == 0
    capsys.readouterr()
    days = queries.vintage_days("AAPL", "ridge_stock")
    assert len(days) > 10 and days[0]["issued_at"] > days[1]["issued_at"]
    paths = queries.vintage_paths("AAPL", "ridge_stock", [days[5]["issued_at"], days[0]["issued_at"]])
    assert paths.groupby("issued_at").size().tolist() == [config.PATH_STEPS] * 2
    targets = queries.vintage_target_dates("AAPL", "ridge_stock")
    assert targets and all(t["n"] >= 2 for t in targets)
    assert len(queries.vintage_for_target("AAPL", "ridge_stock", targets[0]["target_date"])) == targets[0]["n"]
    assert queries.vintage_days("AAPL", "no_such_model") == []

    importlib.import_module("stocks.dashboard.app")
    from stocks.dashboard.pages import vintages as page
    options = page.choices("AAPL", "ridge_stock")
    older, newest = options[1], options[3]
    assert newest == days[0]["issued_at"] and older == days[1]["issued_at"] and options[5]  # a default target date
    older_far = days[25]["issued_at"]
    for view, args in (("compare", (older_far, days[20]["issued_at"], 7, options[5])),
                       ("compare", (older, newest, 7, options[5])), ("overlay", (older, newest, 5, options[5])),
                       ("target", (older, newest, 7, options[5]))):
        children, status = page.body("AAPL", "ridge_stock", view, *args, None)
        assert children is not None and isinstance(status, str) and status
    shown, status = page.body("AAPL", "ridge_stock", "compare", older_far, days[20]["issued_at"], 7, None, None)
    assert "shared days" in status  # 5 days apart: closed days exist for both, so a sentence about the sample size
    empty, _ = page.body("AAPL", "no_such_model", "compare", None, None, 7, None, None)
    assert "No stored vintages" in str(empty)


def test_page_body_with_no_paths_yet_says_so(stocks_db):
    with stocks_db:
        stocks_db.execute("INSERT INTO symbols VALUES ('AAPL', 'AAPL', 'NASDAQ', 'USD', 'America/New_York')")
    importlib.import_module("stocks.dashboard.app")
    from stocks.dashboard.pages import vintages as page
    empty, status = page.body("AAPL", "naive", "compare", None, None, 7, None, None)
    assert "No stored vintages" in str(empty) and status == "No vintages."
    assert page.layout() is not None and page.choices("AAPL", "naive")[1] is None
    # Each view greys out the boxes it does not use: (older, newer, last, target date).
    assert page.unused_choices("compare") == (False, False, True, True)
    assert page.unused_choices("overlay") == (True, True, False, True)
    assert page.unused_choices("target") == (True, True, True, False)
    assert "What the choices do" in str(page.layout())


def test_winner_auto_picks_the_assigned_model_then_whatever_has_vintages(stocks_db, capsys):
    _seed(stocks_db)
    assert forecast.main(["backtest", "--symbol", "AAPL", "--holdout-days", "20"]) == 0
    capsys.readouterr()
    with stocks_db:
        stocks_db.execute("DELETE FROM champions")
    importlib.import_module("stocks.dashboard.app")
    from stocks.dashboard.pages import vintages as page

    # No assigned model: the newest real (non-baseline) model with vintages is shown, and the page says so.
    pick = queries.vintage_auto("AAPL")
    assert pick["why"] == "available" and pick["model"] not in models.BASELINES
    shown, is_auto, line = page.resolve("AAPL", queries.AUTO_MODEL)
    assert (shown, is_auto) == (pick["model"], True) and "No assigned model" in line

    # An assigned model with vintages wins, at the hold nearest the default (2 days) when there are several.
    with stocks_db:
        for hold, model in ((21, "ridge_pooled"), (5, "ridge_stock")):
            stocks_db.execute("INSERT INTO champions VALUES ('AAPL', '1d', ?, ?, '2026-12-01T00:00:00Z', "
                              "'2026-12-01T00:00:00Z', 0.01, 40)", (hold, model))
    pick = queries.vintage_auto("AAPL")
    assert (pick["model"], pick["why"], pick["hold"]) == ("ridge_stock", "assigned", 5)
    shown, _, line = page.resolve("AAPL", queries.AUTO_MODEL)
    assert shown == "ridge_stock" and "assigned model for 1 week" in line
    # An assigned model with no stored vintages is skipped, not shown empty.
    with stocks_db:
        stocks_db.execute("UPDATE champions SET model='ag_direct' WHERE horizon_bars=5")
    assert queries.vintage_auto("AAPL")["model"] == "ridge_pooled"
    # A named model is used as chosen.
    assert page.resolve("AAPL", "naive") == ("naive", False, None)

    children, status = page.body("AAPL", queries.AUTO_MODEL, "compare", None, None, 7, None, None)
    assert "assigned model" in str(children) and status


def test_one_stored_vintage_is_drawn_not_refused(stocks_db):
    bars = _plain_bars()
    with stocks_db:
        stocks_db.execute("INSERT INTO symbols VALUES ('AAPL', 'AAPL', 'NASDAQ', 'USD', 'America/New_York')")
        stocks_db.executemany("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', ?, ?)",
                              [(d, float(c)) for d, c in zip(bars["date"], bars["close"], strict=True)])
        engine.issue(stocks_db, _entry(), bars, len(bars) - 1, None, "live")
    importlib.import_module("stocks.dashboard.app")
    from stocks.dashboard.pages import vintages as page
    options_a, older, options_b, newest, _, _ = page.choices("AAPL", queries.AUTO_MODEL)
    assert older == newest and len(options_a) == 1  # the one vintage is both defaults
    children, status = page.body("AAPL", queries.AUTO_MODEL, "compare", older, newest, 7, None, None)
    assert "Pick two vintages" in status and "Pick two different" not in str(children)
    # Naive is the only model with vintages, so it is the one shown rather than an empty page.
    assert queries.vintage_auto("AAPL") == {"model": "naive", "why": "available", "hold": None}
    # A model with none says which models do have them.
    empty, _ = page.body("AAPL", "ensemble", "compare", None, None, 7, None, None)
    assert "Models with vintages for this stock: naive" in str(empty)
