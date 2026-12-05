"""
Command line for the stocks collector. Run through scripts/stocks/collect.py:

    python scripts/stocks/collect.py fetch                    # whole watchlist
    python scripts/stocks/collect.py fetch --symbol AAPL SAP  # pick tickers (ticker or Yahoo symbol)
    python scripts/stocks/collect.py fetch --dump AAPL        # print parsed bars, write nothing
    python scripts/stocks/collect.py check --symbol AAPL      # audit stored bars (read-only)
    python scripts/stocks/collect.py backup                   # copy stocks.db to data/backups/
    python scripts/stocks/collect.py prune                    # trim collector_runs history

Exit code 0 on success, 1 if no ticker returned any data (so systemd marks the
unit failed). A single bad ticker is logged and skipped. Every run is recorded
in collector_runs.
"""

import argparse
import logging
import logging.handlers
import time
import traceback
from datetime import datetime, timedelta, timezone

from stocks.collector import checks, config, db, fetch

from utils import collector_base as base

logger = logging.getLogger("stocks.collector")


Locked = base.Locked


def JobLock(job: str) -> base.JobLock:
    """One run per job at a time. A lock older than LOCK_STALE_S is taken over."""
    return base.JobLock(config.LOCK_DIR, f"stocks_{job}", config.LOCK_STALE_S, logger)


def _setup_logging() -> None:
    base.setup_logging(config.LOG_DIR, "stocks_collector.log", "_stocks_configured")


def select(names: list[str] | None) -> list[dict]:
    """Watchlist entries matching ``names`` (ticker or Yahoo symbol), or all of them."""
    entries = config.watchlist()
    if not names:
        return entries
    wanted = {n.upper() for n in names}
    chosen = [e for e in entries if e["ticker"] in wanted or e["yahoo"].upper() in wanted]
    unknown = wanted - {e["ticker"] for e in chosen} - {e["yahoo"].upper() for e in chosen}
    if unknown:
        raise ValueError(f"Not in the watchlist: {', '.join(sorted(unknown))}")
    return chosen


def daily_lookback(conn, symbols: list[str]) -> int:
    """
    Days of daily bars to ask Yahoo for: the usual short window, or longer when a ticker's newest
    stored bar is older than that (a stopped timer, a Pi that was off), so the gap fills itself.
    Tickers with no daily bars yet are ignored here: load their history once with ``backfill``.
    """
    marks = ",".join("?" * len(symbols))
    rows = conn.execute(f"SELECT max(date) FROM bars_1d WHERE symbol IN ({marks}) GROUP BY symbol", symbols).fetchall()
    newest = [datetime.fromisoformat(r[0]).date() for r in rows if r[0]]
    if not newest:
        return config.DAILY_LOOKBACK_DAYS
    gap = (datetime.now(timezone.utc).date() - min(newest)).days + 3  # a little overlap is harmless
    return min(max(config.DAILY_LOOKBACK_DAYS, gap), config.DAILY_BACKFILL_MAX_DAYS)


def hourly_lookback(conn, symbols: list[str]) -> int:
    """Days of hourly bars to ask Yahoo for, like ``daily_lookback`` but from the newest stored hourly bar
    and capped at what Yahoo offers. Tickers with no hourly bars yet are ignored: ``backfill`` loads them."""
    marks = ",".join("?" * len(symbols))
    rows = conn.execute(f"SELECT max(ts) FROM bars_1h WHERE symbol IN ({marks}) GROUP BY symbol", symbols).fetchall()
    newest = [datetime.fromisoformat(r[0].replace("Z", "+00:00")).date() for r in rows if r[0]]
    if not newest:
        return config.HOURLY_LOOKBACK_DAYS
    gap = (datetime.now(timezone.utc).date() - min(newest)).days + 3
    return min(max(config.HOURLY_LOOKBACK_DAYS, gap), config.HOURLY_BACKFILL_MAX_DAYS)


def _hourly_meta(entries: list[dict]) -> dict[str, tuple[str, float, float]]:
    return {e["yahoo"]: (e["tz"], *config.SESSIONS[e["exchange"]]) for e in entries}


def _fetch_hourly(conn, entries: list[dict], days: int) -> int:
    """Download and store hourly bars for these stocks. Raises when nothing comes back."""
    symbols = [e["yahoo"] for e in entries]
    df = fetch.get_bars(symbols, "1h", min(days, config.HOURLY_BACKFILL_MAX_DAYS))
    if df.empty:
        raise RuntimeError("no ticker returned any hourly data")
    got = set(df["symbol"])
    for sym in symbols:
        if sym not in got:
            logger.warning("%s: no hourly bars returned, skipped", sym)
    rows = fetch.rows_1h(df)
    for line in checks.summary(checks.check_hourly(rows, _hourly_meta(entries))):
        print("hourly data check:", line)
        logger.warning("hourly data check: %s", line)
    with conn:
        return db.upsert(conn, "bars_1h", rows)


