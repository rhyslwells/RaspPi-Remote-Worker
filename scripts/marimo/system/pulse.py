# How to run this notebook (from the repo root; needs the notebooks extra):
#
#   Edit it (code and output, opens a browser):
#       uv run --extra notebooks marimo edit scripts/marimo/system/pulse.py
#
#   Run it as an app, read-only, like the control panel's Marimo tab shows it:
#       uv run --extra notebooks marimo run scripts/marimo/system/pulse.py
#
#   Or serve every notebook in this folder, as the Pi does (http://127.0.0.1:2718/nb/system/pulse/):
#       uv run --extra notebooks python tools/dev.py notebooks
#
# It reads data/pulse_monitor.db read-only. On a laptop that file only exists if you have
# run pulse_monitor.py locally; otherwise the page says "No samples yet".
#
# The title and description on the control panel card come from the first mo.md cell below, which
# must stay a plain string literal: an f-string is invisible to the parser that reads it, and two
# tests in tests/test_notebooks.py pin the title and the two names in that text.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Pi health",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys
    from datetime import datetime, timedelta

    import marimo as mo
    import plotly.graph_objects as go

    # The notebooks live in scripts/marimo/<folder>/; the shared code (utils/) is two levels up.
    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from utils import collector_base, health_metrics, script_db
    from utils import notebook_ui as ui

    return collector_base, datetime, go, health_metrics, mo, script_db, timedelta, ui


@app.cell
def _(mo):
    mo.md("""
    # Pi health

    Samples taken by `pulse-sample.timer` (every 5 minutes), read from
    `data/pulse_monitor.db`. Shows how hot the Pi ran, how busy it was and how full its disk is
    getting, over a window you choose. This page only reads; it never writes.
    """)
    return


@app.cell
def _(mo):
    window = mo.ui.dropdown(
        options={"Last hour": 1, "Last 6 hours": 6, "Last 24 hours": 24, "Last 7 days": 168},
        value="Last 24 hours",
        label="Range",
    )
    window
    return (window,)


@app.cell
def _(collector_base, datetime, script_db, timedelta, window):
    # Read-only connection (mode=ro). A missing database is a normal state on a fresh Pi.
    rows = []
    problem = None
    db_file = script_db.db_path("pulse_monitor")
    if not db_file.exists():
        problem = "No samples yet: data/pulse_monitor.db does not exist."
    else:
        since = (datetime.now() - timedelta(hours=window.value)).strftime("%Y-%m-%d %H:%M:%S")
        conn = collector_base.connect_ro(db_file)
        try:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT taken_at, cpu_temp_c, load_1m, mem_used_pct, disk_used_pct "
                    "FROM health WHERE taken_at >= ? ORDER BY taken_at",
                    (since,),
                )
            ]
        except Exception as exc:  # no health table yet, or the file is mid-write
            problem = f"Could not read the samples: {exc}"
        finally:
            conn.close()
        if not rows and problem is None:
            problem = "No samples in this range."
    return problem, rows


@app.cell
def _(health_metrics, mo, problem, rows, ui, window):
    # The page's own question: has the Pi stayed inside its limits over this window?
    if problem:
        answer = mo.md("")
    else:
        _max_t = health_metrics.DEFAULT_MAX_TEMP_C
        _min_free = health_metrics.DEFAULT_MIN_FREE_DISK_PCT
        _rule = f"{_max_t:g} C and {_min_free:g}% free disk, throughout the window"
        _temps = [r["cpu_temp_c"] for r in rows if r["cpu_temp_c"] is not None]
        _disks = [r["disk_used_pct"] for r in rows if r["disk_used_pct"] is not None]
        _hot = [t for t in _temps if t > _max_t]
        _full = [d for d in _disks if 100 - d < _min_free]
        # One sample every five minutes, so the window's expected count is a real check.
        _expected = max(1, round(window.value * 12))
        _share = len(rows) / _expected
        _parts = []
        if _hot:
            _parts.append(f"{len(_hot)} sample(s) above {_max_t:g} C, peaking at {max(_temps):.1f} C")
        if _full:
            _parts.append(f"disk fell below {_min_free:g}% free")
        if _parts:
            answer = ui.answer("bad", "The Pi went outside its limits: " + ", and ".join(_parts),
                               _rule)
        elif _share < 0.6:
            answer = ui.answer("warn", f"Nothing went past a limit, but only {len(rows)} of about "
                                       f"{_expected} expected samples are here: the Pi was off or "
                                       f"the timer was not running for part of this window", _rule)
        else:
            answer = ui.answer("good", f"The Pi stayed inside both limits across all {len(rows)} "
                                       f"samples"
                                       + (f", peaking at {max(_temps):.1f} C" if _temps else ""),
                               _rule)
    answer
    return


