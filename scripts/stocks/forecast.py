#!/usr/bin/env python3
"""
Daily forecaster and evaluator for the stocks dashboard.

    python scripts/stocks/forecast.py backtest --symbol AAPL MSFT SHEL.L [--holdout-days 120] [--rebuild]
    python scripts/stocks/forecast.py run      --symbol AAPL MSFT SHEL.L     # new closes since the last run, then score
    python scripts/stocks/forecast.py run                                    # the whole watchlist (what the nightly timer does)
    python scripts/stocks/forecast.py ag-backtest --symbol AAPL MSFT SHEL.L [--holdout-days 60] [--rebuild]
    python scripts/stocks/forecast.py ag-run                                 # AutoGluon models (extra `autogluon`)

backtest issues forecasts on each of the last N trading days (each using only the closes up to its
own date) and scores those whose target day has a bar: the out-of-sample record. run does the same
for the closes since its last run and records the newest in the paper-trade ledger. The ag- jobs do
the same with the AutoGluon models, refitted walk-forward (forecaster/ag.py); without the extra they
say so and exit 0. Reads and writes stocks.db only.
"""

import argparse
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stocks.collector import config, db  # noqa: E402
from stocks.collector.cli import select  # noqa: E402
from stocks.forecaster import ag, champions, engine  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Stocks forecaster and evaluator")
    sub = p.add_subparsers(dest="job", required=True)
    for name, text in (("backtest", "issue on each of the last N trading days and score them"),
                       ("run", "issue on the closes since the last run and score what has matured"),
                       ("ag-backtest", "AutoGluon models: walk-forward over the last N trading days"),
                       ("ag-run", "AutoGluon models: issue on the closes since their last run")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--symbol", nargs="+", required=name.endswith("backtest"),
                       help="tickers or Yahoo symbols (must be in the watchlist); run without it covers the whole watchlist")
        s.add_argument("--rebuild", action="store_true", help="delete these models' rows for these symbols first")
        if name.endswith("backtest"):
            s.add_argument("--holdout-days", type=int, default=60 if name.startswith("ag") else 120,
                           help="trading days to issue over (default 120, AutoGluon 60)")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.job.startswith("ag-") and not ag.available():
        print(f"{args.job}: skipped, AutoGluon is not installed (pi_sync action install_autogluon, "
              "or uv sync --extra autogluon)")
        return 0

    started, t0 = db.utc_now(), time.monotonic()
    conn = db.connect()
    try:
        out, error = {}, None
        try:
            if args.rebuild:  # a rebuild deletes rows, so keep a copy first; no copy, no delete
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                copy = db.backup(conn, "pre-rebuild", config.REBUILD_BACKUPS_KEPT, stamp)
                logging.info("backup before rebuild: %s", copy)
            entries = select(args.symbol)
            live = args.job.endswith("run")
            if args.job.startswith("ag-"):
                out = ag.run(conn, entries, getattr(args, "holdout_days", 1), live=live, rebuild=args.rebuild)
            else:
                out = engine.run(conn, entries, getattr(args, "holdout_days", 1), args.rebuild,
                                 max_age_days=config.STALE_BAR_DAYS if live else None, live=live)
            if out["stale"] and len(out["stale"]) == len(entries):  # nothing current to forecast: say so loudly
                raise RuntimeError("every ticker is stale, nothing forecast: " + ", ".join(out["stale"]))
            out["champions"] = champions.assign(conn)  # re-rank each stock's model on the new scores
            # after re-ranking, so the mark matches the suggestion; ag-run's forecasts are recorded by the run after it
            out["ledger"] = engine.record_paper_trades(conn, out.get("live_ids", []))
        except Exception as exc:  # recorded in collector_runs like the collector's jobs
            error = f"{type(exc).__name__}: {exc}"
            logging.error("forecast %s failed: %s", args.job, error)
        db.record_run(conn, "forecast_" + args.job.replace("-", "_"), started, time.monotonic() - t0, error is None,
                      out.get("issued", 0) + out.get("scored", 0), error)
    finally:
        conn.close()
    if error:
        return 1
    print(f"{args.job}: issued {out['issued']}, scored {out['scored']}, cleared {out['cleared']}"
          + f", model assignments changed {out['champions']['changed']} (now {out['champions']['assigned']})"
          + (f", paper trades recorded {out['ledger']}" if args.job == "run" else "")
          + (f", AutoGluon fits {out['fits']}" + (f" ({out['failed_fits']} failed)" if out["failed_fits"] else "")
             if "fits" in out else "")
          + (f", too little history for {', '.join(out['short_history'])}" if out["short_history"] else "")
          + (f", STALE (not forecast): {', '.join(out['stale'])}" if out["stale"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
