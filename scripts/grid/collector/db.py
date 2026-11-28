#!/usr/bin/env python3
"""
SQLite store for the grid project (standard library only).

One file, <repo>/data/grid.db. The collector writes; the dashboard opens it
read-only with ``connect_ro()``. Timestamps are UTC ISO 8601 ("2026-11-12T23:30:00Z"),
taken straight from the APIs, so rows from Elexon (UK settlement days) and Octopus
(UTC windows) join on the same key even on 46 and 50 period clock-change days.

All writes go through ``upsert()`` so re-running a date or overlapping a fetch
window replaces rows instead of duplicating them.

Schema changes: append a new entry to MIGRATIONS. The version is stored in
``PRAGMA user_version``. Existing files on the Pi are upgraded on the next
``connect()``; never edit an entry that has already shipped.
"""

import logging
import os
import sqlite3
from pathlib import Path
from typing import Optional

from utils import collector_base as base

logger = logging.getLogger(__name__)

# scripts/grid/collector/db.py -> parents[3] is the repo root.
DATA_DIR = Path(__file__).resolve().parents[3] / "data"
# GRID_DB points the collector and dashboard at another file (for example the
# demo database from seed_demo.py) without touching the real one.
DB_PATH = Path(os.environ.get("GRID_DB") or DATA_DIR / "grid.db")

MIGRATIONS = [
    # 1: raw half-hourly data and run history
    """
    CREATE TABLE generation (
        ts_utc        TEXT NOT NULL,      -- period start, UTC
        fuel          TEXT NOT NULL,      -- Elexon fuelType, stored raw
        mw            REAL NOT NULL,      -- half-hour average MW
        settlement_date TEXT NOT NULL,    -- UK-local settlement day
        settlement_period INTEGER NOT NULL,
        published_at  TEXT,
        PRIMARY KEY (ts_utc, fuel)
    ) WITHOUT ROWID;

    CREATE TABLE demand (
        ts_utc        TEXT PRIMARY KEY,
        indo_mw       REAL,               -- initialDemandOutturn
        itsdo_mw      REAL,               -- initialTransmissionSystemDemandOutturn
        settlement_date TEXT NOT NULL,
        settlement_period INTEGER NOT NULL,
        published_at  TEXT
    ) WITHOUT ROWID;

    CREATE TABLE system_price (
        ts_utc        TEXT PRIMARY KEY,
        sell_gbp_mwh  REAL,               -- systemSellPrice
        buy_gbp_mwh   REAL,               -- systemBuyPrice
        net_imbalance_mwh REAL,           -- netImbalanceVolume
        settlement_date TEXT NOT NULL,
        settlement_period INTEGER NOT NULL
    ) WITHOUT ROWID;

    CREATE TABLE agile_price (
        valid_from_utc TEXT NOT NULL,
        region        TEXT NOT NULL,      -- Agile region letter A-P
        product       TEXT NOT NULL,      -- e.g. AGILE-24-10-01
        valid_to_utc  TEXT NOT NULL,
        inc_vat_p_kwh REAL NOT NULL,
        exc_vat_p_kwh REAL,
        PRIMARY KEY (valid_from_utc, region, product)
    ) WITHOUT ROWID;

    CREATE TABLE collector_runs (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        job         TEXT NOT NULL,        -- elexon, agile, summary, backfill
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        duration_s  REAL,
        success     INTEGER NOT NULL,
        rows_written INTEGER,
        error       TEXT
    );
    CREATE INDEX idx_runs_job_started ON collector_runs (job, started_at);
    CREATE INDEX idx_generation_date ON generation (settlement_date);
    CREATE INDEX idx_demand_date ON demand (settlement_date);
    CREATE INDEX idx_system_price_date ON system_price (settlement_date);
    """,
    # 2: daily roll-ups written by the summary job (UK-local days)
    """
    CREATE TABLE daily_summary (
        date            TEXT PRIMARY KEY,  -- UK settlement day
        periods         INTEGER NOT NULL,  -- 48 normally, 46 or 50 on clock changes
        gen_total_mwh   REAL,              -- metered generation only, see docs
        gen_wind_mwh    REAL,
        gen_gas_mwh     REAL,              -- CCGT + OCGT
        gen_nuclear_mwh REAL,
        gen_biomass_mwh REAL,
        gen_imports_mwh REAL,              -- interconnectors, net
        demand_peak_mw  REAL,              -- INDO
        demand_peak_ts  TEXT,
        sys_avg_gbp_mwh REAL,
        sys_min_gbp_mwh REAL,
        sys_max_gbp_mwh REAL,
        sys_neg_periods INTEGER,
        updated_at      TEXT NOT NULL
    );

    CREATE TABLE agile_daily (
        date          TEXT NOT NULL,       -- UK-local date of the slot start
        region        TEXT NOT NULL,
        product       TEXT NOT NULL,
        slots         INTEGER NOT NULL,
        avg_p_kwh     REAL,
        min_p_kwh     REAL,
        max_p_kwh     REAL,
        neg_slots     INTEGER,
        cheapest2h_start_utc TEXT,         -- start of cheapest 4 consecutive slots
        cheapest2h_avg_p_kwh REAL,
        updated_at    TEXT NOT NULL,
        PRIMARY KEY (date, region, product)
    ) WITHOUT ROWID;
    """,
    # 3: metered output per GSP group (Elexon B1610 joined to the BM unit
    # reference), summed per fuel category. Only the groups in
    # config.GSP_GROUPS are collected, to keep the file small.
    """
    CREATE TABLE gsp_generation (
        ts_utc        TEXT NOT NULL,       -- period start, UTC
        gsp_group     TEXT NOT NULL,       -- GSP group letter, same as the Agile region
        category      TEXT NOT NULL,       -- Wind, Battery, ..., Supplier (net demand)
        mwh           REAL NOT NULL,       -- metered volume in the half hour (negative = taken from the grid)
        units         INTEGER NOT NULL,    -- BM units summed
        settlement_date TEXT NOT NULL,
        settlement_period INTEGER NOT NULL,
        PRIMARY KEY (ts_utc, gsp_group, category)
    ) WITHOUT ROWID;
    CREATE INDEX idx_gsp_generation_date ON gsp_generation (settlement_date);
    """,
]


utc_now = base.utc_now
upsert = base.upsert


def connect(path: Optional[Path] = None) -> sqlite3.Connection:
    """Open (creating and migrating if needed) the writable database."""
    return base.connect(Path(path) if path else DB_PATH, MIGRATIONS, "grid.db", logger)


def connect_ro(path: Optional[Path] = None) -> sqlite3.Connection:
    """Open the database read-only (for the dashboard). The file must exist."""
    return base.connect_ro(Path(path) if path else DB_PATH)


record_run = base.record_run


if __name__ == "__main__":
    # Create/migrate the default database and print its schema version.
    c = connect()
    print(f"{DB_PATH} schema v{c.execute('PRAGMA user_version').fetchone()[0]}")
    c.close()
