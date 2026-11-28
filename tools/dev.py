#!/usr/bin/env python3
"""
Run one of the apps locally with hot reload, for trying changes on the laptop.

    python tools/dev.py control                 # web UI, http://127.0.0.1:8051
    python tools/dev.py control --sheet-log     # ...also write finished runs to the Sheet Log tab
    python tools/dev.py grid [--demo|--reseed]  # grid dashboard, http://127.0.0.1:8050
    python tools/dev.py stocks [--demo|--reseed]  # stocks dashboard, http://127.0.0.1:8052
    python tools/dev.py notebooks               # marimo notebooks, http://127.0.0.1:2718/nb/<name>/

Run it from the repo root. Everything listens on localhost only.

control: runs the real scripts in scripts/ on THIS machine and records into the real
    data/ folder, exactly as the Pi does. On a laptop restart_pi does nothing (Linux
    only), git_pull_update really runs `git pull --ff-only` here (it asks first), and
    most pulse_monitor readings show n/a on Windows. Nothing is written to the Google
    Sheet unless you add --sheet-log; test_connection still signs in to the Sheet (read
    only), because that is what it tests.

grid, stocks: use the real database in data/ (grid.db, stocks.db) when it exists. With
    --demo (or when there is no real database) a synthetic demo database is used,
    seeded automatically if missing; --reseed rebuilds it first (and implies --demo).
    Fill the real databases with:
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
    # name: (database env var, real file, demo file, port, module with seed_demo, dashboard module)
    "grid": ("GRID_DB", "grid.db", "grid_demo.db", 8050, "grid", "grid.dashboard.app"),
    "stocks": ("STOCKS_DB", "stocks.db", "stocks_demo.db", 8052, "stocks", "stocks.dashboard.app"),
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
    env_var, real_name, demo_name, default_port, package, app_module = DASHBOARDS[name]
    sys.path.insert(0, str(SCRIPTS))

    use_real = not (args.demo or args.reseed) and (ROOT / "data" / real_name).exists()
    seeded_marker = f"{name.upper()}_DEBUG_SEEDED"
    if use_real:
        os.environ.pop(env_var, None)
        if name == "stocks":
            # The dashboard opens the database read-only and never migrates it, so a
            # database collected before the forecast tables existed would fail every
            # forecast query. Opening it writable once applies any missing (additive)
            # migrations.
            from stocks.collector import db

            db.connect().close()
    else:
        demo = ROOT / "data" / demo_name
        os.environ[env_var] = str(demo)
        # The reloader restarts this script on every edit; the marker stops each
        # restart from reseeding.
        if (args.reseed or not demo.exists()) and not os.environ.get(seeded_marker):
            seed_demo = __import__(f"{package}.seed_demo", fromlist=["main"])
            original_argv = sys.argv
            sys.argv = [sys.argv[0]]  # seed_demo has its own arguments
            seed_demo.main()
            sys.argv = original_argv
            os.environ[seeded_marker] = "1"

    app = __import__(app_module, fromlist=["app"]).app
    print(f"Using database: {os.environ.get(env_var) or f'data/{real_name}'}")
    app.run(debug=True, host="127.0.0.1", port=args.port or default_port)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run an app locally with hot reload.")
    parser.add_argument("app", choices=["control", "notebooks", *DASHBOARDS])
    parser.add_argument("--port", type=int, help="override the default port")
    parser.add_argument("--sheet-log", action="store_true",
                        help="control only: write finished runs (and samples) to the Sheet")
    parser.add_argument("--demo", action="store_true", help="dashboards: use synthetic demo data")
    parser.add_argument("--reseed", action="store_true",
                        help="dashboards: rebuild the demo data first (implies --demo)")
    args = parser.parse_args()
    if args.app == "control":
        return run_control(args)
    if args.app == "notebooks":
        return run_notebooks(args)
    return run_dashboard(args.app, args)


if __name__ == "__main__":
    sys.exit(main())
