# How to run this notebook (from the repo root; needs the notebooks extra; stocks rows appear only
# when the stocks subsystem is installed):
#
#   Edit it:   uv run --extra notebooks marimo edit scripts/marimo/system/status.py
#   Run it:    uv run --extra notebooks marimo run scripts/marimo/system/status.py
#
# Reads every database in data/ read-only and never writes: the per-script run histories, the Pi
# health samples (pulse_monitor.db) and, when it is there, the stocks database (STOCKS_DB overrides
# its path). It shows timestamps, counts and whether a run succeeded, never the parameters or
# results of a run.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Is everything still running?",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sqlite3
    import sys
    from datetime import datetime, timedelta, timezone
    from pathlib import Path

    import marimo as mo

    # The notebooks live in scripts/marimo/<folder>/; the shared code (utils/) is two levels up.
    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from utils import collector_base, health_metrics, script_db
    from utils import notebook_ui as ui

    return (Path, collector_base, datetime, health_metrics, mo, script_db, sqlite3, timedelta,
            timezone, ui)


@app.cell
def _(mo):
    mo.md("""
    # Is everything still running?

    One page for the whole box: when each part last did something, whether the history is still being
    kept, what has changed lately, and anything that looks stuck. Every number is read from the
    databases in `data/`, so it says what the Pi has actually stored rather than what it was supposed
    to do. Read only.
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

    def state_of(hours, warn: float, bad: float) -> str:
        """One of notebook_ui.STATES for how fresh something is, given the hours it may go quiet."""
        if hours is None:
            return "unknown"
        return "good" if hours <= warn else ("warn" if hours <= bad else "bad")

    return age_hours, ago, state_of


@app.cell
def _(Path, collector_base, mo, script_db, sqlite3):
    # What is in data/: every database, its size, and (for a task script) its run history.
    def table_names(conn) -> set:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def read_db(path: Path) -> dict:
        """{name, mb, tables, runs, last_run, last_ok, failures} for one database, read-only."""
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
    return data_dir, dbs, read_db, table_names


@app.cell
def _(Path, age_hours, collector_base, dbs, script_db, sqlite3, state_of):
    # One entry per part of the system, from the freshest thing it stores.
    STOCKS = next((d for d in dbs if d["name"] == "stocks"), None)

    def newest(db_name: str, sql: str):
        """One timestamp from a database in data/, or None when file, table or column is absent."""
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

    # (name, timestamp, hours before "late", hours before "stale", what writes it)
    parts = [("Pi health samples",
              # The writer is utils/health_metrics.store_snapshot: table `health`, column
              # `taken_at`. An earlier version of this page queried a `health_snapshots` table
              # that nothing creates, so this row always read "never".
              newest("pulse_monitor", "SELECT max(taken_at) FROM health"),
              0.5, 6, "pulse-sample.timer, every 5 minutes")]
    if STOCKS:
        parts += [
            ("Stock bars (daily)", newest("stocks", "SELECT max(date) FROM bars_1d"), 30, 96,
             "the collector's daily fetch"),
            ("Stock bars (hourly)", newest("stocks", "SELECT max(ts) FROM bars_1h"), 30, 96,
             "the collector's hourly fetch"),
            ("Collector runs",
             newest("stocks", "SELECT max(finished_at) FROM collector_runs WHERE success=1"),
             26, 96, "any stocks job finishing cleanly"),
            ("Forecasts issued", newest("stocks", "SELECT max(issued_at) FROM forecasts"), 30, 96,
             "forecast.py run, nightly"),
            ("Forecasts scored", newest("stocks", "SELECT max(evaluated_at) FROM forecast_evals"),
             30, 96, "the evaluator, as target days arrive"),
            ("Suggestions (live)",
             newest("stocks", "SELECT max(issued_at) FROM suggestions WHERE source='live'"),
             30, 96, "the nightly run's own calls"),
            ("Ledger entries", newest("stocks", "SELECT max(recorded_at) FROM paper_trades"),
             30, 96, "paper_trades, the out-of-sample record"),
            ("Models fitted", newest("stocks", "SELECT max(fitted_at) FROM model_params"), 36, 168,
             "the ridge models' last refit"),
        ]
    _task = [d for d in dbs if d["runs"]]
    if _task:
        parts.append(("Task scripts",
                      max((d["last_run"] for d in _task if d["last_run"]), default=None),
                      336, 2160, f"{len(_task)} script(s) with a run history"))

    # (state, name, stamp, hours, who) once, so the strip, the answer and the table agree.
    checked = [(state_of(age_hours(_s), _w, _b), _n, _s, age_hours(_s), _who)
               for _n, _s, _w, _b, _who in parts]
    return STOCKS, checked, newest, parts


@app.cell
def _(checked, mo, ui):
    # The page's own question, answered from the same list the strip is built from.
    if not checked:
        answer = mo.md("")
    else:
        _rule = "every part writing inside the window it is expected to write in"
        _bad = [c for c in checked if c[0] == "bad"]
        _warn = [c for c in checked if c[0] == "warn"]
        _unknown = [c for c in checked if c[0] == "unknown"]
        if _bad:
            answer = ui.answer("bad", f"{len(_bad)} part(s) have gone far past their window: "
                                      f"{', '.join(c[1] for c in _bad)}", _rule)
        elif _warn:
            answer = ui.answer("warn", f"{len(_warn)} part(s) are late but not stuck: "
                                       f"{', '.join(c[1] for c in _warn)}. A weekend or a market "
                                       f"holiday explains a day or two on anything stock-related",
                               _rule)
        elif _unknown:
            answer = ui.answer("unknown", f"Everything that has written at all is on time, but "
                                          f"{len(_unknown)} part(s) have never written: "
                                          f"{', '.join(c[1] for c in _unknown)}", _rule)
        else:
            answer = ui.answer("good", f"All {len(checked)} parts of the system are writing "
                                       f"inside their windows", _rule)
    answer
    return


@app.cell
def _(health_metrics, ui):
    ui.about(
        f"""
        **The question.** Is the box still doing its job?

        **The decision it informs.** Whether to trust anything on the other pages. A forecast page
        showing yesterday's numbers looks identical whether the forecaster ran or died, and this is
        the only page that can tell the difference.

        **What "running" means here.** Not that a service is up - that a part has **written
        something** recently. A service can be running happily and writing nothing, which is the
        failure this page is built to catch. Each part has a window it is expected to write inside,
        and the strip at the top says whether it did.

        **What this page can tell you**

        - Whether each part has written anything lately, which is the only honest test of "is it
          running".
        - Whether the stored history is still there and still growing, and when each table last
          changed.
        - Which collector runs failed, and what each task script has done.

        **What it cannot tell you**

        - *Whether a systemd unit is enabled.* Nothing here asks systemd; the control panel's own
          badges do that (the Pi tab, and the Marimo tab for this server). A part can read as fine
          here for hours after its timer stopped, until its window runs out.
        - *Whether the numbers are any good.* This page is about plumbing. The stocks notebooks under
          **Results** and **Evidence** are about whether the forecasts are worth following.
        - *What a run did.* Parameters and results live in the per-script databases and are
          deliberately not shown; use the `db_report` script for one script's detail.
        - *Anything about another machine.* Every number comes from the files in `data/` on whichever
          host is running this notebook, which on a laptop is a copy, not the Pi.

        **The thresholds.** Freshness windows are set in this notebook, per part. The two Pi readings
        that carry a verdict use the repo's own decided limits:
        {health_metrics.DEFAULT_MAX_TEMP_C:g}C for CPU temperature and
        {health_metrics.DEFAULT_MIN_FREE_DISK_PCT:g}% free disk, from `utils/health_metrics.py`.
        Load and memory are shown without a verdict because no threshold has been decided for them,
        and inventing one here would make this page disagree with the monitor.
        """
    )
    return


@app.cell
def _(checked, mo, ui):
    # Conversion: the five-column freshness table becomes the status strip, so "is the box fine?"
    # is one look. The table itself moves into the collapsed numbers block.
    if not checked:
        system = ui.missing("No database in `data/` has been written yet, so there is nothing to "
                            "report on.")
    else:
        def _age(hours):
            if hours is None:
                return "nothing written yet"
            if hours < 2:
                return f"{round(hours * 60)} min ago"
            if hours < 48:
                return f"{hours:.1f} hours ago"
            return f"{hours / 24:.1f} days ago"

        _rows = [(_state, _name, f"{_age(_h)} · {_who}") for _state, _name, _s, _h, _who in checked]
        _lines = ["| Part | Last news | How old | State | What writes it |", "|---|---|---|---|---|"]
        for _state, _name, _stamp, _h, _who in checked:
            _lines.append(f"| {_name} | {str(_stamp)[:19] if _stamp else 'never'} | {_age(_h)} | "
                          f"{_state} | {_who} |")
        _bad = [c for c in checked if c[0] == "bad"]
        _warn = [c for c in checked if c[0] == "warn"]
        if _bad:
            _verdict = ui.badge("bad", f"{len(_bad)} part(s) far past their window",
                                "each part's own freshness window")
        elif _warn:
            _verdict = ui.badge("warn", f"{len(_warn)} part(s) late, none stuck",
                                "each part's own freshness window")
        else:
            _verdict = ui.badge("good", "Every part that has written is inside its window",
                                "each part's own freshness window")
        system = ui.section(
            "Each part, and when it last did something",
            ui.status_strip(_rows),
            verdict=_verdict,
            how_to_read=(
                "One row per part of the system, with how long ago it last wrote anything and what "
                "writes it. The state is in words at the end of each row as well as in the colour "
                "of the left edge.\n\n"
                "**good** means news inside the window that part is expected to write in; **warn** "
                "is past that window; **bad** is far past it; **unknown** means it has never written "
                "at all, which on a laptop usually just means that part was never installed here. "
                "The stocks rows are absent entirely until the stocks subsystem exists. The windows "
                "differ by part: Pi health is expected every five minutes, the nightly forecaster "
                "within about a day, a task script within a fortnight."),
            good=("Every row green. Each part has written inside its own window, so the numbers on "
                  "every other page are as current as they are supposed to be - which is the only "
                  "thing that makes the rest of these notebooks worth reading."),
            bad=("A red row on anything that runs nightly: the forecaster, the collector or the "
                 "evaluator. That is a stuck timer or a failed service, and everything downstream "
                 "is quietly working from stale data while looking perfectly normal. Check the "
                 "collector runs section below first, since a failure there usually explains the "
                 "rest."),
            unclear=("Amber on the stock rows over a weekend or a market holiday, which is normal "
                     "and not a fault - the markets did not write anything either. A grey row for "
                     "Pi health on a laptop is also expected. The honest test is whether an amber "
                     "row is still amber on the next trading day."),
            numbers=mo.md("\n".join(_lines)),
        )
    system
    return


@app.cell
def _(Path, collector_base, mo, script_db, sqlite3, ui):
    # Is the history being kept? Row counts and the span each table covers.
    TABLES = (
        ("bars_1d", "date", "daily bars"), ("bars_1h", "ts", "hourly bars"),
        ("forecasts", "issued_at", "forecasts"), ("forecast_evals", "evaluated_at", "scores"),
        ("forecast_paths", "issued_at", "forecast paths (vintages)"),
        ("suggestions", "issued_at", "suggestions"),
        ("paper_trades", "recorded_at", "ledger entries"),
        ("champion_history", "changed_at", "champion changes"),
        ("model_params", "fitted_at", "fitted models"),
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
                    row = conn.execute(f"SELECT count(*) AS n, min({column}) AS lo, "
                                       f"max({column}) AS hi FROM {table}").fetchone()
                except sqlite3.Error:
                    continue      # table or column not in this schema version
                out.append({"table": table, "label": label, "n": row["n"],
                            "first": row["lo"], "last": row["hi"]})
        finally:
            conn.close()
        return out

    retention = spans("stocks", TABLES)
    if not retention:
        keeping = ui.missing(
            "No stocks database in `data/` yet, so there is no stored history to check. Everything "
            "above that mentions stocks will fill in once the collector has run here.")
    else:
        from datetime import date

        _lines = ["| Table | Rows | Oldest | Newest | Days covered | Rows per day |",
                  "|---|---|---|---|---|---|"]
        _total, _empty = 0, []
        for _r in retention:
            _lo, _hi = str(_r["first"] or "")[:10], str(_r["last"] or "")[:10]
            _days = None
            if _lo and _hi:
                try:
                    _days = (date.fromisoformat(_hi) - date.fromisoformat(_lo)).days + 1
                except ValueError:
                    _days = None
            _per = f"{_r['n'] / _days:.0f}" if _days else "-"
            _total += _r["n"]
            if not _r["n"]:
                _empty.append(_r["label"])
            _lines.append(f"| {_r['label']} (`{_r['table']}`) | {_r['n']:,} | {_lo or '-'} | "
                          f"{_hi or '-'} | {_days or '-'} | {_per} |")
        keeping = ui.section(
            "Is it keeping the history?",
            mo.md(f"**{len(retention)} tables, {_total:,} rows in all.**"
                  + (f" {len(_empty)} still empty: {', '.join(_empty)}." if _empty else
                     " None of them is empty.")),
            verdict=ui.badge("good" if not _empty else "unknown",
                             f"All {len(retention)} tables hold rows" if not _empty else
                             f"{len(_empty)} of {len(retention)} tables are still empty",
                             "every table holding at least one row"),
            how_to_read=(
                "Open the numbers below for one row per table: how many rows it holds, the oldest "
                "and newest entry, and the implied rows per day.\n\n"
                "Nothing in this system deletes history by itself. Bars and forecasts are "
                "append-only, and only `forecast.py backtest --rebuild` removes rows - backtest "
                "forecasts and backfilled paths, never a ledger entry or a live vintage. So the "
                "thing to watch is not the size but **change in the wrong direction**: an *oldest* "
                "date that moves forward between visits, or a row count that falls."),
            good=("Row counts rising and the oldest dates standing still. That is an append-only "
                  "history behaving as designed, and it is what makes the evidence pages' sample "
                  "sizes mean anything - they are counting a record that has not been edited."),
            bad=("An oldest date that has moved forward, or a count lower than last time. Something "
                 "deleted data: a rebuild, a restored database, or a file copied from another "
                 "machine. Every out-of-sample claim on the Results pages rests on this history "
                 "being untouched, so this is the most quietly damaging failure on the page."),
            unclear=("Empty tables early on - a fresh install has no ledger entries and no fitted "
                     "models until a live run has happened. Rows per day is also only meaningful "
                     "for tables written on a schedule; for the ledger it is an average over a "
                     "period that includes days with nothing to record."),
            numbers=mo.md("\n".join(_lines)),
        )
    keeping
    return (retention,)


@app.cell
def _(STOCKS, ago, mo, newest, ui):
    # What has changed lately, on the stocks side.
    if not STOCKS:
        changes = mo.md("")
    else:
        _rows = [
            ("newest daily bar", newest("stocks", "SELECT max(date) FROM bars_1d")),
            ("last collector job finished",
             newest("stocks", "SELECT max(finished_at) FROM collector_runs")),
            ("last forecast issued", newest("stocks", "SELECT max(issued_at) FROM forecasts")),
            ("last score written", newest("stocks", "SELECT max(evaluated_at) FROM forecast_evals")),
            ("last champion change", newest("stocks", "SELECT max(changed_at) FROM champion_history")),
            ("last model refit", newest("stocks", "SELECT max(fitted_at) FROM model_params")),
            ("last suggestion stored", newest("stocks", "SELECT max(issued_at) FROM suggestions")),
            ("last ledger entry", newest("stocks", "SELECT max(recorded_at) FROM paper_trades")),
        ]
        _never = [w for w, _when in _rows if not _when]
        _lines = ["| What | When | How long ago |", "|---|---|---|"]
        for _what, _when in _rows:
            _lines.append(f"| {_what} | {str(_when)[:19] if _when else 'never'} | {ago(_when)} |")
        changes = ui.section(
            "What changed last",
            mo.md("\n".join(f"- **{_w}**: {ago(_when)}" for _w, _when in _rows[:4])
                  + "\n\nThe rest are in the numbers below."),
            verdict=ui.badge("good" if not _never else "unknown",
                             "Every one of these has happened at least once" if not _never else
                             f"{len(_never)} of {len(_rows)} have never happened: "
                             f"{', '.join(_never)}",
                             "each event having happened at least once"),
            how_to_read=(
                "The last time each kind of event happened, newest first. This is the same "
                "information as the strip at the top of the page, broken out by event rather than "
                "by part, which is the more useful shape when something has gone wrong and you are "
                "working out how far back it started.\n\n"
                "Read it as a chain: a bar arrives, a forecast is issued from it, a score is written "
                "when the target day lands, a champion may change, a suggestion is stored. A gap "
                "part-way along the chain localises the fault better than the strip can."),
            good=("The first four within about a day of each other. That is the nightly chain having "
                  "run end to end: bars in, forecast out, score written, suggestion stored."),
            bad=("A recent bar with a much older forecast. The collector is working and the "
                 "forecaster is not, which is the most common single failure here and the one the "
                 "strip at the top can take a day to show as red."),
            unclear=("'never' on champion changes or model refits on a young install - neither "
                     "happens until there is enough history, and a champion change in particular "
                     "may legitimately never have occurred."),
            numbers=mo.md("\n".join(_lines)),
        )
    changes
    return


@app.cell
def _(Path, collector_base, mo, script_db, sqlite3, ui):
    # The last collector runs, with failures called out: this is where a broken night shows first.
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
            _ok = ("ok" if _r["success"]
                   else "**failed**: " + " ".join(str(_r["error"] or "").split())[:80])
            _lines.append(f"| {_r['job']} | {str(_r['started_at'])[:16]} | {_took} | "
                          f"{_r['rows_written'] if _r['rows_written'] is not None else '-'} | "
                          f"{_ok} |")
        _failed = [r for r in runs if not r["success"]]
        _strip = [("bad" if not _r["success"] else "good", str(_r["job"]),
                   f"{str(_r['started_at'])[:16]} · "
                   + ("ok" if _r["success"]
                      else " ".join(str(_r["error"] or "").split())[:70]))
                  for _r in runs[:6]]
        recent = ui.section(
            "The last 20 collector runs",
            ui.status_strip(_strip),
            verdict=ui.badge("bad" if _failed else "good",
                             f"{len(_failed)} of the last {len(runs)} runs failed" if _failed else
                             f"All of the last {len(runs)} runs finished cleanly",
                             "every run finishing cleanly"),
            how_to_read=(
                "The six most recent runs as a strip, with all twenty in the numbers below. Each "
                "row is one collector job: when it started, and either 'ok' or the start of its "
                "error text.\n\n"
                "This is the first place a broken night shows up, and it is more precise than the "
                "freshness strip at the top of the page: a job that fails immediately leaves the "
                "last *successful* write old, but it leaves a failure row here straight away. The "
                "full error and traceback are in `logs/`."),
            good=("Every row green, with the same jobs appearing on a regular rhythm. Rows written "
                  "in the numbers below should be non-zero on a trading day and may well be zero at "
                  "a weekend, which is correct rather than a fault."),
            bad=("The same job failing repeatedly. One failure is usually the network or Yahoo "
                 "rate-limiting and will clear by itself; the same error three nights running is a "
                 "real fault, and the error text here is where to start."),
            unclear=("A single failure among successes, or a job that has not run recently enough to "
                     "appear in the last twenty at all. Twenty runs is a short window on a busy box, "
                     "so absence from this list is not evidence of anything."),
            numbers=mo.md("\n".join(_lines)),
        )
    recent
    return


@app.cell
def _(dbs, mo, ui):
    # The task scripts: what has been run from the page, and when. Counts and outcomes only.
    _task = [d for d in dbs if d["runs"] is not None]
    if not _task:
        tasks = mo.md("")
    else:
        _lines = ["| Script | Runs | Failures | Last run | Last success | Size |",
                  "|---|---|---|---|---|---|"]
        for _d in sorted(_task, key=lambda d: str(d["last_run"] or ""), reverse=True):
            _lines.append(f"| {_d['name']} | {_d['runs']} | {_d['failures']} | "
                          f"{str(_d['last_run'] or 'never')[:16]} | "
                          f"{str(_d['last_ok'] or 'never')[:16]} | {_d['mb']:.1f} MB |")
        _broken = [d for d in _task if d["failures"]]
        tasks = ui.section(
            "Task scripts, from their own databases",
            mo.md(f"**{len(_task)} script(s)** with a run history, "
                  f"{sum(d['runs'] for d in _task):,} runs in all"
                  + (f", {sum(d['failures'] for d in _task)} of them failed."
                     if _broken else ", none of which failed.")),
            verdict=ui.badge("good" if not _broken else "warn",
                             "No task script has ever failed" if not _broken else
                             f"{len(_broken)} script(s) have a failure on record: "
                             f"{', '.join(d['name'] for d in _broken)}",
                             "no failed run on record"),
            how_to_read=(
                "One database per script in `data/`, written by `run_script.py` on every run. The "
                "numbers below give each script's run count, failures, and when it last ran and "
                "last succeeded.\n\n"
                "Parameters and results are stored in those databases too, and this page "
                "deliberately shows only counts, times and whether a run worked - use the "
                "`db_report` script on the control panel for one script's detail. A failure count "
                "here is cumulative and never resets, so an old failure stays visible forever; the "
                "pair to compare is **last run** against **last success**."),
            good=("Last run and last success on the same timestamp for every script. That means "
                  "whatever failed in the past is not failing now, which is what the cumulative "
                  "failure count cannot tell you on its own."),
            bad=("A last run much newer than its last success. That script is failing every time it "
                 "is invoked now, and the cumulative count will keep climbing. The page it is run "
                 "from shows the error; `db_report` shows the history."),
            unclear=("A script with one or two runs. The failure count is cumulative over the whole "
                     "life of the database, so a script tried once, long ago, during setup, looks "
                     "the same as one failing today until you compare the two timestamps."),
            numbers=mo.md("\n".join(_lines)),
        )
    tasks
    return


@app.cell
def _(Path, collector_base, health_metrics, mo, script_db, sqlite3, ui):
    # The Pi itself, from the newest health sample. The writer is utils/health_metrics: table
    # `health`, columns taken_at / cpu_temp_c / load_1m / mem_used_pct / disk_used_pct / uptime_h.
    _path = Path(script_db.DATA_DIR) / "pulse_monitor.db"
    sample, worst = None, None
    if _path.exists():
        try:
            _conn = collector_base.connect_ro(_path)
            try:
                sample = _conn.execute(
                    "SELECT * FROM health ORDER BY taken_at DESC LIMIT 1").fetchone()
                worst = _conn.execute(
                    "SELECT max(cpu_temp_c) AS temp, max(load_1m) AS load, "
                    "max(mem_used_pct) AS mem, max(disk_used_pct) AS disk, count(*) AS n "
                    "FROM health WHERE taken_at >= datetime('now', '-1 day')").fetchone()
            finally:
                _conn.close()
        except sqlite3.Error:
            sample = None
    if sample is None:
        health = ui.missing("No Pi health samples yet. They come from `pulse-sample.timer`, every "
                            "five minutes, into `data/pulse_monitor.db`.")
    else:
        _have = set(sample.keys())
        _temp = sample["cpu_temp_c"] if "cpu_temp_c" in _have else None
        _disk = sample["disk_used_pct"] if "disk_used_pct" in _have else None
        _max_t = health_metrics.DEFAULT_MAX_TEMP_C
        _min_free = health_metrics.DEFAULT_MIN_FREE_DISK_PCT

        def _num(value, unit="", digits=1):
            return "-" if value is None else f"{value:.{digits}f}{unit}"

        # Only temperature and disk carry a state: those are the two limits the repo has decided
        # (health_metrics.find_warnings). Load and memory are shown without one rather than
        # inventing a threshold this page would then enforce alone.
        _rows = []
        if _temp is not None:
            _rows.append(("good" if _temp <= _max_t else "bad", "CPU temperature",
                          f"{_num(_temp, ' C')} · limit {_max_t:g} C"))
        if _disk is not None:
            _free = 100 - _disk
            _rows.append(("good" if _free >= _min_free else "bad", "Disk",
                          f"{_num(_disk, '% used')}, {_free:.1f}% free · limit "
                          f"{_min_free:g}% free"))
        for _key, _label, _unit in (("load_1m", "Load (1 min)", ""),
                                    ("mem_used_pct", "Memory used", "%"),
                                    ("uptime_h", "Uptime", " h")):
            if _key in _have and sample[_key] is not None:
                _rows.append(("unknown", _label, f"{_num(sample[_key], _unit)} · no limit set"))
        if "throttled" in _have and sample["throttled"] is not None:
            _thr = int(sample["throttled"])
            _rows.append(("good" if _thr == 0 else "bad", "Throttling",
                          "never throttled" if _thr == 0 else
                          f"flag {_thr}: the Pi has been throttled · wants a better supply or "
                          f"cooling"))

        _keys = {"cpu_temp_c": ("CPU temperature", " C"), "load_1m": ("Load (1 min)", ""),
                 "mem_used_pct": ("Memory used", "%"), "disk_used_pct": ("Disk used", "%"),
                 "uptime_h": ("Uptime", " h")}
        _worst_of = {"cpu_temp_c": "temp", "load_1m": "load", "mem_used_pct": "mem",
                     "disk_used_pct": "disk"}
        _lines = ["| Reading | Now | Worst in 24h |", "|---|---|---|"]
        for _k, (_label, _unit) in _keys.items():
            if _k not in _have:
                continue
            _w = worst[_worst_of[_k]] if worst and _k in _worst_of else None
            _lines.append(f"| {_label} | {_num(sample[_k], _unit)} | {_num(_w, _unit)} |")
        _n = worst["n"] if worst else 0
        _hot = [r for r in _rows if r[0] == "bad"]
        health = ui.section(
            f"The Pi itself, {str(sample['taken_at'])[:19]}",
            ui.status_strip(_rows),
            verdict=ui.badge("bad" if _hot else "good",
                             f"{', '.join(r[1] for r in _hot)} past its limit" if _hot else
                             f"CPU temperature and disk both inside their limits "
                             f"({_max_t:g} C, {_min_free:g}% free)",
                             f"{_max_t:g} C and {_min_free:g}% free disk"),
            how_to_read=(
                f"The newest health sample. **Only CPU temperature and disk carry a verdict**, "
                f"because they are the only two the repo has decided a limit for - "
                f"{_max_t:g} C and {_min_free:g}% free, from `utils/health_metrics.py`, the same "
                f"numbers the monitor itself warns on. Load, memory and uptime are shown grey and "
                f"marked 'no limit set': a threshold invented here would make this page disagree "
                f"with the monitor.\n\n"
                f"The numbers below add the worst value in the last 24 hours, which matters more "
                f"than the current reading - a Pi that touched {_max_t:g} C at 3am and is cool now "
                f"still throttled at 3am."),
            good=("Everything green, and a 24-hour worst case in the numbers that is not far above "
                  "the current reading. A steady box with headroom is one whose timers will keep "
                  "firing, which is what every other page on this server depends on."),
            bad=("A red temperature or disk row, or any throttling flag. Throttling in particular "
                 "means jobs ran slower than they should have and may have timed out; a full disk "
                 "stops the databases being written at all, which would show as everything going "
                 "stale at once on the strip at the top."),
            unclear=(f"A sample count well under 288 in the numbers below - that is a full day at "
                     f"one every five minutes, so fewer means the Pi was off or the timer was not "
                     f"running. Currently {_n}. A single sample also says nothing about trend; the "
                     f"*Pi health* page charts these over time."),
            numbers=mo.md("\n".join(_lines)
                          + f"\n\n{_n} sample(s) in the last 24 hours (288 is a full day at one "
                            f"every five minutes)."),
        )
    health
    return


@app.cell
def _(data_dir, ui):
    ui.foot(
        f"""
        Every database in `{data_dir}`, opened read-only and never written: the per-script run
        histories (`runs` table, written by `run_script.py`), the Pi health samples (`health` table in
        `pulse_monitor.db`, written by `utils/health_metrics.store_snapshot`) and, when the stocks
        subsystem is installed, `stocks.db`.

        Freshness windows are set in this notebook, one per part. The Pi limits come from
        `utils/health_metrics.py` so that this page and the monitor cannot disagree. Nothing here
        asks systemd whether a unit is enabled - the control panel's own badges do that.
        """,
        see_also=("system/pulse", "evidence/backtest", "results/headline"),
    )
    return


if __name__ == "__main__":
    app.run()
