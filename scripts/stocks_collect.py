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
    "tickers you list. Backup copies the stocks database. Prune trims the run history."
)
PARAMS = [
    {"name": "job", "label": "Job", "type": "choice", "options": ["fetch", "backup", "prune"],
     "default": "fetch", "required": True, "help": "What to run."},
    {"name": "symbols", "label": "Tickers (fetch only)", "type": "str", "default": "",
     "help": "Space-separated tickers from the watchlist, for example AAPL SAP. Empty means all."},
]


def main(params=None):
    from stocks.collector import cli, db

    params = params or {}
    job = params.get("job") or "fetch"
    argv = [job]
    symbols = (params.get("symbols") or "").split()
    if job == "fetch" and symbols:
        argv += ["--symbol", *symbols]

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
    except Exception:
        pass
    if code == 0:
        return True, f"stocks {job} ok", details
    return False, f"stocks {job} failed", details


if __name__ == "__main__":
    ok, message, details = main()
    print(message, details)
    sys.exit(0 if ok else 1)