def _audit(conn, rows: list[dict]) -> list[checks.Issue]:
    """Check incoming daily bars against what is stored: the bar before them (for jumps) and any overlap
    (restated closes). Reads only; reports and logs, never blocks the write."""
    if not rows:
        return []
    first = {}
    for r in rows:
        first[r["symbol"]] = min(first.get(r["symbol"], r["date"]), r["date"])
    stored, context = {}, []
    for sym, day in first.items():
        prev = conn.execute("SELECT * FROM bars_1d WHERE symbol=? AND date<? ORDER BY date DESC LIMIT 1",
                            (sym, day)).fetchone()
        if prev:
            context.append(dict(prev))
        for o in conn.execute("SELECT date, close FROM bars_1d WHERE symbol=? AND date>=?", (sym, day)):
            stored[(sym, o["date"])] = o["close"]
    issues = checks.check_restated(rows, stored)
    # Only report on the new bars; the stored bar before them is context for the first jump.
    issues += [i for i in checks.check_series(context + rows) if i.date >= first[i.symbol]]
    for line in checks.summary(issues):
        print("data check:", line)
        logger.warning("data check: %s", line)
    return issues


def _fetch_fx(conn, entries: list[dict], days: int) -> int:
    """Daily GBP exchange rates for the currencies of these stocks. Best effort: prices still work without
    them (the dashboard then shows the local price), so a failure is logged and never fails the run."""
    pairs = sorted({config.FX_PAIRS[e["currency"]] for e in entries if e["currency"] in config.FX_PAIRS})
    if not pairs:
        return 0
    try:
        df = fetch.get_bars(pairs, "1d", days)
        rows = [{"pair": r["symbol"], "date": r["date"], "close": r["close"]}
                for r in fetch.rows_1d(df, {}) if r["close"] is not None]
        with conn:
            return db.upsert(conn, "fx_1d", rows)
    except Exception as exc:  # noqa: BLE001 - FX is a nicety
        logger.warning("exchange rates not updated: %s", exc)
        return 0


def _run_fetch(conn, args) -> int:
    entries = select(args.symbol)
    symbols = [e["yahoo"] for e in entries]
    tz_by_symbol = {e["yahoo"]: e["tz"] for e in entries}

    # Daily bars only: the pipeline holds for days, so 5-minute bars are no longer fetched.
    lookback = daily_lookback(conn, symbols)
    bars_1d = fetch.get_bars(symbols, "1d", lookback)

    got_1d = set(bars_1d["symbol"])
    for sym in symbols:
        if sym not in got_1d:
            logger.warning("%s: no daily bars returned, skipped", sym)
    if not got_1d:
        raise RuntimeError("no ticker returned any data")

    rows = fetch.rows_1d(bars_1d, tz_by_symbol)
    _audit(conn, rows)
    with conn:
        db.upsert(conn, "symbols", [
            {k: e[k] for k in ("yahoo", "ticker", "exchange", "currency", "tz")} for e in entries
        ])
        written = db.upsert(conn, "bars_1d", rows)
    _fetch_fx(conn, entries, lookback)
    logger.info("fetch: %d/%d tickers with daily bars", len(got_1d), len(symbols))
    # Hourly bars feed the models only. Best effort: without them the baselines still forecast, so a
    # Yahoo hiccup here is logged and must not fail the run (and with it the nightly forecast).
    try:
        written += _fetch_hourly(conn, entries, hourly_lookback(conn, symbols))
    except Exception as exc:  # noqa: BLE001
        logger.warning("hourly bars not updated: %s", exc)
    return written


def _run_backfill(conn, args) -> int:
    """Bars going back --days calendar days, for the named tickers (one-off history load). Daily by
    default; --interval 1h loads hourly bars instead (Yahoo offers about 730 days of them)."""
    entries = select(args.symbol)
    if args.interval == "1h":
        with conn:
            db.upsert(conn, "symbols", [{k: e[k] for k in ("yahoo", "ticker", "exchange", "currency", "tz")}
                                        for e in entries])
        return _fetch_hourly(conn, entries, args.days)
    symbols = [e["yahoo"] for e in entries]
    bars = fetch.get_bars(symbols, "1d", args.days)
    if bars.empty:
        raise RuntimeError("no ticker returned any data")
    for sym in symbols:
        if sym not in set(bars["symbol"]):
            logger.warning("%s: no daily bars returned, skipped", sym)
    rows = fetch.rows_1d(bars, {e["yahoo"]: e["tz"] for e in entries})
    _audit(conn, rows)
    with conn:
        db.upsert(conn, "symbols", [{k: e[k] for k in ("yahoo", "ticker", "exchange", "currency", "tz")}
                                    for e in entries])
        written = db.upsert(conn, "bars_1d", rows)
    _fetch_fx(conn, entries, args.days)
    return written


