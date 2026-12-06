#!/usr/bin/env python3
"""
Daily forecaster and evaluator for the stocks dashboard.

    python scripts/stocks/forecast.py backtest --symbol AAPL MSFT SHEL.L [--holdout-days 400] [--rebuild]
    python scripts/stocks/forecast.py run      --symbol AAPL MSFT SHEL.L     # new closes since the last run, then score
    python scripts/stocks/forecast.py run                                    # the whole watchlist (what the nightly timer does)
    python scripts/stocks/forecast.py ag-backtest --symbol AAPL MSFT SHEL.L [--holdout-days 60] [--rebuild]
    python scripts/stocks/forecast.py ag-run                                 # the AutoGluon model (extra `autogluon`)
    python scripts/stocks/forecast.py replay [--symbol AAPL] [--window-days 600]   # rebuild the walk-forward suggestions
    python scripts/stocks/forecast.py wipe --yes                             # delete every forecast, score, ledger row and champion
    python scripts/stocks/forecast.py status                                 # is every model writing? (read-only)
    python scripts/stocks/forecast.py headline [--source replay|live]        # what following the suggestions earned (read-only)
    python scripts/stocks/forecast.py notify [--symbol AAPL]                 # phone notification of the champion models' suggestions

backtest issues forecasts on each of the last N trading days (each using only the closes up to its
own date) and scores those whose target day has a bar: the out-of-sample record. run does the same
for the closes since its last run and records the newest in the paper-trade ledger. The ridge models
use hourly bars as input; the forecasts stay daily. The ag- jobs do the same with the one AutoGluon model
(ag_direct), refitted walk-forward (forecaster/ag.py); without the extra they say so and exit 0. Reads and
writes stocks.db only.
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
from stocks.forecaster import ag, engine, headline, models, standing, suggest  # noqa: E402
from utils.notify import notify  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Stocks forecaster and evaluator")
    sub = p.add_subparsers(dest="job", required=True)
    for name, text in (("backtest", "issue on each of the last N trading days and score them"),
                       ("run", "issue on the closes since the last run and score what has matured"),
                       ("ag-backtest", "AutoGluon model: walk-forward over the last N trading days"),
                       ("ag-run", "AutoGluon model: issue on the closes since its last run")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--symbol", nargs="+", required=name.endswith("backtest"),
                       help="tickers or Yahoo symbols (must be in the watchlist); run without it covers the whole watchlist")
        s.add_argument("--rebuild", action="store_true", help="delete these models' rows for these symbols first")
        if name.endswith("backtest"):
            s.add_argument("--holdout-days", type=int, default=60 if name.startswith("ag") else 400,
                           help="trading days to issue over (default 400, AutoGluon 60)")
    w = sub.add_parser("wipe", help="delete all forecasts, scores, paper trades and champions (bars are kept)")
    w.add_argument("--yes", action="store_true", help="required: this cannot be undone")
    r = sub.add_parser("replay", help="rebuild the walk-forward suggestions (champion as it was on each past day)")
    r.add_argument("--symbol", nargs="+", help="tickers or Yahoo symbols; without it every stock with forecasts")
    r.add_argument("--window-days", type=int, default=config.CHAMPION_STOCK_WINDOW_DAYS,
                   help=f"days of matured trades the champion is picked from (default {config.CHAMPION_STOCK_WINDOW_DAYS})")
    sub.add_parser("status", help="is every model writing forecasts, scores and ledger rows? (read-only)")
    h = sub.add_parser("headline", help="what following the suggestions earned against cash and buy-and-hold (read-only)")
    h.add_argument("--source", choices=headline.SOURCES, default="replay",
                   help="replay: the walk-forward replay (default); live: the nightly run's own suggestions")
    h.add_argument("--symbol", nargs="+", help="tickers or Yahoo symbols; without it every stock")
    n = sub.add_parser("notify", help="send the champion models' latest suggestions to the phone (ntfy)")
    n.add_argument("--symbol", help="one ticker or Yahoo symbol; without it every stock")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.job == "status":
        return status()
    if args.job == "wipe":
        return wipe(args.yes)
    if args.job == "replay":
        return replay(args.symbol, args.window_days)
    if args.job == "notify":
        return notify_suggestions(args.symbol)
    if args.job == "headline":
        return show_headline(args.source, args.symbol)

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
            out["champions"] = standing.assign(conn)  # re-rank each stock's model on the new scores
            # after re-ranking, so the mark matches the suggestion; ag-run's forecasts are recorded by the run after it
            out["ledger"] = engine.record_paper_trades(conn, out.get("live_ids", []))
            out["suggested"] = suggest.record_live(conn, out.get("live_ids", []))
        except Exception as exc:  # recorded in collector_runs like the collector's jobs
            error = f"{type(exc).__name__}: {exc}"
            logging.error("forecast %s failed: %s", args.job, error)
        db.record_run(conn, "forecast_" + args.job.replace("-", "_"), started, time.monotonic() - t0, error is None,
                      out.get("issued", 0) + out.get("scored", 0), error)
    finally:
        conn.close()
    if error:
        _notify_job(args.job, False, error, out)
        return 1
    summary = (f"{args.job}: issued {out['issued']}, scored {out['scored']}, cleared {out['cleared']}"
               + f", model assignments changed {out['champions']['changed']} (now {out['champions']['assigned']})"
               + (f", paper trades recorded {out['ledger']}" if args.job == "run" else "")
               + (f", AutoGluon fits {out['fits']}" + (f" ({out['failed_fits']} failed)" if out["failed_fits"] else "")
                  if "fits" in out else "")
               + (f", too little history for {', '.join(out['short_history'])}" if out["short_history"] else "")
               + (f", STALE (not forecast): {', '.join(out['stale'])}" if out["stale"] else ""))
    print(summary)
    _notify_job(args.job, True, summary, out)
    return 0


_DONE_TITLES = {"run": "Forecast run finished", "backtest": "Backtest finished",
                "ag-run": "AutoGluon model trained", "ag-backtest": "AutoGluon backtest finished"}


def _notify_job(job: str, ok: bool, text: str, out: dict) -> None:
    """Tell the phone a job finished or failed (best effort: a failed notification changes nothing).
    ag-run is quiet when it fitted nothing (nothing new to train on)."""
    if ok and job == "ag-run" and not out.get("fits"):
        return
    title = _DONE_TITLES[job] if ok else f"Stocks {job} FAILED"
    notify(title, text, priority=3 if ok else 4, tags="chart_with_upwards_trend" if ok else "warning")


def notify_suggestions(symbol=None) -> int:
    """Send the assigned (champion) models' latest suggestions for one stock or all of them."""
    from stocks import digest

    try:
        title, message, _ = digest.build(symbol)
    except ValueError as exc:
        print(f"notify failed: {exc}")
        return 1
    sent, reason = notify(title, message, tags="moneybag")
    print(f"notify: {'sent' if sent else 'NOT sent'} ({reason})\n{message}")
    return 0 if sent else 1


