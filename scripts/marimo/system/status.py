# How to run this notebook (from the repo root; needs the notebooks extra, and stocks for the stocks part):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/system/status.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/system/status.py
#
# Reads every database in data/ read-only and never writes: the per-script run histories, the Pi health
# samples (pulse_monitor.db) and, when it is there, the stocks database (STOCKS_DB overrides its path).
# It shows timestamps, counts and whether a run succeeded, never the parameters or results of a run.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sqlite3
    import sys
    from datetime import datetime, timedelta, timezone
    from pathlib import Path

    import marimo as mo

    # The notebooks live in scripts/marimo/<folder>/; the shared code (utils/) is two levels up.
    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from utils import collector_base, script_db

    return Path, collector_base, datetime, mo, script_db, sqlite3, timedelta, timezone


@app.cell
def _(mo):
    mo.md("""
    # Is everything still running?

    One page for the whole box: when each part last did something, whether the history is still being kept,
    what has changed lately, and anything that looks stuck. Every number is read from the databases in
    `data/`, so it says what the Pi has actually stored, not what it was supposed to do. Read only.
    """)
    return


@app.cell
def _(datetime, timezone):
    def age_hours(stamp, now=None):
        """Hours since an ISO timestamp (UTC assumed, 'Z' or not), or None if it cannot be read."""
        if not stamp:
            return None
        text = str(stamp).strip().replace("Z", "+00:00")
        if len(text) == 10:          # a plain date: take the end of that day
            text += "T23:59:59+00:00"
        try:
            when = datetime.fromisoformat(text)
        except ValueError:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        now = now or datetime.now(timezone.utc)
        return (now - when).total_seconds() / 3600

    def ago(stamp) -> str:
        """'3 hours ago' style text for a stored timestamp."""
        hours = age_hours(stamp)
        if hours is None:
            return "never"
        if hours < 1 / 30:
            return "just now"
        if hours < 1:
            return f"{round(hours * 60)} min ago"
        if hours < 48:
            return f"{hours:.1f} hours ago"
        return f"{hours / 24:.1f} days ago"

    def verdict(hours, warn: float, bad: float) -> str:
        """A word for how fresh something is, given the hours it may go without news."""
        if hours is None:
            return "never"
        return "ok" if hours <= warn else ("late" if hours <= bad else "stale")

    return age_hours, ago, verdict


@app.cell
def _(Path, collector_base, mo, script_db, sqlite3):
    # What is in data/: every database, its size, and (for a task script) its run history.
    def table_names(conn) -> set:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def read_db(path: Path) -> dict:
        """{name, mb, tables, runs, last_run, last_ok, failures} for one database in data/, read-only."""
        out = {"name": path.stem, "mb": path.stat().st_size / 1e6, "tables": set(),
               "runs": None, "last_run": None, "last_ok": None, "failures": 0}
        try:
            conn = collector_base.connect_ro(path)
        except sqlite3.Error:
            return out
        try:
            out["tables"] = table_names(conn)
            if "runs" in out["tables"]:
                row = conn.execute(
                    "SELECT count(*) AS n, max(started_at) AS last, "
                    "max(CASE WHEN success THEN started_at END) AS last_ok, "
                    "sum(CASE WHEN success THEN 0 ELSE 1 END) AS bad FROM runs").fetchone()
                out["runs"], out["last_run"] = row["n"], row["last"]
                out["last_ok"], out["failures"] = row["last_ok"], row["bad"] or 0
        except sqlite3.Error:
            pass
        finally:
            conn.close()
        return out

    data_dir = script_db.DATA_DIR
    dbs = [read_db(p) for p in script_db.list_databases()] if data_dir.is_dir() else []
    where = mo.md(f"Reading `{data_dir}`: **{len(dbs)} database(s)**, "
                  f"{sum(d['mb'] for d in dbs):.1f} MB in all."
                  if dbs else f"Nothing in `{data_dir}` yet: no database has been written.")
    where
    return dbs, read_db, table_names


