#!/usr/bin/env python3
"""
First-run setup for the stocks pipeline, as one resumable command.

    python scripts/stocks/setup.py --all            # the whole sequence, skipping what already finished
    python scripts/stocks/setup.py --list           # what the steps are and which are done
    python scripts/stocks/setup.py --only backtest  # one step
    python scripts/stocks/setup.py --from replay    # from one step onward
    python scripts/stocks/setup.py --all --force    # ignore the state file and redo everything

Run it from the repo root on the Pi, over SSH, under nohup or tmux so it outlives the connection:

    nohup .venv/bin/python3 scripts/stocks/setup.py --all > logs/setup.log 2>&1 &
    tail -f logs/setup.log

Each step is the collector or forecaster command you would otherwise type, in the order that works:
history first, then the record the models are ranked on, then one live run. A finished step is
recorded in data/stocks_setup.json, so re-running after a drop, a timeout or a reboot carries on
where it stopped instead of starting again. It takes the `stocks_setup` lock, so two runs cannot
overlap; it never installs a systemd unit and never needs sudo.
"""

import argparse
import json
import logging
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stocks import forecast, task_support  # noqa: E402
from stocks.collector import cli, config  # noqa: E402
from utils import collector_base as base  # noqa: E402

logger = logging.getLogger("stocks.setup")

STATE_PATH = config.DATA_DIR / "stocks_setup.json"
STATE_VERSION = 1

DAILY_DAYS = 1500       # about five years of daily bars
HOURLY_DAYS = 700       # all Yahoo serves of hourly bars
BACKTEST_DAYS = 120     # trading days of record for the models
AG_BACKTEST_DAYS = 60   # AutoGluon refits once a month of history, so fewer


@dataclass(frozen=True)
class Step:
    """One step of the sequence. ``calls`` is a list because live_run is two commands."""

    name: str
    label: str
    best_effort: bool
    calls: Callable[[argparse.Namespace], List[Tuple[Callable, List[str]]]]


def _symbols(args) -> List[str]:
    """The tickers to act on: the ones asked for, or the whole watchlist."""
    return list(args.symbol) if args.symbol else [e["ticker"] for e in config.watchlist()]


def _maybe_symbol(args) -> List[str]:
    """``--symbol A B`` when tickers were named, nothing when they were not (the job's own default)."""
    return ["--symbol", *args.symbol] if args.symbol else []


STEPS: Tuple[Step, ...] = (
    Step("backfill_1d", f"daily bars, {DAILY_DAYS} days", False,
         lambda a: [(cli.main, ["backfill", "--interval", "1d", "--days", str(DAILY_DAYS), *_maybe_symbol(a)])]),
    Step("backfill_1h", f"hourly bars, {HOURLY_DAYS} days (the model inputs)", False,
         lambda a: [(cli.main, ["backfill", "--interval", "1h", "--days", str(HOURLY_DAYS), *_maybe_symbol(a)])]),
    Step("check", "audit the stored bars for splits, bad prices and gaps", False,
         lambda a: [(cli.main, ["check", *_maybe_symbol(a)])]),
    Step("backtest", f"replay {BACKTEST_DAYS} trading days to give every model a record", False,
         lambda a: [(forecast.main, ["backtest", "--holdout-days", str(a.holdout_days), "--symbol", *_symbols(a)])]),
    Step("ag_backtest", f"the same for the AutoGluon model, {AG_BACKTEST_DAYS} days (skipped if absent)", True,
         lambda a: [(forecast.main, ["ag-backtest", "--holdout-days", str(AG_BACKTEST_DAYS),
                                     "--symbol", *_symbols(a)])]),
    Step("replay", "rebuild the past suggestions the stock pages show", False,
         lambda a: [(forecast.main, ["replay", *_maybe_symbol(a)])]),
    Step("status", "is every model writing forecasts, scores and ledger rows?", False,
         lambda a: [(forecast.main, ["status"])]),
    Step("live_run", "one live fetch and forecast, proving the nightly path", False,
         lambda a: [(cli.main, ["fetch", *_maybe_symbol(a)]),
                    (forecast.main, ["run", *_maybe_symbol(a)])]),
)