@app.cell
def _(health_metrics, ui):
    ui.about(
        f"""
        **The question.** Has this Pi been healthy over the last few hours or days - not just at this
        instant?

        **The decision it informs.** Whether the box is the reason something else misbehaved. A Pi
        that throttles at 3am runs its nightly jobs slowly, and a job that runs slowly can time out;
        a disk filling up stops every database being written. Both show here as a shape over time,
        and neither is visible from a single reading.

        **Where the samples come from.** `pulse-sample.timer` runs `pulse_monitor.py` every five
        minutes, which writes one row to the `health` table in `data/pulse_monitor.db`. So a full day
        is about 288 samples. **A gappy chart is itself a finding**: it means the Pi was off, or the
        timer was not running, and that is often more interesting than the readings.

        **The two limits.** {health_metrics.DEFAULT_MAX_TEMP_C:g}C for CPU temperature and
        {health_metrics.DEFAULT_MIN_FREE_DISK_PCT:g}% free disk, taken from
        `utils/health_metrics.py` - the same constants the monitor itself warns on, so this page
        cannot disagree with it. Load and memory have **no decided limit**, so they are charted
        without a verdict rather than being held to a number invented here.

        **How to read load on a Pi.** Load is the number of processes wanting the CPU, so what counts
        as high depends on how many cores the board has: on a 4-core Pi, a load of 4 means fully busy
        rather than overloaded. That is exactly why no threshold is set for it.

        **The limit to keep in mind.** These are samples, not a continuous recording. A spike lasting
        under five minutes can fall entirely between two samples and never appear here, so a quiet
        chart is weaker evidence than a noisy one is.
        """
    )
    return


