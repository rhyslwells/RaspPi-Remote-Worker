"""
Command line for the stocks collector. Run through scripts/stocks/collect.py:

    python scripts/stocks/collect.py fetch                    # whole watchlist
    python scripts/stocks/collect.py fetch --symbol AAPL SAP  # pick tickers (ticker or Yahoo symbol)
    python scripts/stocks/collect.py fetch --dump AAPL        # print parsed bars, write nothing
    python scripts/stocks/collect.py backup                   # copy stocks.db to data/backups/
    python scripts/stocks/collect.py prune                    # trim collector_runs history

Exit code 0 on success, 1 if no ticker returned any data (so systemd marks the
unit failed). A single bad ticker is logged and skipped. Every run is recorded
in collector_runs.
"""

import argparse
import logging
import logging.handlers
import os
import sqlite3
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone

from stocks.collector import config, db, fetch

logger = logging.getLogger("stocks.collector")


class Locked(Exception):
    pass


class JobLock:
    """One run per job at a time. A lock older than LOCK_STALE_S is taken over."""

    def __init__(self, job: str):
        self.path = config.LOCK_DIR / f"stocks_{job}.lock"

    def __enter__(self):
        config.LOCK_DIR.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                age = time.time() - self.path.stat().st_mtime
                if age < config.LOCK_STALE_S:
                    raise Locked(f"{self.path.name} held (age {age:.0f}s)")
                logger.warning("Removing stale lock %s (age %.0fs)", self.path.name, age)
                self.path.unlink(missing_ok=True)
        raise Locked(f"could not take {self.path.name}")

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


def _setup_logging() -> None:
    root = logging.getLogger()
    if getattr(root, "_stocks_configured", False):
        return
    root._stocks_configured = True
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(
        config.LOG_DIR / "stocks_collector.log", maxBytes=1_000_000, backupCount=3
    )
    stream = logging.StreamHandler()
    root.setLevel(logging.INFO)
    for h in (file_handler, stream):
        h.setFormatter(fmt)
        root.addHandler(h)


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


def _run_fetch(conn, args) -> int:
    entries = select(args.symbol)
    symbols = [e["yahoo"] for e in entries]
    tz_by_symbol = {e["yahoo"]: e["tz"] for e in entries}

    bars_5m = fetch.get_bars(symbols, config.BAR_INTERVAL, config.FETCH_LOOKBACK_DAYS)
    bars_1d = fetch.get_bars(symbols, "1d", daily_lookback(conn, symbols))

    got_5m, got_1d = set(bars_5m["symbol"]), set(bars_1d["symbol"])
    for sym in symbols:
        if sym not in got_5m:
            logger.warning("%s: no 5m bars returned, skipped", sym)
        if sym not in got_1d:
            logger.warning("%s: no daily bars returned, skipped", sym)
    if not (got_5m or got_1d):
        raise RuntimeError("no ticker returned any data")

    with conn:
        db.upsert(conn, "symbols", [
            {k: e[k] for k in ("yahoo", "ticker", "exchange", "currency", "tz")} for e in entries
        ])
        written = db.upsert(conn, "bars_5m", fetch.rows_5m(bars_5m))
        written += db.upsert(conn, "bars_1d", fetch.rows_1d(bars_1d, tz_by_symbol))
    logger.info("fetch: %d/%d tickers with 5m bars, %d/%d with daily bars",
                len(got_5m), len(symbols), len(got_1d), len(symbols))
    return written


def _run_backfill(conn, args) -> int:
    """Daily bars only, going back --days calendar days, for the named tickers (one-off history load)."""
    entries = select(args.symbol)
    symbols = [e["yahoo"] for e in entries]
    bars = fetch.get_bars(symbols, "1d", args.days)
    if bars.empty:
        raise RuntimeError("no ticker returned any data")
    for sym in symbols:
        if sym not in set(bars["symbol"]):
            logger.warning("%s: no daily bars returned, skipped", sym)
    with conn:
        db.upsert(conn, "symbols", [{k: e[k] for k in ("yahoo", "ticker", "exchange", "currency", "tz")}
                                    for e in entries])
        return db.upsert(conn, "bars_1d", fetch.rows_1d(bars, {e["yahoo"]: e["tz"] for e in entries}))


def _dump(args) -> int:
    """Print what the parser produced for one ticker. Writes nothing."""
    entry = select([args.dump])[0]
    for interval, days in ((config.BAR_INTERVAL, 2), ("1d", 5)):
        df = fetch.get_bars([entry["yahoo"]], interval, days)
        print(f"\n{entry['yahoo']} {interval} ({entry['exchange']}, {entry['currency']}, "
              f"exchange tz {entry['tz']}): {len(df)} bars, stored as UTC")
        if df.empty:
            continue
        print(df.tail(12).to_string(index=False))
        if interval == "1d":
            rows = fetch.rows_1d(df, {entry["yahoo"]: entry["tz"]})
            print("daily keys:", [r["date"] for r in rows])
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
    backup_dir = db.DB_PATH.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"stocks-{datetime.now(timezone.utc):%Y%m%d}.db"
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    for old in sorted(backup_dir.glob("stocks-*.db"))[: -config.BACKUPS_KEPT]:
        old.unlink()
    logger.info("Backup written to %s", target)
    return 1


JOBS = {"fetch": _run_fetch, "backfill": _run_backfill, "prune": _run_prune, "backup": _run_backup}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stocks bar collector")
    sub = parser.add_subparsers(dest="job", required=True)
    p_fetch = sub.add_parser("fetch", help="download 5m and daily bars")
    p_fetch.add_argument("--symbol", nargs="+", help="only these tickers (ticker or Yahoo symbol)")
    p_fetch.add_argument("--dump", metavar="SYMBOL", help="print parsed bars for one ticker, write nothing")
    p_back = sub.add_parser("backfill", help="one-off: load years of daily bars for chosen tickers")
    p_back.add_argument("--symbol", nargs="+", required=True, help="tickers or Yahoo symbols")
    p_back.add_argument("--days", type=int, default=1500, help="how far back to load; Yahoo returns about this many trading days (default 1500)")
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
