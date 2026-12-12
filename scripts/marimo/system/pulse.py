# How to run this notebook (from the repo root; needs the notebooks extra):
#
#   Edit it (code and output, opens a browser):
#       uv run --extra notebooks marimo edit scripts/marimo/system/pulse.py
#
#   Run it as an app, read-only, like the control panel's Marimo tab shows it:
#       uv run --extra notebooks marimo run scripts/marimo/system/pulse.py
#
#   Or serve every notebook in this folder, as the Pi does (http://127.0.0.1:2718/nb/pulse/):
#       uv run --extra notebooks python tools/dev.py notebooks
#
# It reads data/pulse_monitor.db read-only. On a laptop that file only exists if you have
# run pulse_monitor.py locally; otherwise the page says "No samples yet".
# The title and description on the control panel card come from the first mo.md cell below.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys
    from datetime import datetime, timedelta

    import marimo as mo
    import plotly.graph_objects as go

    # The notebooks live in scripts/marimo/<folder>/; the shared code (utils/) is two levels up, in scripts/.
    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from utils import collector_base, script_db

    return collector_base, datetime, go, mo, script_db, timedelta


@app.cell
def _(mo):
    mo.md("""
    # Pi health

    Samples taken by `pulse-sample.timer` (every 5 minutes), read from
    `data/pulse_monitor.db`. This page only reads; it never writes.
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
def _(go, mo, problem, rows):
    def chart(title, key, unit):
        points = [(r["taken_at"], r[key]) for r in rows if r[key] is not None]
        fig = go.Figure(go.Scatter(x=[p[0] for p in points], y=[p[1] for p in points], mode="lines"))
        fig.update_layout(
            title=title,
            yaxis_title=unit,
            height=240,
            margin=dict(l=40, r=10, t=40, b=30),
        )
        return mo.as_html(fig)

    if problem:
        view = mo.callout(mo.md(problem), kind="warn")
    else:
        last = rows[-1]
        view = mo.vstack(
            [
                mo.md(f"Latest sample: **{last['taken_at']}** ({len(rows)} in range)"),
                chart("CPU temperature", "cpu_temp_c", "deg C"),
                chart("Load (1 min)", "load_1m", "load"),
                chart("Memory used", "mem_used_pct", "%"),
                chart("Disk used", "disk_used_pct", "%"),
            ]
        )
    view
    return


if __name__ == "__main__":
    app.run()