@app.cell
def _(go, health_metrics, mo, problem, rows, ui, window):
    # Three sections rather than four charts: temperature and disk have decided limits and so
    # carry verdicts, while load and memory share a section with none.
    if problem:
        view = ui.missing(problem)
    else:
        _max_t = health_metrics.DEFAULT_MAX_TEMP_C
        _min_free = health_metrics.DEFAULT_MIN_FREE_DISK_PCT
        _when = [r["taken_at"] for r in rows]
        _expected = max(1, round(window.value * 12))

        def _line(key, name, colour):
            _pts = [(r["taken_at"], r[key]) for r in rows if r[key] is not None]
            return go.Scatter(x=[p[0] for p in _pts], y=[p[1] for p in _pts], mode="lines",
                              name=name, line=dict(color=colour, width=2),
                              hovertemplate="%{x}<br>%{y:.1f}<extra>" + name + "</extra>")

        _temps = [r["cpu_temp_c"] for r in rows if r["cpu_temp_c"] is not None]
        _fig_t = go.Figure(_line("cpu_temp_c", "CPU temperature", ui.PALETTE[0]))
        _fig_t.add_hline(y=_max_t, line_color=ui.STATUS["bad"], line_dash="dot",
                         annotation_text=f"limit {_max_t:g} C", annotation_position="top left")
        _fig_t.update_layout(yaxis_title="deg C")
        _hot = [t for t in _temps if t > _max_t]
        temp = ui.section(
            "CPU temperature",
            ui.figure(_fig_t, height=260, legend=False),
            verdict=ui.badge("bad" if _hot else "good",
                             f"{len(_hot)} of {len(_temps)} samples above {_max_t:g} C, peaking at "
                             f"{max(_temps):.1f} C" if _hot else
                             f"Never above {_max_t:g} C; peak {max(_temps):.1f} C"
                             if _temps else "No temperature readings in this window",
                             f"{_max_t:g} C"),
            how_to_read=(
                f"CPU temperature over the window, with the dotted line at the "
                f"{_max_t:g}C the monitor warns on.\n\n"
                f"Expect a sawtooth: the line climbs while a job runs and falls back between jobs. "
                f"That rhythm is a healthy Pi doing its work. What matters is the **peaks**, not the "
                f"average, because throttling is decided instant by instant - and a Pi that "
                f"throttles runs its jobs slowly, which is how a nightly task quietly starts timing "
                f"out."),
            good=("Peaks well clear of the dotted line with visible dips between them. Headroom "
                  "here is what keeps the timers firing on schedule, and the dips confirm the "
                  "board is actually shedding heat rather than sitting at a plateau."),
            bad=("The line pressed against the dotted limit, or a flat top - a flat top is the "
                 "signature of thermal throttling, because the chip is holding itself at a "
                 "ceiling rather than getting hotter. Either means the Pi needs better airflow or "
                 "a heatsink, and that jobs have been running slower than they should."),
            unclear=("A short window with few samples, or gaps in the line. A spike shorter than "
                     "five minutes can fall between two samples and never appear, so a clean chart "
                     "over an hour says much less than a clean chart over a week."),
        )

        _disks = [r["disk_used_pct"] for r in rows if r["disk_used_pct"] is not None]
        _fig_d = go.Figure(_line("disk_used_pct", "Disk used", ui.PALETTE[0]))
        _fig_d.add_hline(y=100 - _min_free, line_color=ui.STATUS["bad"], line_dash="dot",
                         annotation_text=f"limit {100 - _min_free:g}% used",
                         annotation_position="top left")
        _fig_d.update_layout(yaxis_title="% used")
        _full = [d for d in _disks if 100 - d < _min_free]
        _drift = (_disks[-1] - _disks[0]) if len(_disks) > 1 else 0.0
        disk = ui.section(
            "Disk",
            ui.figure(_fig_d, height=240, legend=False),
            verdict=ui.badge("bad" if _full else "good",
                             f"Free space fell below {_min_free:g}%" if _full else
                             f"{100 - _disks[-1]:.1f}% free, "
                             f"{'up' if _drift < 0 else 'down'} {abs(_drift):.2f} points over the "
                             f"window" if _disks else "No disk readings in this window",
                             f"{_min_free:g}% free"),
            how_to_read=(
                f"Share of the disk in use, with the dotted line at the point the monitor warns - "
                f"{100 - _min_free:g}% used, which is {_min_free:g}% free.\n\n"
                f"The level matters far less than the **slope**. This line should be almost flat: "
                f"the databases grow slowly and nothing else should be accumulating. A steady climb "
                f"over a week, even far from the limit, is the thing to catch, because it tells you "
                f"when the disk will fill rather than that it already has."),
            good=("A flat line. Nothing is accumulating faster than expected, and the free space "
                  "you have is the free space you will still have next month."),
            bad=("A visible upward slope. Extrapolate it: a tenth of a point a day is a month of "
                 "headroom from 97%. Logs are the usual culprit, then the hourly bars table. A full "
                 "disk stops every database being written, which appears on *is everything still "
                 "running?* as every part going stale at once."),
            unclear=("A window too short to show a slope - an hour of samples cannot distinguish "
                     "flat from slowly climbing. Use the 7 day range for this one chart; it is the "
                     "only reading here where the trend matters more than the current value."),
        )

        _fig_lm = go.Figure()
        _fig_lm.add_trace(_line("load_1m", "load (1 min)", ui.PALETTE[0]))
        _fig_lm.add_trace(_line("mem_used_pct", "memory used %", ui.PALETTE[1]))
        _fig_lm.update_layout(yaxis_title="load / % used")
        _loads = [r["load_1m"] for r in rows if r["load_1m"] is not None]
        _mems = [r["mem_used_pct"] for r in rows if r["mem_used_pct"] is not None]
        busy = ui.section(
            "Load and memory",
            ui.figure(_fig_lm, height=260),
            verdict=ui.badge("unknown",
                             f"Load peaked at {max(_loads):.2f}, memory at {max(_mems):.0f}%"
                             if _loads and _mems else "No load or memory readings in this window",
                             "no limit decided for either"),
            how_to_read=(
                "Load and memory share an axis, which is a liberty - they are different units - but "
                "they move together on this box and the point is the shape rather than the "
                "values.\n\n"
                "**Neither carries a verdict**, deliberately: the repo has decided limits for "
                "temperature and disk only, and a threshold invented on this page would make it "
                "disagree with the monitor that actually raises warnings. Load is processes waiting "
                "for the CPU, so on a 4-core Pi a load of 4 is fully busy rather than overloaded."),
            good=("Load spiking during jobs and dropping back to near zero between them, with "
                  "memory on a steady plateau. That is a box with spare capacity: the work finishes "
                  "and the machine goes quiet again."),
            bad=("Load that never returns to baseline, or memory climbing without ever falling. "
                 "A permanently raised load means something is stuck in a loop; memory that only "
                 "goes up is a leak, and on a Pi it ends with the kernel killing whichever process "
                 "asks for memory next - which may not be the one at fault."),
            unclear=("Memory sitting near a high but constant figure. Linux uses free memory for "
                     "cache by design, so a high percentage is not itself a problem; the shape over "
                     "time is the only thing worth reading here."),
        )
        view = mo.vstack([
            mo.md(f"Latest sample: **{rows[-1]['taken_at']}** - {len(rows)} samples in range, "
                  f"against about {_expected} expected at one every five minutes."),
            temp, disk, busy,
        ])
    view
    return


@app.cell
def _(health_metrics, ui):
    ui.foot(
        f"""
        `data/pulse_monitor.db`, read-only: the `health` table, one row per sample, written by
        `utils/health_metrics.store_snapshot` from `pulse_monitor.py` on `pulse-sample.timer` every
        five minutes. Columns: `taken_at`, `cpu_temp_c`, `load_1m`, `mem_used_pct`, `disk_used_pct`,
        `uptime_h`, `throttled`.

        The limits shown are `DEFAULT_MAX_TEMP_C` ({health_metrics.DEFAULT_MAX_TEMP_C:g}C) and
        `DEFAULT_MIN_FREE_DISK_PCT` ({health_metrics.DEFAULT_MIN_FREE_DISK_PCT:g}%) from
        `utils/health_metrics.py`; the task script takes them as parameters, so a run with different
        values would warn on its own numbers rather than these.

        Every reading is from the host running this notebook, which on a laptop is a copy and not
        the Pi.
        """,
        see_also=("system/status",),
    )
    return


if __name__ == "__main__":
    app.run()
