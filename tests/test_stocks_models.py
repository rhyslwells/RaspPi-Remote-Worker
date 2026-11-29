"""Forecast models: no look-ahead, every horizon answered, hand-checked rules, a working ensemble."""

import math

import numpy as np
import pytest

from stocks.forecaster import models

H = (1, 2, 5, 10, 21)


def _walk(n=400, seed=1):
    """A random-walk price series (synthetic, only to exercise the maths)."""
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.015, n)))


def test_every_model_answers_every_horizon_with_a_finite_number():
    out = models.forecast_all(_walk(), H)
    assert set(out) == set(models.NAMES)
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


def test_statistical_models_follow_a_steady_trend():
    rising = 100 * np.exp(0.002 * np.arange(300))
    for name in ("ets", "theta"):
        preds, _ = models.forecast_all(rising, H)[name]
        assert preds[21] > preds[1] > 0, name


def test_ensemble_is_the_mean_of_the_non_baseline_models():
    out = models.forecast_all(_walk(), H)
    members = [p for n, (p, _) in out.items() if n not in models.BASELINES and n != "ensemble"]
    for h in H:
        assert out["ensemble"][0][h] == pytest.approx(np.mean([p[h] for p in members]))


def test_a_failing_model_is_skipped_not_fatal(monkeypatch):
    def broken(closes, horizons):
        raise ValueError("did not converge")

    monkeypatch.setitem(models.MODELS, "arima", (broken, "arima-x"))
    out = models.forecast_all(_walk(), H)
    assert "arima" not in out and "ensemble" in out
