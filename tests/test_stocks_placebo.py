"""tools/stocks_placebo.py: a model moved in time keeps its calls but loses its skill. Synthetic bars, no network."""

import hashlib
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import stocks_placebo as pl  # noqa: E402
from stocks.collector import config, db  # noqa: E402
from stocks.forecaster import engine  # noqa: E402

DAYS = 300


def _source(path, oracle=True):
    """AAPL with a random-walk close for DAYS weekdays and three models on every day and hold: naive (no move),
    ``oracle`` (a forecaster that knows the close ``h`` days on, so it has all the skill there is) and ``noise``
    (a call unrelated to what follows). Scored the real way."""
    conn = db.connect(path)
    rng = np.random.default_rng(5)
    day, closes, dates = date(2025, 1, 1), [], []
    price = 100.0
    while len(dates) < DAYS:
        if day.weekday() < 5:
            price *= float(np.exp(rng.normal(0.0004, 0.012)))
            dates.append(day.isoformat())
            closes.append(price)
        day += timedelta(days=1)
    with conn:
        conn.executemany("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', ?, ?)", list(zip(dates, closes)))
    bars = engine.load_closes(conn, "AAPL")
    entry = next(e for e in config.watchlist() if e["yahoo"] == "AAPL")
    with conn:
        for i in range(30, DAYS):
            for h in config.DAILY_HORIZONS:
                c = closes[i]
                for model, move in (("naive", 0.0), ("noise", float(rng.normal(0, 0.01 * h**0.5))),
                                    *((("oracle", closes[i + h] / c - 1),) if oracle and i + h < DAYS else ())):
                    engine.insert_forecast(conn, entry, bars, i, h, model, "t", c * (1 + move), c * (1 + move - 0.02),
                                           c * (1 + move + 0.02), 0.5)
        engine.evaluate(conn, entry, bars)
    return conn, entry, bars


def test_shifted_keeps_the_days_and_moves_the_calls():
    calls = [(f"d{i}", i, -i, i + 1, 0.5) for i in range(5)]
    out = pl.shifted(calls, 2)
    assert [c[0] for c in out] == ["d0", "d1", "d2", "d3", "d4"]
    assert [c[1] for c in out] == [2, 3, 4, 0, 1]  # day t makes the call of day t + 2, wrapping round
    assert out[0][2:] == (-2, 3, 0.5)  # band and chance travel with the move
    assert sorted(c[1] for c in out) == [c[1] for c in calls]  # nothing made up, nothing lost


def test_a_shift_stays_a_full_hold_away_from_the_outcome():
    assert pl.pair_shift(100, 400, 21) == 100
    assert pl.pair_shift(500, 400, 21) == 100  # taken round the list
    assert pl.pair_shift(10, 400, 21) == 200  # within a hold of the start: the middle instead
    assert pl.pair_shift(395, 400, 21) == 200  # within a hold of the end
    assert pl.pair_shift(5, 20, 21) is None  # too short for any shift to clear the hold


def test_round_shifts_are_distinct_and_in_the_middle_half():
    shifts = pl.round_shifts(12, 400)
    assert len(set(shifts)) == 12 and min(shifts) >= 100 and max(shifts) <= 300
    assert pl.round_shifts(1, 400) == [200]


def test_placebo_has_the_models_own_calls_on_its_own_days_and_is_scored_the_real_way(tmp_path):
    conn, entry, bars = _source(tmp_path / "s.db")
    calls = pl.load_calls(conn, ["AAPL"], ["noise"])
    n = pl.write_placebos(conn, {"AAPL": entry}, {"AAPL": bars}, calls, 100)
    assert n == sum(len(v) for v in calls.values())
    for h in config.DAILY_HORIZONS:
        mine = conn.execute("SELECT issued_at, pred_close / last_close - 1 AS m, direction FROM forecasts "
                            "WHERE model = 'placebo_noise' AND horizon_bars = ? ORDER BY issued_at", (h,)).fetchall()
        real = conn.execute("SELECT issued_at, pred_close / last_close - 1 AS m, direction FROM forecasts "
                            "WHERE model = 'noise' AND horizon_bars = ? ORDER BY issued_at", (h,)).fetchall()
        assert [r["issued_at"] for r in mine] == [r["issued_at"] for r in real]  # same days
        assert np.allclose(sorted(r["m"] for r in mine), sorted(r["m"] for r in real))  # same moves, reordered
        k = pl.pair_shift(100, len(real), h)
        assert mine[0]["m"] == real[k]["m"]
        assert all(m["direction"] == ("long" if m["m"] > config.DIRECTION_THRESHOLD_BPS / 1e4 else
                                      "short" if m["m"] < -config.DIRECTION_THRESHOLD_BPS / 1e4 else "no_trade")
                   for m in mine)
    scored = conn.execute("SELECT count(*) FROM forecast_evals e JOIN forecasts f ON f.id = e.forecast_id "
                          "WHERE f.model = 'placebo_noise'").fetchone()[0]
    assert scored > 0


