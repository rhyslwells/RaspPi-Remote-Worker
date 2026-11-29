#!/usr/bin/env python3
"""
Stocks Forecast Script
Runs the stocks forecaster and evaluator on demand from the web UI (the nightly timer runs the same thing).
"""

import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

SECTION = "stocks"  # tab on the web page: general, pi, grid or stocks
DASHBOARD = "/"  # page on the stocks dashboard that shows the result (Suggestions)
TIMEOUT_S = 3600  # an AutoGluon backtest refits once a month of history
DESCRIPTION = (
    "Runs the stocks forecasting models on the daily bars already stored (fetch first with stocks_collect). "
    "Run issues new forecasts at the latest close for the tickers you list and scores any whose target "
    "day has arrived. Backtest replays the last N trading days as if the models had been running, "
    "which rebuilds the record the dashboard ranks them on. ag_run and ag_backtest do the same with the "
    "AutoGluon models (needs pi_sync install_autogluon; an AutoGluon backtest is slow, start with 60 days). "
    "status checks that every model is writing forecasts, scores and paper trades. "
    "It does not download anything."
)
PARAMS = [
    {"name": "job", "label": "Job", "type": "choice", "options": ["run", "backtest", "ag_run", "ag_backtest", "status"],
     "default": "run", "required": True,
     "help": "Run: forecast from the latest close and score what has matured. Backtest: replay history. "
             "Status: is every model writing forecasts, scores and ledger rows (tickers ignored)."},
    {"name": "symbols", "label": "Tickers", "type": "str", "default": "AAPL MSFT SHEL.L", "required": True,
     "help": "Space-separated tickers from the watchlist, with daily bars already stored."},
    {"name": "holdout_days", "label": "Trading days (backtest only)", "type": "int", "default": 120,
     "help": "How many recent trading days a backtest replays. Ignored by run."},
    {"name": "rebuild", "label": "Replace old rows (backtest only)", "type": "choice", "options": ["no", "yes"],
     "default": "no", "help": "Yes deletes this forecaster's earlier forecasts for these tickers first."},
]


def main(params=None):
    from stocks import forecast
    from stocks.collector import db

    params = params or {}
    job = params.get("job") or "run"
    if job not in ("run", "backtest", "ag_run", "ag_backtest", "status"):
        return False, "stocks forecast failed", f"Unknown job {job!r}; use run, backtest, ag_run, ag_backtest or status."
    symbols = (params.get("symbols") or "").split()
    if job != "status" and not symbols:
        return False, "stocks forecast failed", "Give at least one ticker, for example AAPL MSFT."
    argv = ["status"] if job == "status" else [job.replace("_", "-"), "--symbol", *symbols]
    if job.endswith("backtest"):
        try:
            days = int(params.get("holdout_days") or 120)
        except (TypeError, ValueError):
            return False, "stocks forecast failed", "Trading days must be a whole number."
        if not 1 <= days <= 1000:
            return False, "stocks forecast failed", "Trading days must be between 1 and 1000."
        argv += ["--holdout-days", str(days)]
        if params.get("rebuild") == "yes":
            argv.append("--rebuild")

    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = forecast.main(argv)
    except SystemExit as exc:  # argparse rejecting the arguments
        code = exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:
        return False, f"stocks forecast {job} failed", f"{type(exc).__name__}: {exc}"

    details = out.getvalue().strip()
    if code != 0 and job == "status":  # a model is missing or behind: the table says which
        return False, "stocks forecast status: a model is not writing", details
    if code != 0:  # the run records its own error; read it back for the summary
        try:
            conn = db.connect_ro()
            row = conn.execute("SELECT error FROM collector_runs WHERE job=? ORDER BY id DESC LIMIT 1",
                               ("forecast_" + job,)).fetchone()
            conn.close()
            if row and row["error"]:
                details = row["error"]
        except Exception as e:  # noqa: BLE001 - keep the original failure details
            details = f"{details}\n(could not read the run summary: {type(e).__name__}: {e})".strip()
        return False, f"stocks forecast {job} failed", details
    return True, f"stocks forecast {job} ok", details


if __name__ == "__main__":
    ok, message, details = main()
    print(message, details)
    sys.exit(0 if ok else 1)