@app.cell
def _(Path, age_hours, collector_base, dbs, mo, script_db, sqlite3, verdict):
    # The headline: one line per part of the system, from the freshest thing it stores.
    PULSE_DB = "pulse_monitor"
    STOCKS = next((d for d in dbs if d["name"] == "stocks"), None)

    def newest(db_name: str, sql: str):
        """One timestamp from a database in data/, or None when the file, table or column is not there."""
        path = Path(script_db.DATA_DIR) / f"{db_name}.db"
        if not path.exists():
            return None
        try:
            conn = collector_base.connect_ro(path)
        except sqlite3.Error:
            return None
        try:
            return conn.execute(sql).fetchone()[0]
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    parts = []
    _pulse = newest(PULSE_DB, "SELECT max(timestamp) FROM health_snapshots")
    parts.append(("Pi health samples", _pulse, 0.5, 6,
                  "pulse-sample.timer, every 5 minutes"))
    if STOCKS:
        parts += [
            ("Stock bars (daily)", newest("stocks", "SELECT max(date) FROM bars_1d"), 30, 96,
             "the collector's daily fetch"),
            ("Stock bars (hourly)", newest("stocks", "SELECT max(ts) FROM bars_1h"), 30, 96,
             "the collector's hourly fetch"),
            ("Collector runs", newest("stocks", "SELECT max(finished_at) FROM collector_runs WHERE success=1"),
             26, 96, "any stocks job finishing cleanly"),
            ("Forecasts issued", newest("stocks", "SELECT max(issued_at) FROM forecasts"), 30, 96,
             "forecast.py run, nightly"),
            ("Forecasts scored", newest("stocks", "SELECT max(evaluated_at) FROM forecast_evals"), 30, 96,
             "the evaluator, as target days arrive"),
            ("Suggestions (live)", newest("stocks", "SELECT max(issued_at) FROM suggestions WHERE source='live'"),
             30, 96, "the nightly run's own calls"),
            ("Ledger entries", newest("stocks", "SELECT max(recorded_at) FROM paper_trades"), 30, 96,
             "paper_trades, the out-of-sample record"),
            ("Models fitted", newest("stocks", "SELECT max(fitted_at) FROM model_params"), 36, 168,
             "the ridge models' last refit"),
        ]
    _task = [d for d in dbs if d["runs"]]
    if _task:
        parts.append(("Task scripts", max(d["last_run"] for d in _task if d["last_run"]), 336, 2160,
                      f"{len(_task)} script(s) with a run history"))

    _lines = ["| Part | Last news | How old | State | What writes it |", "|---|---|---|---|---|"]
    _bad = []
    for _name, _stamp, _warn, _limit, _who in parts:
        _h = age_hours(_stamp)
        _state = verdict(_h, _warn, _limit)
        if _state != "ok":
            _bad.append((_name, _state, _stamp))
        _lines.append(f"| {_name} | {str(_stamp)[:19] if _stamp else 'never'} | "
                      f"{'-' if _h is None else (str(round(_h * 60)) + ' min' if _h < 2 else f'{_h / 24:.1f} days')} | "
                      f"{'**' + _state + '**' if _state != 'ok' else _state} | {_who} |")
    headline = mo.vstack([
        mo.md("## Each part, and when it last did something"),
        mo.md("\n".join(_lines)),
        mo.callout(mo.md(
            "**Everything is writing on time.**" if not _bad else
            "**Behind:** " + ", ".join(f"{n} ({s})" for n, s, _t in _bad) +
            ". A weekend or a market holiday explains a day or two on anything stock-related; longer than "
            "that means the timer, the service or the network needs a look."), kind="success" if not _bad
            else "warn"),
        mo.md("*ok* means news inside the window that part is expected to write in; *late* is past it; "
              "*stale* is far past it. The stocks rows are absent until the stocks subsystem is installed."),
    ])
    headline
    return STOCKS, newest