def test_the_oracle_is_crowned_for_real_but_its_placebo_is_not(tmp_path):
    conn, entry, _ = _source(tmp_path / "s.db")
    out = pl.experiment(conn, [entry], 3)
    real, rounds = out["real"], out["rounds"]
    assert out["tested"] == ["noise", "oracle"] and real["pairs"] == len(config.DAILY_HORIZONS)
    assert real["ever"] >= 4 and real["last"] >= 3  # knowing the future wins the title on most holds
    assert real["share"] > 0.5
    for r in rounds:  # the same calls moved in time know nothing: at most a pair lucky for a few days
        assert r["last"] == 0 and r["ever"] < real["ever"]
        assert r["share"] < 0.05


def test_a_tighter_champion_bar_crowns_no_more_and_the_bar_is_put_back(tmp_path):
    conn, entry, _ = _source(tmp_path / "s.db")
    bar = (config.CHAMPION_SKILL_P, config.CHAMPION_STOCK_MIN_SAMPLE)
    out = pl.experiment(conn, [entry], 2, [(0.10, 30), (1e-9, 30), (0.10, 1000)])
    assert (config.CHAMPION_SKILL_P, config.CHAMPION_STOCK_MIN_SAMPLE) == bar  # only changed while measuring
    loose, strict, many = out["sweep"]
    assert out["real"] is loose["real"] and out["rounds"] is loose["rounds"]  # the first bar is the report's
    assert all(len(item["rounds"]) == 2 for item in out["sweep"])
    assert strict["real"]["ever"] <= loose["real"]["ever"] and loose["real"]["ever"] >= 4
    assert many["real"]["ever"] == 0 and all(r["ever"] == 0 for r in many["rounds"])  # more trades than exist
    text = pl.sweep_report(out["sweep"])
    assert "Champion bar sweep" in text and "1e-09" in text and text.count("of 2") == 3


def test_main_sweeps_the_bar_when_given_several_and_does_not_when_not(tmp_path, capsys):
    src = tmp_path / "stocks.db"
    _source(src)[0].close()
    assert pl.main(["--source", str(src), "--rounds", "2", "--symbol", "AAPL", "--skill-p", "0.1", "0.01"]) == 0
    assert "Champion bar sweep" in capsys.readouterr().out
    assert pl.main(["--source", str(src), "--rounds", "2", "--symbol", "AAPL"]) == 0
    assert "Champion bar sweep" not in capsys.readouterr().out


def test_main_only_reads_the_source_and_prints_a_report(tmp_path, capsys):
    src = tmp_path / "stocks.db"
    conn, _, _ = _source(src)
    conn.close()
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    assert pl.main(["--source", str(src), "--rounds", "2", "--symbol", "AAPL"]) == 0
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before
    out = capsys.readouterr().out
    assert "Placebo run: 1 stocks, 5 stock and hold pairs, 2 models tested (noise, oracle), 2 rounds" in out
    assert "pairs holding a champion on the last day" in out and "21 days" in out


def test_refuses_what_it_cannot_do(tmp_path, capsys):
    assert pl.main(["--source", str(tmp_path / "none.db")]) == 1
    src = tmp_path / "stocks.db"
    _source(src)[0].close()
    assert pl.main(["--source", str(src), "--keep", str(src)]) == 1  # would write over the source
    empty = tmp_path / "empty.db"
    db.connect(empty).close()
    assert pl.main(["--source", str(empty)]) == 1
    out = capsys.readouterr().out
    assert "no database" in out and "exists or is the source" in out and "no stock with forecasts" in out
