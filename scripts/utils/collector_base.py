#!/usr/bin/env python3
"""
Code shared by the grid and stocks collectors (standard library only).

Both products keep their own schema, config, fetchers and dashboard; what is the same
lives here so a fix is made once:

- time: the UTC timestamp format stored in both databases, and helpers to parse it
- SQLite: connect (WAL, migrations), read-only connect, upsert, collector_runs rows
- JobLock: one run per job at a time, stale locks taken over
- setup_logging: rotating file log plus stderr

Each product passes in what differs (its migrations, paths, log file name).
"""

import logging
import logging.handlers
import os
import sqlite3
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

# Every timestamp column in grid.db and stocks.db uses this format (UTC, trailing Z).
UTC_FMT = "%Y-%m-%dT%H:%M:%SZ"


# --- time -------------------------------------------------------------------

def utc_now() -> str:
    """Current time as UTC ISO 8601 with a trailing Z, to the second."""
    return datetime.now(timezone.utc).strftime(UTC_FMT)


def parse_utc(ts: str) -> datetime:
    """A stored UTC string as an aware datetime."""
    return datetime.strptime(ts, UTC_FMT).replace(tzinfo=timezone.utc)


def to_local(ts_utc: str, tz: ZoneInfo) -> datetime:
    """A stored UTC string as a naive datetime in ``tz`` (what the charts plot)."""
    return parse_utc(ts_utc).astimezone(tz).replace(tzinfo=None)


def today_in(tz: ZoneInfo) -> date:
    return datetime.now(tz).date()


# --- SQLite -----------------------------------------------------------------

def _migrate(conn: sqlite3.Connection, migrations: list, label: str,
             log: logging.Logger) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(migrations):
        raise RuntimeError(
            f"{label} is schema v{version}, code only knows v{len(migrations)}"
        )
    for number in range(version + 1, len(migrations) + 1):
        log.info("Migrating %s to schema v%d", label, number)
        # One script: apply the migration and stamp the version together, so a
        # failure leaves user_version at its old value.
        conn.executescript(
            f"BEGIN;\n{migrations[number - 1]}\nPRAGMA user_version = {number};\nCOMMIT;"
        )


def connect(path: Path, migrations: list, label: str,
            log: logging.Logger) -> sqlite3.Connection:
    """Open (creating and migrating if needed) the writable database at ``path``."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=10000")
    _migrate(conn, migrations, label, log)
    return conn


def connect_ro(path: Path) -> sqlite3.Connection:
    """Open the database read-only (for a dashboard). The file must exist."""
    path = Path(path)
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


def upsert(conn: sqlite3.Connection, table: str, rows: Iterable[dict]) -> int:
    """
    Insert rows, replacing the non-key columns of any existing row with the same
    primary key. Returns the number of rows submitted. Does not commit; wrap a
    whole job in ``with conn:`` so it is one transaction.

    The table name is checked against the schema and the column names against the
    table, so nothing from an API response is spliced into SQL unchecked.
    """
    rows = list(rows)
    if not rows:
        return 0
    # Check the name with a bound parameter before it is used in any SQL text.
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
    placeholders = ", ".join("?" for _ in keys)
    sql = f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({placeholders})"
    if updates:
        sets = ", ".join(f"{k}=excluded.{k}" for k in updates)
        sql += f" ON CONFLICT ({', '.join(pk)}) DO UPDATE SET {sets}"
    else:
        sql += " ON CONFLICT DO NOTHING"
    conn.executemany(sql, [tuple(r[k] for k in keys) for r in rows])
    return len(rows)


def record_run(
    conn: sqlite3.Connection,
    job: str,
    started_at: str,
    duration_s: float,
    success: bool,
    rows_written: int = 0,
    error: Optional[str] = None,
) -> None:
    """Append a row to collector_runs and commit (call after the job's transaction)."""
    with conn:
        conn.execute(
            "INSERT INTO collector_runs "
            "(job, started_at, finished_at, duration_s, success, rows_written, error) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                job,
                started_at,
                utc_now(),
                round(duration_s, 2),
                int(success),
                rows_written,
                error[:500] if error else None,
            ),
        )


# --- one run per job ----------------------------------------------------------

class Locked(Exception):
    """The job is already running (or its lock is fresh)."""


class JobLock:
    """One run per job at a time. A lock older than ``stale_s`` is taken over."""

    def __init__(self, lock_dir: Path, name: str, stale_s: float,
                 log: logging.Logger):
        self.lock_dir = Path(lock_dir)
        self.path = self.lock_dir / f"{name}.lock"
        self.stale_s = stale_s
        self.log = log

    def __enter__(self):
        self.lock_dir.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                age = time.time() - self.path.stat().st_mtime
                if age < self.stale_s:
                    raise Locked(f"{self.path.name} held (age {age:.0f}s)") from None
                self.log.warning("Removing stale lock %s (age %.0fs)", self.path.name, age)
                self.path.unlink(missing_ok=True)
        raise Locked(f"could not take {self.path.name}")

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


# --- logging ------------------------------------------------------------------

def setup_logging(log_dir: Path, filename: str, marker: str) -> None:
    """Rotating file log plus stderr on the root logger; safe to call twice."""
    root = logging.getLogger()
    if getattr(root, marker, False):
        return
    setattr(root, marker, True)
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(
        Path(log_dir) / filename, maxBytes=1_000_000, backupCount=3
    )
    stream = logging.StreamHandler()
    root.setLevel(logging.INFO)
    for h in (file_handler, stream):
        h.setFormatter(fmt)
        root.addHandler(h)
