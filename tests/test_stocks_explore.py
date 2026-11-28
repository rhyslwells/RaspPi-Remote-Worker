"""Statistics behind the stocks exploration notebooks (offline, numpy only)."""

import math
import sqlite3

import numpy as np

from stocks import explore


def _noise(n=2000, seed=1):
    return np.random.default_rng(seed).normal(0, 0.01, n)


def test_noise_has_no_autocorrelation_or_variance_ratio():
    r = _noise()
    assert np.all(np.abs(explore.autocorr(r, 10)) < 0.1)
    assert abs(explore.variance_ratio(r, 5) - 1) < 0.15


def test_trending_series_shows_positive_structure():
    rng = np.random.default_rng(2)
    r = np.zeros(2000)
    for i in range(1, 2000):  # each day leans towards the previous one
        r[i] = 0.5 * r[i - 1] + rng.normal(0, 0.01)
    assert explore.autocorr(r, 1)[0] > 0.4
    assert explore.variance_ratio(r, 5) > 1.5
    assert explore.past_future_corr(r, 1) > 0.4


def test_past_future_pairs_line_up():
    r = np.array([0.01, 0.02, -0.01, 0.03, 0.0, 0.01])
    past, future = explore.past_future(r, 2)
    assert len(past) == len(future) == len(r) - 2 * 2 + 1
    assert math.isclose(past[0], 0.03) and math.isclose(future[0], 0.02)  # r0+r1, then r2+r3


def test_shuffle_null_brackets_noise_and_flags_structure():
    r = _noise(800)
    corr = explore.past_future_corr(r, 5)
    null = explore.shuffle_null(r, lambda x: explore.past_future_corr(x, 5), n=100)
    assert explore.empirical_p(corr, null) > 0.05
    rng = np.random.default_rng(3)
    t = np.zeros(800)
    for i in range(1, 800):
        t[i] = 0.4 * t[i - 1] + rng.normal(0, 0.01)
    null_t = explore.shuffle_null(t, lambda x: explore.past_future_corr(x, 1), n=100)
    assert explore.empirical_p(explore.past_future_corr(t, 1), null_t) < 0.05


def test_required_trades_scales_with_edge_and_noise():
    base = explore.required_trades(20, 150)
    assert math.isclose(explore.required_trades(10, 150), base * 4)  # half the edge, 4x the trades
    assert math.isclose(explore.required_trades(20, 300), base * 4)  # double the noise, 4x the trades
    assert explore.required_trades(0, 150) == math.inf
    assert 300 < base < 500  # (2.49 * 150 / 20) ** 2 is about 349


def test_block_bootstrap_interval_covers_mean_and_widens_with_less_data():
    x = np.random.default_rng(4).normal(5, 20, 400)
    mean, lo, hi = explore.block_bootstrap_ci(x, block=5, n=500)
    assert lo < mean < hi
    _, lo_s, hi_s = explore.block_bootstrap_ci(x[:40], block=5, n=500)
    assert (hi_s - lo_s) > (hi - lo)
    assert all(math.isnan(v) for v in explore.block_bootstrap_ci(np.array([]), block=5))


def test_load_closes_skips_missing_and_orders_by_date():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE bars_1d (symbol TEXT, date TEXT, close REAL)")
    conn.executemany(
        "INSERT INTO bars_1d VALUES (?,?,?)",
        [("A", "2026-01-03", 3.0), ("A", "2026-01-01", 1.0), ("A", "2026-01-02", None), ("B", "2026-01-01", 9.0)],
    )
    dates, closes = explore.load_closes(conn, "A")
    assert dates == ["2026-01-01", "2026-01-03"]
    assert list(closes) == [1.0, 3.0]
