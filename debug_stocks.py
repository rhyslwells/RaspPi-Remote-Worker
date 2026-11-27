#!/usr/bin/env python3
"""
Run the stocks dashboard locally with hot reload, for trying UI changes.

    python debug_stocks.py            # real data in data/stocks.db (demo data if that is missing)
    python debug_stocks.py --demo     # synthetic demo data (seeded automatically if missing)
    python debug_stocks.py --reseed   # rebuild the demo data first (implies --demo)

Fill data/stocks.db with real bars (public Yahoo data, no key, gitignored):
    python scripts/stocks/collect.py fetch

Open http://127.0.0.1:8052. Edits to scripts/stocks/dashboard/ reload automatically.
Local only: nothing is deployed, and the demo data lives in data/ (gitignored).

The dashboard is feature 5 (debug/stocks/05-reporting). Real forecasts do not exist yet, so
only the Decide price chart and the Status page show real data; --demo fills the rest with synthetic data.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

if not (ROOT / "scripts" / "stocks" / "dashboard" / "app.py").exists():
    sys.exit("The stocks dashboard is not built yet (feature 5, debug/stocks/05-reporting).")

use_real = (
    "--demo" not in sys.argv
    and "--reseed" not in sys.argv
    and (ROOT / "data" / "stocks.db").exists()
)
if use_real:
    os.environ.pop("STOCKS_DB", None)
    # The dashboard opens the database read-only and never migrates it, so a database
    # collected before the forecast tables existed would fail every forecast query.
    # Opening it writable once applies any missing (additive) migrations.
    from stocks.collector import db as _db

    _db.connect().close()
else:
    demo = ROOT / "data" / "stocks_demo.db"
    os.environ["STOCKS_DB"] = str(demo)
    # The reloader restarts this script on every edit; the marker stops each
    # restart from reseeding.
    if ("--reseed" in sys.argv or not demo.exists()) and not os.environ.get("STOCKS_DEBUG_SEEDED"):
        from stocks import seed_demo

        original_argv = sys.argv
        sys.argv = [sys.argv[0]]  # seed_demo has its own arguments
        seed_demo.main()
        sys.argv = original_argv
        os.environ["STOCKS_DEBUG_SEEDED"] = "1"

if __name__ == "__main__":
    from stocks.dashboard.app import app

    print(f"Using database: {os.environ.get('STOCKS_DB') or 'data/stocks.db'}")
    app.run(debug=True, host="127.0.0.1", port=8052)
