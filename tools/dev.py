#!/usr/bin/env python3
"""
Run one of the apps locally with hot reload, for trying changes on the laptop.

    python tools/dev.py control                 # web UI, http://127.0.0.1:8051
    python tools/dev.py control --sheet-log     # ...also write finished runs to the Sheet Log tab
    python tools/dev.py grid                    # grid dashboard, http://127.0.0.1:8050
    python tools/dev.py stocks                  # stocks dashboard, http://127.0.0.1:8052
    python tools/dev.py notebooks               # marimo notebooks, http://127.0.0.1:2718/nb/<name>/

Run it from the repo root. Everything listens on localhost only.

control: runs the real scripts in scripts/ on THIS machine and records into the real
    data/ folder, exactly as the Pi does. On a laptop restart_pi does nothing (Linux
    only), git_pull_update really runs `git pull --ff-only` here (it asks first), and
    most pulse_monitor readings show n/a on Windows. Nothing is written to the Google
    Sheet unless you add --sheet-log; test_connection still signs in to the Sheet (read
    only), because that is what it tests.

grid, stocks: use the real database in data/ (grid.db, stocks.db). There is no demo
    data; if the database is missing the dashboard says so. Fill the real databases with:
        python scripts/grid/collect.py backfill --from 2026-10-16 --to 2026-11-15
        python scripts/stocks/collect.py fetch
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

DASHBOARDS = {
    # name: (database env var, database file, port, dashboard module)
    "grid": ("GRID_DB", "grid.db", 8050, "grid.dashboard.app"),
    "stocks": ("STOCKS_DB", "stocks.db", 8052, "stocks.dashboard.app"),
}


def run_control(args) -> int:
    # "0" means: never contact the Sheet from the web UI or from pulse_monitor.
    os.environ["PI_CONTROL_SHEET_LOG"] = "1" if args.sheet_log else "0"
    print("Real scripts, real data/ folder. Sheet writes:", "ON" if args.sheet_log else "off")

    import uvicorn

    uvicorn.run(
        "web.app:app",
        host="127.0.0.1",  # local only, always
        port=args.port or 8051,
        reload=True,
        reload_dirs=[str(SCRIPTS / "web")],
        app_dir=str(SCRIPTS),
    )
    return 0


def run_notebooks(args) -> int:
    # Needs the notebooks extra (uv sync --extra notebooks). Read-only apps; run it next
    # to `control` and the Notebooks tabs on the page work. The pulse notebook reads the
    # real data/pulse_monitor.db when it exists.
    sys.path.insert(0, str(SCRIPTS))
    import uvicorn
    from web import notebooks

    print("Notebooks:", ", ".join(n["name"] for n in notebooks.list_notebooks()) or "(none)")
    uvicorn.run(notebooks.build_app(), host="127.0.0.1", port=args.port or notebooks.PORT)
    return 0


def run_dashboard(name: str, args) -> int:
    env_var, db_name, default_port, app_module = DASHBOARDS[name]
    sys.path.insert(0, str(SCRIPTS))

    # The real database in data/ (or the path in the env var, if you set it yourself).
    if name == "stocks" and not os.environ.get(env_var) and (ROOT / "data" / db_name).exists():
        # The dashboard opens the database read-only and never migrates it, so a
        # database collected before the forecast tables existed would fail every
        # forecast query. Opening it writable once applies any missing (additive)
        # migrations.
        from stocks.collector import db

        db.connect().close()

    app = __import__(app_module, fromlist=["app"]).app
    print(f"Using database: {os.environ.get(env_var) or f'data/{db_name}'}")
    app.run(debug=True, host="127.0.0.1", port=args.port or default_port)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run an app locally with hot reload.")
    parser.add_argument("app", choices=["control", "notebooks", *DASHBOARDS])
    parser.add_argument("--port", type=int, help="override the default port")
    parser.add_argument("--sheet-log", action="store_true",
                        help="control only: write finished runs (and samples) to the Sheet")
    args = parser.parse_args()
    if args.app == "control":
        return run_control(args)
    if args.app == "notebooks":
        return run_notebooks(args)
    return run_dashboard(args.app, args)


if __name__ == "__main__":
    sys.exit(main())