def replay(symbols, window_days) -> int:
    """Rebuild the 'replay' suggestions: for each past issue day, the champion using only calls matured by then."""
    conn = db.connect()
    try:
        yahoo = [e["yahoo"] for e in select(symbols)] if symbols else None
        out = suggest.replay(conn, yahoo, window_days)
    finally:
        conn.close()
    firsts = ", ".join(f"{s} {d[:10]}" for s, d in sorted(out["first_champion"].items())) or "none yet"
    print(f"replay: wrote {out['written']} suggestions ({out['champion_days']} from a champion, "
          f"{out['fallback_days']} naive fallback); window {window_days} days; first champion day per stock: {firsts}")
    return 0


def show_headline(source, symbols) -> int:
    """Print the headline measure for the stored suggestions of one source. Read-only."""
    conn = db.connect_ro()
    try:
        yahoo = [e["yahoo"] for e in select(symbols)] if symbols else None
        print(headline.report(headline.measure(conn, source, yahoo), source))
    finally:
        conn.close()
    return 0


WIPE_TABLES = ("suggestions", "forecast_evals", "paper_trades", "champion_history", "champions", "forecast_paths",
               "forecasts")  # children first


def wipe(confirmed: bool) -> int:
    """Delete every row of the forecast tables, including the stored forecast paths (not the bars). No backup:
    for starting the record again while the models are in development."""
    if not confirmed:
        print("wipe: refused, pass --yes to delete all forecasts, scores, paper trades and champions")
        return 1
    conn = db.connect()
    try:
        with conn:
            for table in WIPE_TABLES:
                print(f"wipe: {table}: {conn.execute(f'DELETE FROM {table}').rowcount} rows deleted")
    finally:
        conn.close()
    return 0


def status() -> int:
    """Print one line per model (forecasts, newest issue, scored, hit rate, ledger rows) and the last run
    of each forecast job. Exit 1 if an expected model is missing or has stopped writing."""
    expected = [*models.NAMES, *(ag.NAMES if ag.available() else [])]
    conn = db.connect_ro()
    try:
        rows = engine.model_status(conn, expected)
        runs = conn.execute("SELECT job, started_at, success, error FROM collector_runs WHERE id IN "
                            "(SELECT max(id) FROM collector_runs WHERE job LIKE 'forecast_%' GROUP BY job) "
                            "ORDER BY job").fetchall()
        assigned = conn.execute("SELECT count(*) FROM champions WHERE bar_size = '1d'").fetchone()[0]
    finally:
        conn.close()
    print(f"{'model':<18}{'forecasts':>10}  {'newest issue':<12}{'scored':>8}{'hit %':>7}{'ledger':>8}  note")
    for r in rows:
        hit = f"{100 * r['hits'] / r['scored']:.0f}" if r["scored"] else "-"
        print(f"{r['model']:<18}{r['forecasts']:>10}  {(r['newest'] or '-')[:10]:<12}{r['scored']:>8}{hit:>7}"
              f"{r['ledger']:>8}  {r['note']}")
    if not ag.available():
        print("AutoGluon model not expected: the autogluon extra is not installed.")
    print(f"Stock and hold-length pairs with an assigned model: {assigned}")
    for r in runs:
        print(f"last {r['job']}: {r['started_at']} {'ok' if r['success'] else 'FAILED: ' + (r['error'] or '')}")
    return 1 if any(r["note"].startswith(("MISSING", "BEHIND")) for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
