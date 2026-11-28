#!/usr/bin/env python3
"""
Stocks Collect Script
Runs one stocks collector job on demand from the web UI (the timers run it on a schedule).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

SECTION = "stocks"  # tab on the web page: general, pi, grid or stocks
DASHBOARD = "/status"  # page on the stocks dashboard that shows what this collected
TIMEOUT_S = 900
DESCRIPTION = (
    "Runs the stocks collector now, the same command the timers use. Fetch downloads the "
    "latest 5-minute and daily bars from Yahoo Finance for the watchlist, or only the "
    "tickers you list, and only asks for the bars missing since the newest one stored, so it brings a ticker "
    "up to date. "
    "Backfill is the one-off history load for a ticker (years of daily bars). Backup copies the stocks database. "
    "Prune trims the run history."
)
PARAMS = [
    {"name": "job", "label": "Job", "type": "choice", "options": ["fetch", "backfill", "backup", "prune"],
     "default": "fetch", "required": True, "help": "What to run."},
    {"name": "symbols", "label": "Tickers (fetch and backfill)", "type": "str", "default": "",
     "help": "Space-separated tickers from the watchlist, for example AAPL SAP. Empty means all (backfill needs them)."},
    {"name": "days", "label": "History (backfill only)", "type": "int", "default": 1500,
     "help": "How far back backfill loads; Yahoo returns about this many trading days."},
]


def main(params=None):
    from stocks.collector import cli, db

    params = params or {}
    job = params.get("job") or "fetch"
    argv = [job]
    symbols = (params.get("symbols") or "").split()
    if job in ("fetch", "backfill") and symbols:
        argv += ["--symbol", *symbols]
    if job == "backfill":
        if not symbols:
            return False, "stocks backfill failed", "Backfill needs at least one ticker, for example AAPL MSFT."
        try:
            argv += ["--days", str(int(params.get("days") or 1500))]
        except (TypeError, ValueError):
            return False, "stocks backfill failed", "History must be a whole number of days."

    try:
        code = cli.main(argv)
    except SystemExit as exc:  # argparse rejecting the arguments
        code = exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:  # a bad ticker name, for example
        return False, f"stocks {job} failed", f"{type(exc).__name__}: {exc}"

    # The run is recorded by the collector itself; read it back for the summary.
    details = ""
    try:
        conn = db.connect_ro()
        row = conn.execute(
            "SELECT rows_written, duration_s, error FROM collector_runs WHERE job=? "
            "ORDER BY id DESC LIMIT 1", (job,)
        ).fetchone()
        conn.close()
        if row:
            details = f"{row['rows_written']} rows in {row['duration_s']}s"
            if row["error"]:
                details += f"; {row['error']}"
    except Exception as e:  # noqa: BLE001 - the summary line is a nicety
        details = f"{details}\n(could not read the run summary: {type(e).__name__}: {e})".strip()
    if code == 0:
        return True, f"stocks {job} ok", details
    return False, f"stocks {job} failed", details


if __name__ == "__main__":
    ok, message, details = main()
    print(message, details)
    sys.exit(0 if ok else 1)