def _dump(args) -> int:
    """Print what the parser produced for one ticker. Writes nothing."""
    entry = select([args.dump])[0]
    for interval, days in (("1d", 5), ("1h", 5)):
        df = fetch.get_bars([entry["yahoo"]], interval, days)
        print(f"\n{entry['yahoo']} {interval} ({entry['exchange']}, {entry['currency']}, "
              f"exchange tz {entry['tz']}): {len(df)} bars, stored as UTC")
        if df.empty:
            continue
        print(df.tail(12).to_string(index=False))
        if interval == "1d":
            rows = fetch.rows_1d(df, {entry["yahoo"]: entry["tz"]})
            print("daily keys:", [r["date"] for r in rows])
        else:
            rows = fetch.rows_1h(df)
            print("bars per local day:", checks.bars_per_day(rows, entry["tz"]))
    return 0


def _run_check(conn, args) -> int:
    """Audit the stored daily bars (read-only). Raises, so the run is recorded as failed, on a serious issue."""
    entries = select(args.symbol)
    serious = 0
    for e in entries:
        rows = [dict(r) for r in conn.execute("SELECT * FROM bars_1d WHERE symbol=? ORDER BY date", (e["yahoo"],))]
        if not rows:
            print(f"{e['yahoo']}: no daily bars stored")
            continue
        issues = checks.check_series(rows)
        serious += sum(i.serious for i in issues)
        print(f"{e['yahoo']}: {len(rows)} bars {rows[0]['date']} to {rows[-1]['date']}, "
              f"{len(issues)} issue(s)" + ("" if issues else ", clean"))
        for line in checks.summary(issues):
            print("  ", line)
        hourly = [dict(r) for r in conn.execute("SELECT * FROM bars_1h WHERE symbol=? ORDER BY ts", (e["yahoo"],))]
        if hourly:
            h_issues = checks.check_hourly(hourly, _hourly_meta([e]))
            serious += sum(i.serious for i in h_issues)
            per_day = checks.bars_per_day(hourly, e["tz"])
            counts = sorted(per_day.values())
            print(f"{e['yahoo']} hourly: {len(hourly)} bars over {len(per_day)} days "
                  f"(per day min {counts[0]}, median {counts[len(counts) // 2]}, max {counts[-1]}), "
                  f"{len(h_issues)} issue(s)")
            for line in checks.summary(h_issues):
                print("  ", line)
    if serious:
        raise RuntimeError(f"{serious} serious data issue(s); see the output above")
    return 0


def _run_prune(conn, args) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=config.RUN_HISTORY_DAYS)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    with conn:
        deleted = conn.execute("DELETE FROM collector_runs WHERE started_at < ?", (cutoff,)).rowcount
    logger.info("Pruned %d collector_runs rows older than %s", deleted, cutoff)
    return deleted


def _run_backup(conn, args) -> int:
    """Copy stocks.db with SQLite's online backup (safe while it is being written)."""
    target = db.backup(conn, "stocks", config.BACKUPS_KEPT, f"{datetime.now(timezone.utc):%Y%m%d}")
    logger.info("Backup written to %s", target)
    return 1


JOBS = {"fetch": _run_fetch, "backfill": _run_backfill, "prune": _run_prune, "backup": _run_backup,
        "check": _run_check}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stocks bar collector")
    sub = parser.add_subparsers(dest="job", required=True)
    p_fetch = sub.add_parser("fetch", help="download daily bars (only the ones missing since the newest stored)")
    p_fetch.add_argument("--symbol", nargs="+", help="only these tickers (ticker or Yahoo symbol)")
    p_fetch.add_argument("--dump", metavar="SYMBOL", help="print parsed bars for one ticker, write nothing")
    p_back = sub.add_parser("backfill", help="one-off: load years of daily bars for chosen tickers")
    p_back.add_argument("--symbol", nargs="+", required=True, help="tickers or Yahoo symbols")
    p_back.add_argument("--days", type=int, default=1500, help="how far back to load; Yahoo returns about this many trading days (default 1500; hourly is capped at 700)")
    p_back.add_argument("--interval", choices=("1d", "1h"), default="1d", help="bar size to load (default 1d)")
    p_check = sub.add_parser("check", help="audit stored daily bars for splits, bad prices, gaps (read-only)")
    p_check.add_argument("--symbol", nargs="+", help="only these tickers (default: the whole watchlist)")
    sub.add_parser("backup", help="copy stocks.db to data/backups/")
    sub.add_parser("prune", help="trim collector_runs history")
    args = parser.parse_args(argv)

    _setup_logging()
    if args.job == "fetch" and args.dump:
        try:
            return _dump(args)
        except Exception as exc:
            logger.error("dump failed: %s", exc)
            return 1

    started = db.utc_now()
    t0 = time.monotonic()
    try:
        with JobLock(args.job):
            conn = db.connect()
            try:
                written, error = 0, None
                try:
                    written = JOBS[args.job](conn, args)
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    logger.error("Job %s failed: %s\n%s", args.job, error, traceback.format_exc())
                db.record_run(conn, args.job, started, time.monotonic() - t0,
                              error is None, written, error)
            finally:
                conn.close()
    except Locked as exc:
        logger.warning("Job %s skipped, already running: %s", args.job, exc)
        return 0
    if error:
        return 1
    logger.info("Job %s ok, %d rows in %.1fs", args.job, written, time.monotonic() - t0)
    return 0