def load_state(path: Path) -> dict:
    """
    What has already finished: step name -> record. An empty dict when the file is missing, empty,
    unreadable or not the JSON this version writes, so a hand-edited file costs a redo, not a crash.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        steps = data.get("steps")
        return steps if isinstance(steps, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError) as exc:
        print(f"  (ignoring {Path(path).name}: {type(exc).__name__}: {exc}; treating every step as not done)")
        return {}


def record_step(path: Path, name: str, duration_s: float, note: str) -> None:
    """Add one finished step to the state file, keeping what is already there."""
    path = Path(path)
    state = {"version": STATE_VERSION, "steps": load_state(path)}
    state["steps"][name] = {
        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration_s": round(duration_s, 1),
        "note": note[-500:],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def run_step(step: Step, args: argparse.Namespace) -> Tuple[bool, str]:
    """
    Run one step's commands in order, stopping at the first that fails.

    Returns ``(ok, note)``. The note is the last line the command printed, or the error it raised,
    so the state file and the console say something useful without keeping whole outputs.
    """
    note = ""
    for entry, argv in step.calls(args):
        code, printed, error = task_support.run_cli(entry, argv)
        tail = [ln for ln in printed.splitlines() if ln.strip()]
        note = error or (tail[-1] if tail else "")
        if printed:
            print(printed)
        if error:
            print(f"  ! {error}")
            return False, note
        if code != 0:
            return False, note or f"exit code {code}"
    return True, note


def _plan(args, done: dict) -> List[Step]:
    """The steps this run should do, in order, after --only, --from and what is already finished."""
    steps = list(STEPS)
    if args.only:
        steps = [s for s in steps if s.name == args.only]
    elif getattr(args, "from_step", None):
        names = [s.name for s in steps]
        steps = steps[names.index(args.from_step):]
    if not args.force:
        steps = [s for s in steps if s.name not in done]
    return steps


def main(argv: List[str] | None = None) -> int:
    names = [s.name for s in STEPS]
    p = argparse.ArgumentParser(description="First-run setup for the stocks pipeline (resumable)")
    p.add_argument("--all", action="store_true", help="run every step that has not finished")
    p.add_argument("--only", choices=names, help="run one step")
    p.add_argument("--from", dest="from_step", choices=names, help="run from this step onward")
    p.add_argument("--symbol", nargs="+", help="tickers (default: the whole watchlist)")
    p.add_argument("--holdout-days", type=int, default=BACKTEST_DAYS,
                   help=f"trading days the backtest replays (default {BACKTEST_DAYS})")
    p.add_argument("--force", action="store_true", help="redo steps the state file says are finished")
    p.add_argument("--list", action="store_true", help="print the steps and which are done, run nothing")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    done = load_state(STATE_PATH)

    if args.list or not (args.all or args.only or args.from_step):
        print(f"Steps ({STATE_PATH}):")
        for i, s in enumerate(STEPS, 1):
            rec = done.get(s.name)
            mark = f"done {rec['finished_at']} in {rec['duration_s']}s" if rec else "not done"
            print(f"  {i}. {s.name:12} {s.label}\n     [{mark}]")
        if not args.list:
            print("\nNothing run. Give --all (the whole sequence), --only STEP or --from STEP.")
        return 0

    todo = _plan(args, done)
    skipped = [s.name for s in STEPS if s.name in done and not args.force]
    if skipped:
        print(f"Already done, skipping: {', '.join(skipped)} (--force redoes them)")
    if not todo:
        print("Every step has finished. Nothing to do.")
        return 0

    try:
        with base.JobLock(config.LOCK_DIR, "stocks_setup", config.LOCK_STALE_S, logger):
            started = time.monotonic()
            for i, step in enumerate(todo, 1):
                print(f"\n=== [{i}/{len(todo)}] {step.name}: {step.label}")
                t0 = time.monotonic()
                ok, note = run_step(step, args)
                took = time.monotonic() - t0
                if ok:
                    record_step(STATE_PATH, step.name, took, note)
                    print(f"=== {step.name} finished in {took:.0f}s")
                    continue
                if step.best_effort:
                    print(f"=== {step.name} skipped after {took:.0f}s (best effort): {note}")
                    continue
                print(f"=== {step.name} FAILED after {took:.0f}s: {note}")
                print("Nothing after it ran. Fix the cause, then run the same command again:")
                print("  python scripts/stocks/setup.py --all")
                return 1
            print(f"\nAll {len(todo)} steps finished in {time.monotonic() - started:.0f}s.")
            print("Next, by hand: install the timers (bash scripts/stocks/deploy/install_stocks.sh --yes),")
            print("then the dashboard (install_stocks_dashboard.sh) and `tailscale serve --https=8052`.")
    except base.Locked as exc:
        print(f"Another setup run holds the lock: {exc}. Nothing was done.")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
