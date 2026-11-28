# Task scripts

Reference for how task scripts behave. The web page that runs them is described in [web-ui.md](web-ui.md); setup is in [setup.md](setup.md).

## How a script runs

The web UI starts each script as its own process through `scripts/run_script.py`:

1. loads `scripts/<name>.py` (refuses `run_script` and `pulse_monitor`, see `NOT_TASK_SCRIPTS` in `utils/params.py`)
2. checks the values against the script's `PARAMS` list (`utils/params.py`)
3. calls `main(params)` (or `main()` when it takes no arguments)
4. requires a 3-tuple `(success, message, details)`; anything else is reported as FAILED
5. records the run (parameters, result, duration) in `data/<script>.db` and exits 0 (succeeded), 1 (failed) or 2 (could not start)

Because it is its own process, a script can be stopped and times out after `TIMEOUT_S` (default 30 minutes). The page runs one copy of each script at a time. The script list is read from the files with `ast`, so `PARAMS`, `SECTION`, `CONFIRM`, `TIMEOUT_S`, `DESCRIPTION` and `DASHBOARD` must be plain literals. See [web-ui.md](web-ui.md).

## Writing a script

1. Create `scripts/my_task.py`.
2. Define `main(params=None)` returning exactly `(success: bool, message: str, details: str)`. Return `(False, ...)` for expected failures instead of raising.
3. Declare the parameters it takes as a literal `PARAMS` list (name, label, type, and optionally default, required, min, max, options, help). The page builds its form from it and `run_script.py` validates and converts the values before `main` runs. Types: `str`, `int`, `float`, `bool`, `date`, `choice`.
4. Optional literals: `DESCRIPTION`, `SECTION` (`general`, `pi`, `grid` or `stocks`), `CONFIRM` (ask "Are you sure?" first), `TIMEOUT_S`, `DASHBOARD`.
5. It appears on the page by itself; nothing needs registering.

```python
#!/usr/bin/env python3
"""My Task. One-line purpose."""

SECTION = "general"
DESCRIPTION = "What it does, in a sentence or two."
PARAMS = [
    {"name": "count", "label": "How many", "type": "int", "default": 3, "min": 1, "max": 100},
]


def main(params=None):
    try:
        count = (params or {}).get("count", 3)
        return (True, "Short summary", f"Details for the log: {count}")
    except Exception as e:
        return (False, "Error in my_task", f"{type(e).__name__}: {e}")
```

Notes: run from the repo root; keep the script's own output small (a Sheets cell holds at most 50,000 characters, and the web UI trims what it mirrors to the Sheet Log tab to 40,000); a script that returns `None` fails with "Script returned invalid format".

## The Google Sheet mirror

The Sheet is no longer the way to start scripts: the Sheet runner (polling the `Config` tab) was retired. What is left is a one-way copy of results:

- `web/engine.py` appends one row per finished run to the Sheet's `Log` tab (`Timestamp`, `Script Name`, `Status`, `Message`, `Details`). Best effort and never raises; `PI_CONTROL_SHEET_LOG=0` turns it off.
- `pulse_monitor.py --sample` (without `--no-sheet`) appends a row to a `System Health` tab.

Both go through `ControlPanel` in `scripts/utils/control_panel.py`, which authenticates with `credentials.json` (relative to the working directory) and opens the spreadsheet `RaspPI-Remote-Worker`:

| Method | Purpose |
|--------|---------|
| `ControlPanel(spreadsheet_name, credentials_path="credentials.json", log_sheet_name="Log")` | Authenticate, open the workbook, get or create the `Log` tab |
| `log_execution(name, status, message, details)` | Append a Log row (`ScriptStatus.SUCCESS` or `FAILED`) |
| `_get_or_create_sheet(name, init_func)` | Get another tab, creating it (and calling `init_func(worksheet)`) if missing |

The old `Config` tab and the `remote-worker.service` unit are not used by any code now. On a Pi that still has the service, stop it with `bash scripts/web/deploy/install_web.sh --stop-sheet-runner`, then it can be removed with `sudo systemctl disable remote-worker.service && sudo rm /etc/systemd/system/remote-worker.service`.

## Included scripts

**`test_connection.py`** - authenticates and opens the Sheet, returns SUCCESS or FAILED. Run directly with `python scripts/test_connection.py` from the repo root, or from the General tab.

**`prime_hunter.py`** - finds primes between `start` and `end` (inclusive). Returns "Found N primes between A and B" with the list in `details`. Large ranges are slow (trial division) and can exceed the Sheet cell limit. Every prime found is also saved to the `primes` table in `data/prime_hunter.db` (duplicates ignored) and the message says how many were new, e.g. `(4 new stored)`.

**`pi_sync.py`** - the SSH steps after a pull, from the web page (Pi tab). `action`: `status` lists the grid and stocks timers; `dependencies` runs `uv sync --locked --extra grid --extra stocks`; `install_stocks` and `install_grid` run that subsystem's install script (answering its prompt), which copies the systemd units into `/etc/systemd/system` and starts the timers; `install_stocks_dashboard` and `install_notebooks` do the same for those services (the notebooks one backs the Marimo tab, see [notebooks.md](notebooks.md)). Needs passwordless sudo like `restart_pi`, and Linux; it refuses elsewhere. Repeating is safe, uninstalling is not offered. `git_pull_update` says when a pull changed timer units and which action to run. Not yet run on the Pi.

