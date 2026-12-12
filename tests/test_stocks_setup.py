"""
The one-command first-run setup (scripts/stocks/setup.py): the step order, the resume state and the
failure behaviour. The collector and forecaster entry points are replaced, so nothing here touches
the network or a real database.
"""

import json

import pytest
from stocks import forecast, setup
from stocks.collector import cli


class FakeEntries:
    """Stands in for cli.main and forecast.main, recording (step name, argv) for every call."""

    def __init__(self):
        self.calls = []
        self._fail = None
        self._raise = (None, None)
        self.current = None

    def fail_on(self, name):
        self._fail = name

    def raise_on(self, name, exc):
        self._raise = (name, exc)

    def step_order(self):
        """Step names in the order they ran, each once (live_run makes two calls)."""
        out = []
        for name, _ in self.calls:
            if name not in out:
                out.append(name)
        return out

    def __call__(self, argv):
        self.calls.append((self.current, list(argv)))
        if self._raise[0] == self.current:
            raise self._raise[1]
        return 1 if self._fail == self.current else 0


@pytest.fixture
def setup_env(tmp_path, monkeypatch):
    """State file, lock directory and database all inside tmp_path."""
    monkeypatch.setattr(setup.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(setup.config, "LOCK_DIR", tmp_path)
    monkeypatch.setattr(setup, "STATE_PATH", tmp_path / "stocks_setup.json")
    return tmp_path


@pytest.fixture
def fake_entries(monkeypatch):
    fake = FakeEntries()

    def tagged(step_name):
        def run(argv):
            fake.current = step_name
            return fake(argv)
        return run

    original = setup.run_step

    def run_step(step, args):
        monkeypatch.setattr(cli, "main", tagged(step.name))
        monkeypatch.setattr(forecast, "main", tagged(step.name))
        return original(step, args)

    monkeypatch.setattr(setup, "run_step", run_step)
    return fake


def test_all_runs_every_step_in_order(setup_env, fake_entries):
    assert setup.main(["--all"]) == 0
    assert fake_entries.step_order() == [s.name for s in setup.STEPS]


def test_a_finished_step_is_skipped_on_a_re_run(setup_env, fake_entries):
    setup.main(["--all"])
    fake_entries.calls.clear()
    assert setup.main(["--all"]) == 0
    assert fake_entries.calls == []


def test_a_failed_step_stops_the_run_and_is_not_recorded(setup_env, fake_entries):
    fake_entries.fail_on("backtest")
    assert setup.main(["--all"]) == 1
    state = setup.load_state(setup.STATE_PATH)
    assert "check" in state and "backtest" not in state and "replay" not in state


def test_a_re_run_restarts_at_the_failed_step(setup_env, fake_entries):
    fake_entries.fail_on("backtest")
    setup.main(["--all"])
    fake_entries.fail_on(None)
    fake_entries.calls.clear()
    assert setup.main(["--all"]) == 0
    assert fake_entries.step_order()[0] == "backtest"


def test_an_unreadable_state_file_is_treated_as_nothing_done(setup_env):
    setup.STATE_PATH.write_text("{not json", encoding="utf-8")
    assert setup.load_state(setup.STATE_PATH) == {}


def test_ag_backtest_is_best_effort(setup_env, fake_entries):
    fake_entries.fail_on("ag_backtest")
    assert setup.main(["--all"]) == 0
    assert "ag_backtest" not in setup.load_state(setup.STATE_PATH)


def test_an_unknown_ticker_stops_the_run_with_its_message(setup_env, fake_entries, capsys):
    fake_entries.raise_on("backfill_1d", ValueError("Not in the watchlist: NOPE"))
    assert setup.main(["--all", "--symbol", "NOPE"]) == 1
    assert "Not in the watchlist: NOPE" in capsys.readouterr().out


def test_a_second_run_exits_zero_while_one_holds_the_lock(setup_env, monkeypatch):
    def locked(*args, **kwargs):
        raise setup.base.Locked("stocks_setup.lock held (age 3s)")

    monkeypatch.setattr(setup.base, "JobLock", locked)
    assert setup.main(["--all"]) == 0


def test_backfill_steps_use_the_spec_depths(setup_env, fake_entries):
    setup.main(["--all"])
    argv = dict(fake_entries.calls)
    assert argv["backfill_1d"][argv["backfill_1d"].index("--days") + 1] == "1500"
    assert argv["backfill_1h"][argv["backfill_1h"].index("--days") + 1] == "700"
    assert argv["backtest"][argv["backtest"].index("--holdout-days") + 1] == "120"


def test_the_state_file_records_what_finished(setup_env, fake_entries):
    setup.main(["--all"])
    state = json.loads(setup.STATE_PATH.read_text(encoding="utf-8"))["steps"]
    assert set(state) == {s.name for s in setup.STEPS}
    assert all("finished_at" in rec and "duration_s" in rec for rec in state.values())
