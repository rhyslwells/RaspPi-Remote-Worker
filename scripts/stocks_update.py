#!/usr/bin/env python3
"""
Stocks Update Script
One tap: download the latest daily bars, then forecast from them (what the nightly timers do, in order).
"""

import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

SECTION = "stocks"  # tab on the web page: general, pi, grid or stocks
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
    from stocks import forecast
    from stocks.collector import cli

    symbols = ((params or {}).get("symbols") or "").split()
    sym_args = ["--symbol", *symbols] if symbols else []

    fetched = io.StringIO()
    try:
        with contextlib.redirect_stdout(fetched):
            fetch_code = cli.main(["fetch", *sym_args])
    except SystemExit as exc:  # argparse rejecting the arguments
        fetch_code = exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:  # a bad ticker name, for example
        return False, "stocks update failed at fetch", f"{type(exc).__name__}: {exc}"
    if fetch_code != 0:
        return False, "stocks update failed at fetch", "No ticker returned data; no forecast was made."

    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = forecast.main(["run", *sym_args])
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:
        return False, "stocks update failed at forecast", f"Fetch ok. {type(exc).__name__}: {exc}"
    checks = fetched.getvalue().strip()  # data-check lines from the fetch, if any
    fetch_note = "Fetch ok." + (f"\n{checks}\n" if checks else " ")
    details = out.getvalue().strip()
    if code != 0:
        return False, "stocks update failed at forecast", f"{fetch_note}{details or _last_error()}"
    return True, "stocks update ok", f"{fetch_note}{details}"


def _last_error() -> str:
    """The error the forecast run recorded in collector_runs (the CLI logs it but prints nothing)."""
    try:
        from stocks.collector import db

        conn = db.connect_ro()
        try:
            row = conn.execute("SELECT error FROM collector_runs WHERE job='forecast_run' "
                               "ORDER BY id DESC LIMIT 1").fetchone()
        finally:
            conn.close()
        return row["error"] if row and row["error"] else "see the run log"
    except Exception as e:  # noqa: BLE001 - keep the failure message
        return f"(could not read the run summary: {type(e).__name__}: {e})"


if __name__ == "__main__":
    ok, message, details = main()
    print(message, details)
    sys.exit(0 if ok else 1)