**`git_pull_update.py`** - updates the Pi. Runs `git pull --ff-only` in the repo, runs `uv sync --locked --extra grid --extra stocks` if `pyproject.toml` or `uv.lock` changed (a plain sync would remove those extras), and reports the version change and changed files, e.g. `Updated v0.2.0 -> v0.3.0 (abc1234 -> def5678, 4 files)`, or `Already up to date (v0.3.0)`. If `scripts/web/`, `scripts/utils/` or `pulse_monitor.py` changed, the message adds "restart needed"; the script never restarts the service itself (that would kill the web UI before it records the result). Fails cleanly, changing nothing, if the Pi has local edits or has diverged from GitHub; fails with "uv sync failed" if `uv.lock` was not updated for the new version (see Versioning). No parameters.

**`restart_pi.py`** - `mode` = `web` (default) restarts `remote-worker-web.service` about 15 seconds later (reload the page afterwards); `reboot` reboots the Pi about a minute later (cancel with `sudo shutdown -c` over SSH). The restart is scheduled through systemd rather than done inline, so the script returns and the web UI records the result before it goes down. Use `web` after `git_pull_update` reports "restart needed". Uses `sudo -n`, so the service user needs passwordless sudo (the Raspberry Pi OS default); otherwise it fails with "sudo needs a password" and changes nothing.

**`db_report.py`** - reads the per-script SQLite databases in `data/`. With `script` blank it lists every database with its run count and last run; with a script name (e.g. `prime_hunter`) it shows the newest `limit` runs (default 20, max 200) with parameters, result, message and details (each clipped to 200 characters), plus the names and row counts of any extra tables the script created. From the command line: `python scripts/db_report.py [script] [--limit N]`.

**`grid_collect.py`, `stocks_collect.py`, `stocks_forecast.py`** - run one collector or forecaster job on demand from the Grid and Stocks tabs. See [grid.md](grid.md) and [stocks.md](stocks.md).

**`pulse_monitor.py`** - not listed on the page. One snapshot of the Pi's health (CPU temperature, 1-minute load, memory used %, disk used %, uptime and the `vcgencmd get_throttled` power flags), stored in the `health` table of `data/pulse_monitor.db`. The permanent `pulse-sample.timer` (installed by `install_web.sh`) runs `python scripts/pulse_monitor.py --sample --no-sheet` every few minutes; the web page's Pi health card reads the table. Run without `--no-sheet` it also appends a row to the `System Health` tab. A threshold breach (default CPU over 75 C, free disk under 10 %), or the Pi being under-voltage or throttled right now, is a "Health warning" (a failed run). The readings themselves are in `utils/health_metrics.py`, standard library only; metrics it cannot read show as `n/a`.

**`utils/script_db.py`** - not a task. After every run `run_script.py` writes one row to the `runs` table of `data/<script>.db` (start time, duration, success, parameters as JSON, message, details); the file is created on the first run. A script can keep its own data too: `with connect("my_task") as db: db.execute("CREATE TABLE IF NOT EXISTS ...")`. Recording never raises and never changes the script's result. The `data/` folder is gitignored, so it is not touched by `git pull`; it is not backed up either, so copy the `.db` files off the Pi if they matter.

**`utils/collector_base.py`** - not a task. The code the grid and stocks collectors share: UTC timestamp helpers, SQLite connect/upsert/run recording, the one-run-per-job lock and the rotating log.

**`utils/health_metrics.py`** - not a task. The Pi health readings used by `pulse_monitor.py` and the page's health card.

`other-ideas.py` is a notes file, not a script. See [script_ideas.md](script_ideas.md).

## Versioning

The version is `version = "..."` in `pyproject.toml`; the history is in [CHANGELOG.md](../CHANGELOG.md). The update message from `git_pull_update.py` shows it, so you can see what the Pi is on.

Bump it with every change you push to the Pi (a typo fix in the docs does not need one):

| Change | Bump | Example |
|--------|------|---------|
| Fix, tweak, docs that matter | patch | 0.2.0 -> 0.2.1 |
| New script, new behaviour, anything needing a service restart | minor | 0.2.1 -> 0.3.0 |
| You decide it is stable | major | 0.x -> 1.0.0 |

Steps, in one commit:

1. Bump with uv: `uv version --bump patch --no-sync` (or `minor` / `major`). This edits `pyproject.toml` and `uv.lock` together; `--no-sync` leaves your local venv alone. `uv version` alone prints the current version, and `--dry-run` previews a bump.
2. Update the version in the README header, and add an entry at the top of `CHANGELOG.md` (date, what changed, any manual step such as "restart the service").
3. Commit, push, then update the Pi.

Do not edit `version` by hand without running `uv lock`: `uv.lock` records the project version, and a stale lock makes `uv sync --locked` fail on the Pi.

## Tests and checks

`uv run pytest` runs `tests/`, offline: parameter parsing, script discovery, health thresholds, and the shared collector code (migrations, upsert, locks). `ruff check scripts tools tests` is configured in `pyproject.toml`.

## Monitoring

- Web page: each script's last result, its output log, and the Pi health card.
- Pi: `journalctl -u remote-worker-web.service -f`, and `logs/` for per-run logs.
- Sheet: the `Log` tab keeps a copy of every finished run.
