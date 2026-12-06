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
from pathlib import Path
from typing import Optional

from stocks.collector.config import DB_PATH

from utils import collector_base as base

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
    # 4: one assigned model per stock and hold length (written by forecaster/standing.py after each
    # forecaster run) and an append-only log of who held the title and when. model NULL in the log
    # means the title was vacated (nobody qualified any more).
    """
    CREATE TABLE champions (
        symbol       TEXT NOT NULL,
        bar_size     TEXT NOT NULL,
        horizon_bars INTEGER NOT NULL,
        model        TEXT NOT NULL,
        since        TEXT NOT NULL,      -- UTC, when this model took the title
        assigned_at  TEXT NOT NULL,      -- UTC, last time the ranking confirmed it
        mean_pnl     REAL,               -- net profit per trade as a share of the stake, over the window
        n_trades     INTEGER,
        PRIMARY KEY (symbol, bar_size, horizon_bars)
    );
    CREATE TABLE champion_history (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol         TEXT NOT NULL,
        bar_size       TEXT NOT NULL,
        horizon_bars   INTEGER NOT NULL,
        model          TEXT,
        previous_model TEXT,
        changed_at     TEXT NOT NULL
    );
    """,
    # 5: daily GBP exchange rates (units of the currency per 1 GBP, Yahoo's GBPUSD=X style), written by the
    # collector's fetch and backfill. The dashboard uses them to show prices in pounds. Prices stay raw in
    # bars_1d; nothing the forecaster or evaluator reads changes.
    """
    CREATE TABLE fx_1d (
        pair  TEXT NOT NULL,             -- e.g. GBPUSD=X
        date  TEXT NOT NULL,             -- trading day (UTC date of the quote)
        close REAL,
        PRIMARY KEY (pair, date)
    ) WITHOUT ROWID;
    """,
    # 6: the paper-trade ledger. A live forecast run (not a backtest) records here every forecast it
    # issued from the newest close, for every model, at the moment it was made; ``assigned`` marks the
    # one that was the stock's assigned model, i.e. the suggestion the dashboard showed. Scores come
    # from forecast_evals (same forecast_id), so the ledger is the live out-of-sample record.
    """
    CREATE TABLE paper_trades (
        forecast_id  INTEGER PRIMARY KEY REFERENCES forecasts(id),
        recorded_at  TEXT NOT NULL,      -- UTC wall clock when the live run recorded it
        assigned     INTEGER NOT NULL DEFAULT 0  -- 1: the stock's assigned model (the suggestion)
    );
    """,
    # 7: hourly bars, the input of the feature models (forecasts stay daily), and the fitted parameters of
    # those models as last written by a live run. Raw prices, like bars_1d.
    """
    CREATE TABLE bars_1h (
        symbol TEXT NOT NULL,
        ts     TEXT NOT NULL,            -- UTC ISO 8601 (YYYY-MM-DDTHH:MM:SSZ), bar start
        open REAL, high REAL, low REAL, close REAL, volume REAL,
        PRIMARY KEY (symbol, ts)
    ) WITHOUT ROWID;

    CREATE TABLE model_params (
        model        TEXT NOT NULL,
        symbol       TEXT NOT NULL,      -- 'ALL' for a pooled model
        horizon_bars INTEGER NOT NULL,
        fitted_at    TEXT NOT NULL,      -- UTC
        n_rows       INTEGER,            -- training rows used
        params       TEXT,               -- JSON
        PRIMARY KEY (model, symbol, horizon_bars)
    ) WITHOUT ROWID;
    """,
    # 8: the suggestion made for a stock and hold length on a day, with the reason it was made. One row per
    # (stock, hold, issue day, source). source 'live' is written by the nightly run when it makes the
    # suggestion and is never changed; 'replay' is the walk-forward replay of past days (the champion as it
    # would have been on that day, using only calls that had matured by then) and may be regenerated.
    # reason_json holds the structured fields, reason_text the sentence shown to people.
    """
    CREATE TABLE suggestions (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol       TEXT NOT NULL,
        bar_size     TEXT NOT NULL DEFAULT '1d',
        horizon_bars INTEGER NOT NULL,
        issued_at    TEXT NOT NULL,      -- UTC close of the day the suggestion was made
        source       TEXT NOT NULL,      -- 'live' | 'replay'
        model        TEXT NOT NULL,      -- the model whose forecast is the suggestion ('naive' = the fallback)
        forecast_id  INTEGER REFERENCES forecasts(id),
        action       TEXT NOT NULL,      -- 'buy' | 'sell' | 'hold'
        reason_code  TEXT NOT NULL,      -- champion | naive_fallback | champion_abstained
        reason_json  TEXT NOT NULL,
        reason_text  TEXT NOT NULL,
        created_at   TEXT NOT NULL,
        UNIQUE (symbol, bar_size, horizon_bars, issued_at, source)
    );
    CREATE INDEX idx_suggestions_lookup ON suggestions (symbol, horizon_bars, issued_at);
    """,
    # 9: forecast vintages. One row per step of each forecast path: what a model said on an issue day for each
    # of the next trading days (median and band), kept for good so a past forecast can be redrawn exactly and
    # set beside a later one. Append-only: nothing here is updated. ``trained_at`` is the close of the last day
    # the model was fitted on (a retrain changes it; a new issue day alone does not). source 'live' is what the
    # nightly run issued on the day; 'backfill' was issued after the fact (a backtest, or a catch-up for nights
    # the Pi was off) and is the only kind a rebuild deletes. Actual prices are joined from bars_1d when read.
    """
    CREATE TABLE forecast_paths (
        symbol        TEXT NOT NULL,
        model         TEXT NOT NULL,
        issued_at     TEXT NOT NULL,      -- UTC close of the issue day; the model only saw bars up to it
        step          INTEGER NOT NULL,   -- trading days ahead, 1 to PATH_STEPS
        target_date   TEXT NOT NULL,      -- exchange-local trading day predicted
        model_version TEXT NOT NULL,
        trained_at    TEXT NOT NULL,      -- UTC close of the newest day the model was fitted on
        source        TEXT NOT NULL,      -- 'live' | 'backfill'
        last_close    REAL NOT NULL,      -- close on the issue day (where the path starts)
        pred_close    REAL NOT NULL,      -- median
        q10 REAL NOT NULL, q90 REAL NOT NULL,
        recorded_at   TEXT NOT NULL,      -- UTC wall clock when the row was written
        PRIMARY KEY (symbol, model, issued_at, step)
    ) WITHOUT ROWID;
    CREATE INDEX idx_paths_target ON forecast_paths (symbol, model, target_date, issued_at);
    """,
]


