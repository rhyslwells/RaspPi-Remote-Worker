"""AutoGluon forecaster pieces that run without AutoGluon, and the opt-in extra being kept by syncs."""

import pandas as pd
import pytest

import git_pull_update
from stocks import forecast
from stocks.forecaster import ag


def test_business_days_fill_holidays_with_the_previous_close():
    bars = pd.DataFrame({"date": ["2026-12-23", "2026-12-24", "2026-12-28"], "close": [10.0, 11.0, 12.0]})
    out = ag.business_days(bars)
    assert out["timestamp"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-12-23", "2026-12-24", "2026-12-25", "2026-12-28"]  # Friday 25th added, the weekend not
    assert out["target"].tolist() == [10.0, 11.0, 11.0, 12.0]


def test_chance_of_a_rise_reads_the_band_as_normal():
    assert ag._p_up(100, 90, 110, 100) == pytest.approx(0.5)
    assert ag._p_up(110, 100, 120, 100) > 0.9  # the whole band is above the last close
    assert ag._p_up(100, 100, 100, 99) == 0.5  # no spread: no opinion


def test_ag_jobs_skip_cleanly_without_autogluon(monkeypatch, capsys):
    monkeypatch.setattr(ag, "available", lambda: False)
    assert forecast.main(["ag-run"]) == 0  # the nightly unit must carry on
    assert "not installed" in capsys.readouterr().out


def test_sync_keeps_an_installed_opt_in_extra(monkeypatch):
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    assert git_pull_update.sync_extras() == ("grid", "stocks", "notebooks", "autogluon")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    assert git_pull_update.sync_extras() == ("grid", "stocks", "notebooks")
    assert git_pull_update.sync_extras(add=("autogluon",))[-1] == "autogluon"
