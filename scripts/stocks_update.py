#!/usr/bin/env python3
"""
Stocks Update Script
One tap: download the latest daily bars, then forecast from them (what the nightly timers do, in order).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

SECTION = "stocks"  # tab on the web page: general, pi or stocks
DASHBOARD = "/"  # page on the stocks dashboard that shows the result (Suggestions)
TIMEOUT_S = 1200
DESCRIPTION = (
    "Brings the stocks pipeline up to date in the right order: fetches the latest daily bars for the "
    "tickers you list, then issues the day's forecasts and scores what has matured. If the fetch fails "
    "no forecast is made, so a forecast never rests on old prices unnoticed. Use stocks_collect and "
    "stocks_forecast for the individual steps, backfills and backtests."
)
PARAMS = [
    {"name": "symbols", "label": "Tickers", "type": "str", "default": "AAPL MSFT SHEL.L",
     "help": "Space-separated tickers from the watchlist. Empty means the whole watchlist."},
]


def main(params=None):
    from stocks import forecast, task_support
    from stocks.collector import cli

    symbols = ((params or {}).get("symbols") or "").split()
    sym_args = ["--symbol", *symbols] if symbols else []

    fetch_code, checks, error = task_support.run_cli(cli.main, ["fetch", *sym_args])  # checks: data-check lines
    if error:  # a bad ticker name, for example
        return False, "stocks update failed at fetch", error
    if fetch_code != 0:
        return False, "stocks update failed at fetch", "No ticker returned data; no forecast was made."

    code, details, error = task_support.run_cli(forecast.main, ["run", *sym_args])
    if error:
        return False, "stocks update failed at forecast", f"Fetch ok. {error}"
    fetch_note = "Fetch ok." + (f"\n{checks}\n" if checks else " ")
    if code != 0:
        # The CLI logs its error but prints nothing; the run recorded it in collector_runs.
        row = task_support.last_run("forecast_run")
        reason = details or (row["error"] if row else None) or "see the run log"
        return False, "stocks update failed at forecast", f"{fetch_note}{reason}"
    return True, "stocks update ok", f"{fetch_note}{details}"


if __name__ == "__main__":
    ok, message, details = main()
    print(message, details)
    sys.exit(0 if ok else 1)
