"""The per-stock band (``forecaster/bands.py``): no look-ahead, honest coverage, and the fallback.

The band decides every q10/q90 the dashboard shows and every `p_up` beside a suggestion, so the tests
that matter here are the ones that would catch it quietly reading the future or quietly going narrow.
"""

import json
import math

import numpy as np
import pandas as pd
import pytest

from stocks.collector import config
from stocks.forecaster import bands, engine, models

H = (1, 2, 5, 10, 21)


def _bars(n=800, seed=3, vol=0.015, rv_missing=()):
    rng = np.random.default_rng(seed)
    closes = 100 * np.exp(np.cumsum(rng.normal(0.0003, vol, n)))
    rv = (vol**2) * rng.uniform(0.4, 1.8, n)
    late = rng.normal(0, 0.004, n)
    for k in rv_missing:
        rv[k] = late[k] = np.nan
    dates = pd.date_range("2022-01-03", periods=n, freq="B").strftime("%Y-%m-%d")
    return pd.DataFrame({"date": dates, "close": closes, "rv": rv, "late_mom": late})


def _book(n=800, seeds=(3, 4, 5)):
    book = bands.BandBook(models.REFIT_EVERY)
    for k, s in enumerate(seeds):
        book.add_bars(f"S{k}", _bars(n, seed=s))
    return book


# --- no look-ahead -------------------------------------------------------------------------------


@pytest.mark.parametrize("h", H)
def test_band_ignores_everything_after_the_issue_day(h):
    """The band on day i must not move when the future is replaced, including by a price spike. This is
    the test that a backtest's whole result rests on."""
    bars = _bars()
    i = 600
    book_a = bands.BandBook(models.REFIT_EVERY)
    book_a.add_bars("X", bars)
    before = book_a.band_at("X", h, i, 0.0)

    spiked = bars.copy()
    spiked.loc[i + 1:, "close"] = spiked.loc[i + 1:, "close"] * 3.0  # a violent future
    spiked.loc[i + 1:, "rv"] = 0.25
    book_b = bands.BandBook(models.REFIT_EVERY)
    book_b.add_bars("X", spiked)
    after = book_b.band_at("X", h, i, 0.0)

    assert before[0] == pytest.approx(after[0], rel=1e-12)
    assert before[1] == pytest.approx(after[1], rel=1e-12)


@pytest.mark.parametrize("h", H)
def test_har_fit_only_uses_closed_outcome_windows(h):
    """A HAR row needs its whole h-day outcome to have happened by the fit day, so a fit at ``upto``
    must use at most ``upto - h + 1`` rows."""
    bars = _bars()
    logc, rv, ewma = bands.inputs(bars)
    upto = 500
    fit = bands.har_fit(rv, ewma, h, upto)
    assert fit is not None
    assert fit["n"] <= upto - h + 1


def test_fit_row_never_looks_past_the_issue_day():
    book = bands.BandBook(21)
    for i in range(1, 500):
        assert book.fit_row(i) <= i


# --- the band is honest --------------------------------------------------------------------------


@pytest.mark.parametrize("h", H)
def test_band_brackets_the_median_and_has_positive_width(h):
    book = _book()
    lo, hi, half = book.band_at("S0", h, 600, 0.0)
    assert lo < 0 < hi
    assert half > 0
    assert math.isfinite(lo) and math.isfinite(hi)


@pytest.mark.parametrize("h", H)
def test_band_is_centred_on_whatever_median_it_is_given(h):
    """The band changes width and shape, never the call: shifting the median shifts both edges."""
    book = _book()
    lo0, hi0, _ = book.band_at("S0", h, 600, 0.0)
    lo1, hi1, _ = book.band_at("S0", h, 600, 0.05)
    assert lo1 > lo0 and hi1 > hi0


@pytest.mark.parametrize("h", H)
def test_band_covers_about_eighty_percent_of_outcomes(h):
    """The point of the band. A band that drifts narrow is worse than the one it replaced, however
    tight it looks, so this is the regression test that matters."""
    bars = _bars(n=900, seed=11)
    book = bands.BandBook(models.REFIT_EVERY)
    book.add_bars("X", bars)
    closes = bars["close"].to_numpy(dtype=float)
    inside = []
    for i in range(400, len(closes) - h):
        lo, hi, _ = book.band_at("X", h, i, 0.0)
        if not math.isfinite(lo):
            continue
        actual = closes[i + h] / closes[i] - 1
        inside.append(lo <= actual <= hi)
    assert len(inside) > 200
    assert 0.65 <= float(np.mean(inside)) <= 0.95, f"coverage {np.mean(inside):.2f} at h={h}"