@app.cell
def _(Path, collector_base, mo, script_db, sqlite3):
    # Is the history being kept? Row counts and the span each table covers.
    TABLES = (
        ("bars_1d", "date", "daily bars"), ("bars_1h", "ts", "hourly bars"),
        ("forecasts", "issued_at", "forecasts"), ("forecast_evals", "evaluated_at", "scores"),
        ("forecast_paths", "issued_at", "forecast paths (vintages)"),
        ("suggestions", "issued_at", "suggestions"), ("paper_trades", "recorded_at", "ledger entries"),
        ("champion_history", "changed_at", "champion changes"), ("model_params", "fitted_at", "fitted models"),
        ("fx_1d", "date", "GBP rates"), ("collector_runs", "started_at", "collector runs"),
    )

    def spans(db_name: str, tables) -> list:
        path = Path(script_db.DATA_DIR) / f"{db_name}.db"
        if not path.exists():
            return []
        try:
            conn = collector_base.connect_ro(path)
        except sqlite3.Error:
            return []
        out = []
        try:
            for table, column, label in tables:
                try:
                    row = conn.execute(f"SELECT count(*) AS n, min({column}) AS lo, max({column}) AS hi "
                                       f"FROM {table}").fetchone()
                except sqlite3.Error:
                    continue      # table or column not in this schema version
                out.append({"table": table, "label": label, "n": row["n"],
                            "first": row["lo"], "last": row["hi"]})
        finally:
            conn.close()
        return out

    retention = spans("stocks", TABLES)
    if not retention:
        keeping = mo.callout(mo.md(
            "No stocks database in `data/` yet, so there is no stored history to check. Everything above "
            "that mentions stocks will fill in once the collector has run here."), kind="info")
    else:
        _lines = ["| Table | Rows | Oldest | Newest | Days covered | Rows per day |",
                  "|---|---|---|---|---|---|"]
        for _r in retention:
            _lo, _hi = str(_r["first"] or "")[:10], str(_r["last"] or "")[:10]
            _days = None
            if _lo and _hi:
                from datetime import date
                try:
                    _days = (date.fromisoformat(_hi) - date.fromisoformat(_lo)).days + 1
                except ValueError:
                    _days = None
            _per = f"{_r['n'] / _days:.0f}" if _days else "-"
            _lines.append(f"| {_r['label']} (`{_r['table']}`) | {_r['n']:,} | {_lo or '-'} | {_hi or '-'} | "
                          f"{_days or '-'} | {_per} |")
        keeping = mo.vstack([
            mo.md("## Is it keeping the history?"),
            mo.md("\n".join(_lines)),
            mo.md("Nothing in this system deletes history by itself: bars and forecasts are append-only, and "
                  "only `forecast.py backtest --rebuild` removes rows (backtest forecasts and backfilled "
                  "paths, never a ledger entry or a live vintage). So an **oldest** date that moves forward "
                  "between visits, or a row count that falls, means something deleted data - a rebuild, a "
                  "restored database, or a file copied from elsewhere."),
        ])
    keeping
    return (retention,)


@app.cell
def _(STOCKS, ago, mo, newest):
    # What has changed lately, on the stocks side.
    if not STOCKS:
        changes = mo.md("")
    else:
        _rows = [
            ("newest daily bar", newest("stocks", "SELECT max(date) FROM bars_1d")),
            ("last collector job finished", newest("stocks",
                                                   "SELECT max(finished_at) FROM collector_runs")),
            ("last forecast issued", newest("stocks", "SELECT max(issued_at) FROM forecasts")),
            ("last score written", newest("stocks", "SELECT max(evaluated_at) FROM forecast_evals")),
            ("last champion change", newest("stocks", "SELECT max(changed_at) FROM champion_history")),
            ("last model refit", newest("stocks", "SELECT max(fitted_at) FROM model_params")),
            ("last suggestion stored", newest("stocks", "SELECT max(issued_at) FROM suggestions")),
            ("last ledger entry", newest("stocks", "SELECT max(recorded_at) FROM paper_trades")),
        ]
        _lines = ["| What | When | |", "|---|---|---|"]
        for _what, _when in _rows:
            _lines.append(f"| {_what} | {str(_when)[:19] if _when else 'never'} | {ago(_when)} |")
        changes = mo.vstack([mo.md("## What changed last"), mo.md("\n".join(_lines))])
    changes
    return


@app.cell
def _(Path, collector_base, mo, script_db, sqlite3):
    # The last collector runs, with failures called out: this is where a broken night shows up first.
    _path = Path(script_db.DATA_DIR) / "stocks.db"
    runs = []
    if _path.exists():
        try:
            _conn = collector_base.connect_ro(_path)
            try:
                runs = [dict(r) for r in _conn.execute(
                    "SELECT job, started_at, finished_at, duration_s, success, rows_written, error "
                    "FROM collector_runs ORDER BY id DESC LIMIT 20")]
            finally:
                _conn.close()
        except sqlite3.Error:
            runs = []
    if not runs:
        recent = mo.md("")
    else:
        _lines = ["| Job | Started | Took | Rows | Result |", "|---|---|---|---|---|"]
        for _r in runs:
            _took = "-" if _r["duration_s"] is None else f"{_r['duration_s']:.0f}s"
            _ok = "ok" if _r["success"] else ("**failed**: " + " ".join(str(_r["error"] or "").split())[:80])
            _lines.append(f"| {_r['job']} | {str(_r['started_at'])[:16]} | {_took} | "
                          f"{_r['rows_written'] if _r['rows_written'] is not None else '-'} | {_ok} |")
        _failed = [r for r in runs if not r["success"]]
        recent = mo.vstack([
            mo.md("## The last 20 collector runs"), mo.md("\n".join(_lines)),
            mo.callout(mo.md(f"**{len(_failed)} of the last {len(runs)} runs failed.** The error text is in "
                             f"the table; the full log is in `logs/`."), kind="warn") if _failed else
            mo.md("Every one of these finished cleanly."),
        ])
    recent
    return


