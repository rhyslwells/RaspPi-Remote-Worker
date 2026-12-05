"""Forecast models: baselines, rules by hand, the ridge models (no look-ahead, abstention), the ensemble."""

import math

import numpy as np
import pandas as pd
import pytest

from stocks.forecaster import features, models

H = (1, 2, 5, 10, 21)


def _walk(n=400, seed=1):
    """A random-walk price series (synthetic, only to exercise the maths)."""
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.015, n)))


def _bars(n=400, seed=1, rv_missing=()):
    """A daily frame with date, close, rv, late_mom, as engine.load_bars produces."""
    closes = _walk(n, seed)
    rng = np.random.default_rng(seed + 100)
    rv = (0.012 ** 2) * rng.uniform(0.5, 1.5, n)
    late = rng.normal(0, 0.004, n)
    for k in rv_missing:
        rv[k] = late[k] = np.nan
    dates = pd.date_range("2025-01-01", periods=n, freq="B").strftime("%Y-%m-%d")
    return pd.DataFrame({"date": dates, "close": closes, "rv": rv, "late_mom": late})


def _book(bars_by_symbol, refit_every=21):
    book = models.RidgeBook(refit_every)
    for sym, b in bars_by_symbol.items():
        book.add(sym, b)
    return book


def test_baselines_answer_every_horizon_with_a_finite_number():
    out = models.forecast_all(_walk(), H)
    assert set(out) == set(models.BASELINES)
    for name, (preds, version) in out.items():
        assert version, name
        assert sorted(preds) == list(H), name
        assert all(math.isfinite(v) for v in preds.values()), name


@pytest.mark.parametrize("name", list(models.MODELS))
def test_no_look_ahead(name):
    """A forecast issued at day i is the same whether or not later closes exist."""
    closes = _walk()
    i = 300
    fn, _ = models.MODELS[name]
    early = fn(closes[: i + 1], H)
    closes_changed_after_i = closes.copy()
    closes_changed_after_i[i + 1:] *= 1.5  # later prices are different, which must not matter
    assert fn(closes_changed_after_i[: i + 1], H) == pytest.approx(early)


def test_rules_by_hand():
    closes = np.array([100.0] * 40 + [110.0])  # flat, then a jump on the last day
    assert models.naive(closes, 5) == 0.0
    assert models.seasonal_naive(closes, 1) == pytest.approx(100 / 110 - 1)  # back to last week's price
    assert models.seasonal_naive(closes, 5) == 0.0  # a whole week ahead is the same weekday: naive
    assert models.momentum_20(closes, 10) == pytest.approx(0.10 * 10 / 20)
    mean20 = (19 * 100 + 110) / 20
    assert models.mean_reversion_20(closes, 20) == pytest.approx(mean20 / 110 - 1)
    assert models.mean_reversion_20(closes, 40) == pytest.approx(mean20 / 110 - 1)  # capped at the full gap
    rising = 100 * np.exp(0.01 * np.arange(30))  # exactly 1% a day in log terms
    assert models.trend_21(rising, 5) == pytest.approx(math.exp(0.05) - 1)


def test_ridge_models_answer_every_horizon_and_the_ensemble_is_their_mean():
    book = _book({"A": _bars(seed=1), "B": _bars(seed=2)})
    i = 350
    ridge = book.predict("A", i, H)
    out = models.forecast_all(book.panel["A"]["closes"][: i + 1], H, ridge)
    assert set(out) == set(models.NAMES)
    for h in H:
        assert math.isfinite(out["ridge_stock"][0][h]) and math.isfinite(out["ridge_pooled"][0][h])
        assert out["ensemble"][0][h] == pytest.approx((out["ridge_stock"][0][h] + out["ridge_pooled"][0][h]) / 2)


@pytest.mark.parametrize("refit_every", [1, 21])
def test_ridge_forecast_ignores_everything_after_the_issue_day(refit_every):
    """A price (and hourly feature) spike after the issue day changes no forecast, own or pooled."""
    i = 300
    a, b = _bars(seed=1), _bars(seed=2)
    before = _book({"A": a, "B": b}, refit_every).predict("A", i, H)
    a2, b2 = a.copy(), b.copy()
    for frame in (a2, b2):
        frame.loc[i + 1:, "close"] *= 3.0
        frame.loc[i + 1:, "rv"] *= 50
        frame.loc[i + 1:, "late_mom"] += 0.05
    after = _book({"A": a2, "B": b2}, refit_every).predict("A", i, H)
    for name in models.RIDGE:
        assert after[name][0] == pytest.approx(before[name][0])
        assert before[name][0]  # it did forecast


def test_ridge_abstains_without_features_or_enough_history():
    bars = _bars(rv_missing=(350,))
    book = _book({"A": bars})
    assert book.predict("A", 350, H) == {}  # no hourly features that day
    assert book.predict("A", 351, H)["ridge_stock"][0]  # the next day is fine
    early = book.predict("A", 100, H)  # about 100 days of features: below MIN_ROWS
    assert all(not preds for preds, _ in early.values())
    out = models.forecast_all(bars["close"].to_numpy()[:101], H, early)
    assert "ensemble" not in out and "ridge_stock" not in out and "naive" in out


def test_ensemble_needs_both_ridges():
    ridge = {"ridge_stock": ({1: 0.01}, "v"), "ridge_pooled": ({}, "v")}
    assert "ensemble" not in models.forecast_all(_walk(), H, ridge)
    ridge["ridge_pooled"] = ({1: 0.03, 2: 0.0}, "v")
    out = models.forecast_all(_walk(), H, ridge)
    assert out["ensemble"][0] == {1: pytest.approx(0.02)}  # only the horizon both answered


def test_sigma_uses_the_ewma_and_falls_back_to_closes():
    closes = _walk()
    assert models.sigma(closes, 4, 0.0001) == pytest.approx(0.01 * 2)
    assert models.sigma(closes, 4, float("nan")) == pytest.approx(models.sigma(closes, 4))
    assert models.sigma(closes, 4) > 0


def test_ridge_fit_recovers_a_linear_signal():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(500, len(features.FEATURE_NAMES)))
    y = 0.5 * X[:, 3] + 0.1 * rng.normal(size=500) + 0.2
    fit = models.ridge_fit(X, y)
    assert models.ridge_predict(fit, X[0]) == pytest.approx(y[0], abs=0.4)
    assert fit["ym"] == pytest.approx(y.mean())
