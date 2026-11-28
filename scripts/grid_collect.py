#!/usr/bin/env python3
"""
Grid Collect Script
Runs one GB grid collector job on demand from the web UI (the timers run it on a schedule).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

SECTION = "grid"  # tab on the web page: general, pi, grid or stocks
DASHBOARD = "/status"  # page on the grid dashboard that shows what this collected
TIMEOUT_S = 1800
DESCRIPTION = (
    "Runs a grid collector job now, the same command the timers use. Elexon fetches "
    "generation, demand and system prices; agile fetches Octopus Agile rates; summary "
    "builds yesterday's daily roll-up; gsp fetches metered output per GSP group (can take "
    "minutes); backup copies the grid database; prune deletes raw rows past the retention window."
)
PARAMS = [
    {"name": "job", "label": "Job", "type": "choice",
     "options": ["elexon", "agile", "summary", "gsp", "backup", "prune"],
     "default": "elexon", "required": True, "help": "What to run."},
]


def main(params=None):
    from grid.collector import cli, db

    job = (params or {}).get("job") or "elexon"
    try:
        code = cli.main([job])
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:
        return False, f"grid {job} failed", f"{type(exc).__name__}: {exc}"

    details = ""
    try:
        conn = db.connect_ro()
        row = conn.execute(
            "SELECT rows_written, duration_s, error FROM collector_runs WHERE job=? "
            "ORDER BY id DESC LIMIT 1", (job,)
        ).fetchone()
        conn.close()
        if row:
            details = f"{row['rows_written']} rows in {row['duration_s']}s"
            if row["error"]:
                details += f"; {row['error']}"
    except Exception as e:  # noqa: BLE001 - the summary line is a nicety
        details = f"{details}\n(could not read the run summary: {type(e).__name__}: {e})".strip()
    if code == 0:
        return True, f"grid {job} ok", details
    return False, f"grid {job} failed", details


if __name__ == "__main__":
    ok, message, details = main()
    print(message, details)
    sys.exit(0 if ok else 1)