@app.cell
def _(dbs, mo):
    # The task scripts: what has been run from the page, and when. Counts and outcomes only.
    _task = [d for d in dbs if d["runs"] is not None]
    if not _task:
        tasks = mo.md("")
    else:
        _lines = ["| Script | Runs | Failures | Last run | Last success | Size |",
                  "|---|---|---|---|---|---|"]
        for _d in sorted(_task, key=lambda d: str(d["last_run"] or ""), reverse=True):
            _lines.append(f"| {_d['name']} | {_d['runs']} | {_d['failures']} | "
                          f"{str(_d['last_run'] or 'never')[:16]} | {str(_d['last_ok'] or 'never')[:16]} | "
                          f"{_d['mb']:.1f} MB |")
        tasks = mo.vstack([
            mo.md("## Task scripts, from their own databases"), mo.md("\n".join(_lines)),
            mo.md("One database per script in `data/`, written by `run_script.py` on every run. Parameters "
                  "and results are stored there too; this page deliberately shows only counts, times and "
                  "whether a run worked. Use the `db_report` script on the page for the detail."),
        ])
    tasks
    return


@app.cell
def _(Path, collector_base, mo, script_db, sqlite3):
    # The Pi itself, from the newest health sample.
    _path = Path(script_db.DATA_DIR) / "pulse_monitor.db"
    sample, worst = None, None
    if _path.exists():
        try:
            _conn = collector_base.connect_ro(_path)
            try:
                sample = _conn.execute(
                    "SELECT * FROM health_snapshots ORDER BY timestamp DESC LIMIT 1").fetchone()
                worst = _conn.execute(
                    "SELECT max(cpu_temp_c) AS temp, max(load_1min) AS load, max(memory_used_pct) AS mem, "
                    "max(disk_used_pct) AS disk, count(*) AS n FROM health_snapshots "
                    "WHERE timestamp >= datetime('now', '-1 day')").fetchone()
            finally:
                _conn.close()
        except sqlite3.Error:
            sample = None
    if sample is None:
        health = mo.callout(mo.md("No Pi health samples yet. They come from `pulse-sample.timer`, every five "
                                  "minutes, into `data/pulse_monitor.db`."), kind="info")
    else:
        def _cell(value, unit="", digits=1):
            return "-" if value is None else f"{value:.{digits}f}{unit}"

        _keys = {"cpu_temp_c": ("CPU temperature", " C"), "load_1min": ("Load (1 min)", ""),
                 "memory_used_pct": ("Memory used", "%"), "disk_used_pct": ("Disk used", "%"),
                 "uptime_hours": ("Uptime", " h")}
        _have = set(sample.keys())
        _lines = ["| Reading | Now | Worst in 24h |", "|---|---|---|"]
        _worst_of = {"cpu_temp_c": "temp", "load_1min": "load", "memory_used_pct": "mem",
                     "disk_used_pct": "disk"}
        for _k, (_label, _unit) in _keys.items():
            if _k not in _have:
                continue
            _w = worst[_worst_of[_k]] if worst and _k in _worst_of else None
            _lines.append(f"| {_label} | {_cell(sample[_k], _unit)} | {_cell(_w, _unit)} |")
        health = mo.vstack([
            mo.md(f"## The Pi, {str(sample['timestamp'])[:19]}"), mo.md("\n".join(_lines)),
            mo.md(f"{worst['n'] if worst else 0} sample(s) in the last 24 hours (288 is a full day at one "
                  f"every five minutes, so far fewer means the Pi was off or the timer was not running). "
                  f"The *Pi health* notebook charts these over time."),
        ])
    health
    return


@app.cell
def _(mo):
    mo.md("""
    ## What this page can and cannot tell you

    **It tells you**

    - Whether each part has written anything lately, which is the only honest test of "is it running": a
      service can be up and still be writing nothing.
    - Whether the stored history is still there and still growing, and when each table last changed.
    - Which collector runs failed, and what each task script has done.

    **It does not tell you**

    - *Whether a systemd unit is enabled.* Nothing here asks systemd: the control panel's own badges do
      that (Pi tab, and the Marimo tab for this server). A part can look "ok" here for hours after its
      timer stopped, until its window runs out.
    - *Whether the numbers are any good.* This page is about plumbing. The stocks notebooks under
      **Results** and **Evidence** are about whether the forecasts are worth following.
    - *What a run did.* Parameters and results are in the per-script databases and deliberately not shown
      here; use the `db_report` script for one script's detail.
    - *Anything about a machine other than this one.* Every number comes from the files in `data/` on the
      host this notebook is running on, which on a laptop is a copy, not the Pi.
    """)
    return


if __name__ == "__main__":
    app.run()