def test_wider_band_for_a_more_volatile_stock():
    calm = bands.BandBook(models.REFIT_EVERY)
    calm.add_bars("C", _bars(seed=7, vol=0.008))
    wild = bands.BandBook(models.REFIT_EVERY)
    wild.add_bars("W", _bars(seed=7, vol=0.030))
    _, _, calm_half = calm.band_at("C", 21, 600, 0.0)
    _, _, wild_half = wild.band_at("W", 21, 600, 0.0)
    assert wild_half > calm_half


# --- shrinkage and clipping, the guards against a thin per-stock estimate -------------------------


def test_variance_ratio_is_shrunk_toward_the_pooled_value_when_evidence_is_thin():
    bars = _bars(n=300, seed=21)
    logc, _, _ = bands.inputs(bars)
    # 300 bars at h=21 is ~14 independent outcomes: the estimate should stay near the pooled target
    vr, n_indep = bands.variance_ratio(logc, 21, 299, pooled=1.0)
    assert n_indep < 20
    assert abs(vr - 1.0) < 0.35


def test_variance_ratio_is_clipped_to_a_plausible_range():
    rng = np.random.default_rng(0)
    trending = np.cumsum(np.full(400, 0.01)) + rng.normal(0, 1e-6, 400)  # a pure ramp: VR would explode
    vr, _ = bands.variance_ratio(trending, 21, 399, pooled=1.0)
    assert bands.VR_CLIP[0] <= vr <= bands.VR_CLIP[1]


def test_quantile_shape_falls_back_to_normal_without_enough_rows():
    assert bands.quantile_shape(np.array([0.1, -0.2, 0.3])) == (-bands.Z80, bands.Z80)


def test_quantile_shape_never_collapses_to_a_sliver():
    z = np.full(1000, 0.0)  # degenerate: every outcome identical
    lo, hi = bands.quantile_shape(z)
    assert lo <= -0.5 * bands.Z80 and hi >= 0.5 * bands.Z80


# --- the fallback and the plumbing ----------------------------------------------------------------


@pytest.mark.parametrize("h", H)
def test_band_of_falls_back_to_the_shared_band_without_a_book(h):
    """Every caller goes through ``engine.band_of``; without a book, or for a stock the book has never
    seen, it must give exactly the old shared volatility band rather than fail."""
    closes = _bars()["close"].to_numpy(dtype=float)
    sig = models.sigma(closes, h, float("nan"))
    lo, hi, half = engine.band_of(None, "X", h, 600, 0.0, sig)
    assert lo == pytest.approx(-engine.Z90 * sig)
    assert hi == pytest.approx(engine.Z90 * sig)
    assert half == pytest.approx(engine.Z90 * sig)

    book = _book()
    lo2, hi2, _ = engine.band_of(book, "NEVER_SEEN", h, 600, 0.0, sig)
    assert lo2 == pytest.approx(-engine.Z90 * sig)


def test_inputs_fill_missing_hourly_variance_with_squared_daily_returns():
    """Without this the band is undefined on the ~800 daily bars that predate the hourly history."""
    bars = _bars(n=300, rv_missing=range(150))
    _logc, rv, ewma = bands.inputs(bars)
    assert np.isfinite(rv[10:150]).all()
    assert np.isfinite(ewma[200])


def test_save_params_records_the_band_so_the_dashboard_can_date_it(tmp_path):
    """The band is fitted now, not assumed, so it belongs in model_params like any other fit. A live run
    is the only thing that reaches this, which is why it is tested here rather than through a backtest."""
    from stocks.collector import db

    conn = db.connect(tmp_path / "t.db")
    book = _book()
    for h in config.DAILY_HORIZONS:
        book.params("S0", h, 600)  # populates book.latest, as issuing a forecast does
    written = engine.save_params(conn, models.RidgeBook(), book)
    assert written == len(config.DAILY_HORIZONS)
    rows = conn.execute("SELECT symbol, horizon_bars, n_rows, params FROM model_params WHERE model='band'").fetchall()
    assert {r[1] for r in rows} == set(config.DAILY_HORIZONS)
    got = json.loads(rows[0][3])
    assert got["version"] == bands.VERSION
    assert "vr" in got and "z10" in got and "z90" in got
    conn.close()


def test_every_model_version_was_bumped_for_the_new_band():
    """Stored bands are never rewritten, so old and new rows must be distinguishable."""
    versions = {v for _, v in models.MODELS.values()} | set(models.RIDGE.values()) | {models.ENSEMBLE[1]}
    assert versions == {"naive-2", "snaive5-2", "ridge-stock-3", "ridge-pooled-3", "ens-3"}
