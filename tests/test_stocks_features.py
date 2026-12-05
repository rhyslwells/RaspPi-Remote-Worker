"""Hourly-bar features: realized volatility, late momentum, the 4-bar rule, local-date grouping, EWMA."""

import math

import numpy as np
import pandas as pd
import pytest

from stocks.forecaster import engine, features


def _hourly(sym, day, closes, start_utc=14):
    return [{"symbol": sym, "ts": f"{day}T{start_utc + k:02d}:30:00Z", "close": c} for k, c in enumerate(closes)]


def test_rv_and_late_momentum_by_hand():
    closes = [100.0, 101.0, 100.0, 102.0, 103.0]
    df = pd.DataFrame(_hourly("AAPL", "2026-11-02", closes))
    out = features.daily_features(df, "America/New_York")
    assert len(out) == 1
    row = out.iloc[0]
    logc = np.log(closes)
    assert row["rv"] == pytest.approx(float(np.sum(np.diff(logc) ** 2)))
    assert row["late_mom"] == pytest.approx(logc[-1] - logc[-3])  # last two hourly bars
    assert row["n_bars"] == 5 and row["date"] == "2026-11-02"


def test_fewer_than_four_bars_gives_nan():
    df = pd.DataFrame(_hourly("AAPL", "2026-11-02", [100, 101, 102]) + _hourly("AAPL", "2026-11-03", [1, 2, 3, 4]))
    out = features.daily_features(df, "America/New_York").set_index("date")
    assert math.isnan(out.loc["2026-11-02", "rv"]) and math.isnan(out.loc["2026-11-02", "late_mom"])
    assert out.loc["2026-11-02", "n_bars"] == 3
    assert math.isfinite(out.loc["2026-11-03", "rv"])


def test_days_group_by_exchange_local_date_and_overnight_gap_is_excluded():
    # Tokyo-style zone: 23:30 UTC and 00:30 UTC fall on different local dates only for some zones. Here
    # Sydney (UTC+11 in November): 21:30 UTC on the 1st is 08:30 on the 2nd local.
    ts = ["2026-11-01T21:30:00Z", "2026-11-01T22:30:00Z", "2026-11-01T23:30:00Z", "2026-11-02T00:30:00Z",
          "2026-11-02T13:30:00Z", "2026-11-02T14:30:00Z", "2026-11-02T15:30:00Z", "2026-11-02T16:30:00Z"]
    closes = [100, 101, 102, 103, 150, 151, 152, 153]  # a big jump overnight (between the two sessions)
    df = pd.DataFrame({"symbol": "X", "ts": ts, "close": closes})
    out = features.daily_features(df, {"X": "Australia/Sydney"}).set_index("date")
    # 21:30 to 00:30 UTC is 08:30 to 11:30 on 2 Nov; 13:30 to 16:30 UTC is 00:30 to 03:30 on 3 Nov.
    assert list(out.index) == ["2026-11-02", "2026-11-03"]
    assert out.loc["2026-11-02", "n_bars"] == 4
    assert out.loc["2026-11-02", "rv"] == pytest.approx(
        sum(math.log(b / a) ** 2 for a, b in zip(closes[:3], closes[1:4], strict=True)))
    assert out.loc["2026-11-03", "rv"] < 0.001  # the 103 -> 150 gap is not in either day


def test_empty_input():
    assert features.daily_features(pd.DataFrame(columns=["symbol", "ts", "close"]), "UTC").empty


def test_ewma_carries_over_missing_days():
    ew = features.ewma_rv([np.nan, 4.0, np.nan, 2.0])
    assert math.isnan(ew[0]) and ew[1] == 4.0 and ew[2] == 4.0
    assert ew[3] == pytest.approx(0.94 * 4.0 + 0.06 * 2.0)


def test_design_is_causal_and_nan_without_features():
    rng = np.random.default_rng(3)
    n = 80
    closes = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    rv = 1e-4 * rng.uniform(0.5, 1.5, n)
    late = rng.normal(0, 0.004, n)
    rv[40] = late[40] = np.nan
    X, scale, _ = features.design(closes, rv, late)
    assert X.shape == (n, len(features.FEATURE_NAMES))
    assert np.isnan(X[40]).all() and np.isnan(X[:21]).all() and np.isfinite(X[60]).all()
    closes2, rv2 = closes.copy(), rv.copy()
    closes2[61:] *= 2
    rv2[61:] *= 9
    X2, scale2, _ = features.design(closes2, rv2, late)
    assert np.allclose(X[:61], X2[:61], equal_nan=True) and np.allclose(scale[:61], scale2[:61], equal_nan=True)


def test_load_bars_joins_hourly_features_and_survives_a_pre_v7_database(tmp_path):
    from stocks.collector import db

    entry = {"yahoo": "AAPL", "ticker": "AAPL", "exchange": "NASDAQ", "currency": "USD", "tz": "America/New_York"}
    conn = db.connect(tmp_path / "f.db")
    conn.executemany("INSERT INTO bars_1d (symbol, date, close) VALUES ('AAPL', ?, ?)",
                     [("2026-11-02", 100.0), ("2026-11-03", 101.0)])
    with conn:
        conn.executemany("INSERT INTO bars_1h (symbol, ts, close) VALUES ('AAPL', ?, ?)",
                         [(r["ts"], r["close"]) for r in _hourly("AAPL", "2026-11-02", [100, 101, 100, 102])])
    bars = engine.load_bars(conn, entry)
    assert list(bars["date"]) == ["2026-11-02", "2026-11-03"]
    assert math.isfinite(bars.loc[0, "rv"]) and math.isnan(bars.loc[1, "rv"])
    conn.execute("DROP TABLE bars_1h")  # a database from before schema v7
    assert engine.load_bars(conn, entry)["rv"].isna().all()