utc_now = base.utc_now
upsert = base.upsert


def connect(path: Optional[Path] = None) -> sqlite3.Connection:
    """Open (creating and migrating if needed) the writable database."""
    return base.connect(Path(path) if path else DB_PATH, MIGRATIONS, "stocks.db", logger)


def connect_ro(path: Optional[Path] = None) -> sqlite3.Connection:
    """Open the database read-only (for the dashboard). The file must exist."""
    return base.connect_ro(Path(path) if path else DB_PATH)


record_run = base.record_run

def backup(conn: sqlite3.Connection, prefix: str, kept: int, stamp: str) -> Path:
    """Copy the database beside itself in backups/ as <prefix>-<stamp>.db (SQLite online backup, safe while
    it is being written) and keep only the newest ``kept`` files with that prefix. Returns the new file."""
    main_file = next(r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main")
    backup_dir = Path(main_file).parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{prefix}-{stamp}.db"
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    # "stocks-" must not match "stocks-pre-rebuild-..." copies, so match the stamp's first digit.
    for old in sorted(backup_dir.glob(f"{prefix}-[0-9]*.db"))[:-kept]:
        old.unlink()
    return target



if __name__ == "__main__":
    c = connect()
    print(f"{DB_PATH} schema v{c.execute('PRAGMA user_version').fetchone()[0]}")
    c.close()
