#!/usr/bin/env python3
"""
SQLite store for the stocks project (standard library only).

One file, <repo>/data/stocks.db (WAL). The collector writes; later jobs write
their own tables; the dashboard opens it read-only with ``connect_ro()``.
Timestamps are UTC ISO 8601 ("2026-11-12T14:30:00Z"), bar start. Prices are
stored raw as Yahoo returns them (.L tickers are in pence).

Schema changes: append a new entry to MIGRATIONS. The version is stored in
``PRAGMA user_version``. Never edit an entry that has already shipped.
"""

import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from stocks.collector.config import DB_PATH

logger = logging.getLogger(__name__)

MIGRATIONS = [
    # 1: bars and run history
    """
    CREATE TABLE symbols (
        yahoo    TEXT PRIMARY KEY,       -- symbol used in the bar tables, e.g. VOD.L
        ticker   TEXT NOT NULL,          -- as in the watchlist, e.g. VOD
        exchange TEXT NOT NULL,
        currency TEXT NOT NULL,          -- quote unit; GBp = pence
        tz       TEXT NOT NULL
    ) WITHOUT ROWID;

    CREATE TABLE bars_5m (
        symbol TEXT NOT NULL,
        ts     TEXT NOT NULL,            -- UTC ISO 8601, bar start
        open REAL, high REAL, low REAL, close REAL, volume REAL,
        PRIMARY KEY (symbol, ts)
    ) WITHOUT ROWID;

    CREATE TABLE bars_1d (
        symbol TEXT NOT NULL,
        date   TEXT NOT NULL,            -- exchange-local trading day
        open REAL, high REAL, low REAL, close REAL, volume REAL,
        PRIMARY KEY (symbol, date)
    ) WITHOUT ROWID;

    CREATE TABLE collector_runs (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        job         TEXT NOT NULL,
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        duration_s  REAL,
        success     INTEGER NOT NULL,
        rows_written INTEGER,
        error       TEXT
    );
    CREATE INDEX idx_runs_job_started ON collector_runs (job, started_at);
    """,
    # 2: forecasts (written by the forecaster, append-only) and their scores
    # (written by the evaluator). The dashboard reads both.
    """
    CREATE TABLE forecasts (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol        TEXT NOT NULL,
        model         TEXT NOT NULL,      -- 'naive', 'ag_ETS', ...
        model_version TEXT,               -- model name/version or saved path, for reproducibility
        issued_at     TEXT NOT NULL,      -- UTC; the model only saw bars <= this time
        horizon_bars  INTEGER NOT NULL,   -- e.g. 12 = 1 hour of 5m bars
        target_ts     TEXT NOT NULL,      -- real bar timestamp being predicted
        last_close    REAL NOT NULL,
        pred_close    REAL NOT NULL,      -- median forecast at target
        q10 REAL, q90 REAL,               -- quantile band
        p_up          REAL,               -- probability the price is higher
        direction     TEXT NOT NULL,      -- 'long' | 'short' | 'no_trade'
        run_id        INTEGER,            -- collector_runs.id of the run that wrote it
        UNIQUE (symbol, model, issued_at, horizon_bars)
    );
    CREATE INDEX idx_forecasts_lookup ON forecasts (symbol, model, horizon_bars, issued_at);

    CREATE TABLE forecast_evals (
        forecast_id   INTEGER PRIMARY KEY REFERENCES forecasts(id),
        evaluated_at  TEXT NOT NULL,
        actual_close  REAL,
        actual_return REAL,           -- (actual - last_close) / last_close
        pred_return   REAL,
        direction_hit INTEGER,        -- 1 or 0; NULL when no_trade
        abs_error     REAL,           -- |actual_return - pred_return|
        in_band       INTEGER,        -- actual within q10..q90
        stake_gbp     REAL NOT NULL,
        cost_bps      REAL NOT NULL,  -- cost assumption used for this row
        pnl_gbp       REAL,           -- net of cost
        baseline_long_pnl_gbp REAL,   -- always-long over the same window, net of cost
        status        TEXT NOT NULL   -- 'scored' | 'no_trade' | 'skipped_no_bar'
    );
    """,
    # 3: multi-day horizons. horizon_bars now counts bars of bar_size: '5m' (12 = 1 hour) or
    # '1d' (5 = a trading week). Existing rows are 5-minute. The old UNIQUE constraint on
    # (symbol, model, issued_at, horizon_bars) stays, so the daily horizons (1, 2, 5, 10, 21)
    # must not reuse a 5-minute horizon value (12) at the same issued_at.
    """
    ALTER TABLE forecasts ADD COLUMN bar_size TEXT NOT NULL DEFAULT '5m';
    CREATE INDEX idx_forecasts_barsize ON forecasts (bar_size, horizon_bars);
    """,
]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise RuntimeError(f"stocks.db is schema v{version}, code only knows v{len(MIGRATIONS)}")
    for number in range(version + 1, len(MIGRATIONS) + 1):
        logger.info("Migrating stocks.db to schema v%d", number)
        conn.executescript(
            f"BEGIN;\n{MIGRATIONS[number - 1]}\nPRAGMA user_version = {number};\nCOMMIT;"
        )


def connect(path: Optional[Path] = None) -> sqlite3.Connection:
    """Open (creating and migrating if needed) the writable database."""
    path = Path(path) if path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=10000")
    _migrate(conn)
    return conn


def connect_ro(path: Optional[Path] = None) -> sqlite3.Connection:
    """Open the database read-only (for the dashboard). The file must exist."""
    path = Path(path) if path else DB_PATH
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


def upsert(conn: sqlite3.Connection, table: str, rows: Iterable[dict]) -> int:
    """
    Insert rows, replacing the non-key columns of any existing row with the same
    primary key. Returns the number of rows submitted. Does not commit; wrap a
    job in ``with conn:``. Table and column names are checked against the schema.
    """
    rows = list(rows)
    if not rows:
        return 0
    known = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not known:
        raise ValueError(f"Unknown table: {table!r}")
    info = conn.execute(f"PRAGMA table_info({table})").fetchall()
    columns = [r["name"] for r in info]
    pk = [r["name"] for r in sorted(info, key=lambda r: r["pk"]) if r["pk"]]
    keys = list(rows[0].keys())
    unknown = [k for k in keys if k not in columns]
    if unknown:
        raise ValueError(f"{table} has no column(s) {unknown}")
    updates = [k for k in keys if k not in pk]
    sql = f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({', '.join('?' for _ in keys)})"
    if updates:
        sets = ", ".join(f"{k}=excluded.{k}" for k in updates)
        sql += f" ON CONFLICT ({', '.join(pk)}) DO UPDATE SET {sets}"
    else:
        sql += " ON CONFLICT DO NOTHING"
    conn.executemany(sql, [tuple(r[k] for k in keys) for r in rows])
    return len(rows)


def record_run(
    conn: sqlite3.Connection, job: str, started_at: str, duration_s: float,
    success: bool, rows_written: int = 0, error: Optional[str] = None,
) -> None:
    """Append a row to collector_runs and commit (call after the job's transaction)."""
    with conn:
        conn.execute(
            "INSERT INTO collector_runs "
            "(job, started_at, finished_at, duration_s, success, rows_written, error) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (job, started_at, utc_now(), round(duration_s, 2), int(success),
             rows_written, error[:500] if error else None),
        )


if __name__ == "__main__":
    c = connect()
    print(f"{DB_PATH} schema v{c.execute('PRAGMA user_version').fetchone()[0]}")
    c.close()
