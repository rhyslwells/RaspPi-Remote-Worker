# Task scripts

Reference for how task scripts behave. The web page that runs them is described in [web-ui.md](web-ui.md); setup is in [setup.md](setup.md).

## How a script runs

The web UI starts each script as its own process through `scripts/run_script.py`:

1. loads `scripts/<name>.py` (refuses `run_script` and `pulse_monitor`, see `NOT_TASK_SCRIPTS` in `utils/params.py`)
2. checks the values against the script's `PARAMS` list (`utils/params.py`)
3. calls `main(params)` (or `main()` when it takes no arguments)
4. requires a 3-tuple `(success, message, details)`; anything else is reported as FAILED
5. records the run (parameters, result, duration) in `data/<script>.db` and exits 0 (succeeded), 1 (failed) or 2 (could not start)

Because it is its own process, a script can be stopped and times out after `TIMEOUT_S` (default 30 minutes). The page runs one copy of each script at a time. The script list is read from the files with `ast`, so `PARAMS`, `SECTION`, `TIMEOUT_S`, `DESCRIPTION` and `DASHBOARD` must be plain literals. See [web-ui.md](web-ui.md).

## Writing a script

1. Create `scripts/my_task.py`.
2. Define `main(params=None)` returning exactly `(success: bool, message: str, details: str)`. Return `(False, ...)` for expected failures instead of raising.
3. Declare the parameters it takes as a literal `PARAMS` list (name, label, type, and optionally default, required, min, max, options, help). The page builds its form from it and `run_script.py` validates and converts the values before `main` runs. Types: `str`, `int`, `float`, `bool`, `date`, `choice`.
4. Optional literals: `DESCRIPTION`, `SECTION` (`general`, `pi` or `stocks`), `TIMEOUT_S`, `DASHBOARD`.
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

Notes: run from the repo root; keep the script's own output small (the page shows it all, but a long `details` is slow on a phone); a script that returns `None` fails with "Script returned invalid format".

## The Google Sheet (removed)

Results used to be copied to a Google Sheet through `ControlPanel`. That is gone (0.20.0): results live in `data/<script>.db` and on the web page. Removing the retired Sheet runner unit from a Pi that still has it: [setup.md](setup.md#6-web-ui-service) (`--stop-sheet-runner`).

## Included scripts

**`test_connection.py`** - checks that the Pi is working correctly (Pi tab). It reads CPU temperature, power (under-voltage or throttling), load, memory and free disk; checks `data/` and `logs/` can be written, the clock is in sync and the timezone is Europe/London, the internet is reachable, and that `remote-worker-web.service` and `pulse-sample.timer` (plus any notebooks or stocks units that are installed) are active. Each check is marked ok, warn or FAIL; any FAIL makes the run fail, warnings do not. Changes nothing except a throwaway file in `data/` and `logs/`. Run directly with `python scripts/test_connection.py`; off the Pi it reports that the system checks were skipped.

**`notify_test.py`** - sends a test phone notification after `delay_seconds` (default 60) through [ntfy](https://ntfy.sh) (Pi tab). Setup: install the ntfy Android app and subscribe to a long random topic name (the topic is the only secret); on the Pi add `NTFY_TOPIC=<topic>` to `.env` in the repo root and restart the web service (`restart_pi`, mode `web`). Optional `NTFY_SERVER` for a self-hosted server. `utils/notify.py` (`notify(title, message)`) is the helper later jobs call; it never raises, and fails with a reason if the topic is unset or the network is down.

**`stocks_notify.py`** - sends the champion (assigned) model's latest suggestions to the phone (Stocks tab): `symbol` is a dropdown of the watchlist, empty for every stock. Same text as the 09:00 UTC `stocks-notify.timer`; see [stocks.md](stocks.md). Needs `NTFY_TOPIC` as for `notify_test`.

**`prime_hunter.py`** - finds primes between `start` and `end` (inclusive). Returns "Found N primes between A and B" with the list in `details`. Large ranges are slow (trial division) and make a very long result. Every prime found is also saved to the `primes` table in `data/prime_hunter.db` (duplicates ignored) and the message says how many were new, e.g. `(4 new stored)`.

**`pi_sync.py`** - the SSH steps after a pull, from the web page (Pi tab). `action`: `status` lists the stocks timers; `dependencies` runs `uv sync --locked` with the stocks and notebooks extras (plus AutoGluon once `install_autogluon` has added it); `install_stocks` runs the stocks install script (answering its prompt), which copies the systemd units into `/etc/systemd/system` and starts the timers; `remove_grid` deletes any leftover grid units from the retired subsystem (`status` warns if they are there; data and logs are kept); `install_stocks_dashboard` and `install_notebooks` do the same for those services (the notebooks one backs the Marimo tab, see [notebooks.md](notebooks.md)). Needs passwordless sudo like `restart_pi`, and Linux; it refuses elsewhere. Repeating is safe, uninstalling is not offered. `git_pull_update` says when a pull changed timer units and which action to run. Not yet run on the Pi.

**`git_pull_update.py`** - updates the Pi. Runs `git pull --ff-only` in the repo, runs `uv sync --locked` with the same extras as `pi_sync` if `pyproject.toml` or `uv.lock` changed (a plain sync would remove those extras), and reports the version change and changed files, e.g. `Updated v0.2.0 -> v0.3.0 (abc1234 -> def5678, 4 files)`, or `Already up to date (v0.3.0)`. If `scripts/web/`, `scripts/utils/` or `pulse_monitor.py` changed, the message adds "restart needed"; the script never restarts the service itself (that would kill the web UI before it records the result). Fails cleanly, changing nothing, if the Pi has local edits or has diverged from GitHub; fails with "uv sync failed" if `uv.lock` was not updated for the new version (see Versioning). No parameters.

**`restart_pi.py`** - `mode` = `web` (default) restarts `remote-worker-web.service` about 15 seconds later (reload the page afterwards); `reboot` reboots the Pi about a minute later (cancel with `sudo shutdown -c` over SSH). The restart is scheduled through systemd rather than done inline, so the script returns and the web UI records the result before it goes down. Use `web` after `git_pull_update` reports "restart needed". Uses `sudo -n`, so the service user needs passwordless sudo (the Raspberry Pi OS default); otherwise it fails with "sudo needs a password" and changes nothing.

**`db_report.py`** - reads the per-script SQLite databases in `data/`. With `script` blank it lists every database with its run count and last run; with a script name (e.g. `prime_hunter`) it shows the newest `limit` runs (default 20, max 200) with parameters, result, message and details (each clipped to 200 characters), plus the names and row counts of any extra tables the script created. From the command line: `python scripts/db_report.py [script] [--limit N]`.

**`stocks_collect.py`, `stocks_forecast.py`** - run one collector or forecaster job on demand from the Stocks tab. `stocks_collect` backfill has a bar size choice (1d, or 1h for the hourly model inputs, capped at 700 days) and covers the whole watchlist when no ticker is given; `stocks_forecast` has run, backtest, the AutoGluon `ag_run` and `ag_backtest`, `replay` (rebuild the past suggestions the stock pages show, which is what to run after a backtest) and status. `stocks_update.py` does stocks fetch then forecast run in one tap, and stops if the fetch fails. See [stocks.md](stocks.md).

**`pulse_monitor.py`** - not listed on the page. One snapshot of the Pi's health (CPU temperature, 1-minute load, memory used %, disk used %, uptime and the `vcgencmd get_throttled` power flags), stored in the `health` table of `data/pulse_monitor.db`. The permanent `pulse-sample.timer` (installed by `install_web.sh`) runs `python scripts/pulse_monitor.py --sample` every few minutes (an older timer that still passes `--no-sheet` keeps working: the flag is ignored); the web page's Pi health card reads the table. A threshold breach (default CPU over 75 C, free disk under 10 %), or the Pi being under-voltage or throttled right now, is a "Health warning" (a failed run). The readings themselves are in `utils/health_metrics.py`, standard library only; metrics it cannot read show as `n/a`.

**`utils/script_db.py`** - not a task. After every run `run_script.py` writes one row to the `runs` table of `data/<script>.db` (start time, duration, success, parameters as JSON, message, details); the file is created on the first run. A script can keep its own data too: `with connect("my_task") as db: db.execute("CREATE TABLE IF NOT EXISTS ...")`. Recording never raises and never changes the script's result. The `data/` folder is gitignored, so it is not touched by `git pull`; it is not backed up either, so copy the `.db` files off the Pi if they matter.

**`utils/collector_base.py`** - not a task. The code the stocks collector uses: UTC timestamp helpers, SQLite connect/upsert/run recording, the one-run-per-job lock and the rotating log.

**`utils/health_metrics.py`** - not a task. The Pi health readings used by `pulse_monitor.py` and the page's health card.

Ideas for more scripts: [ideas.md](ideas.md).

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

`uv run pytest` runs `tests/`, offline: parameter parsing, script discovery, health thresholds, the shared collector code (migrations, upsert, locks), the notebook and docs listings, and the stocks pipeline (models and no look-ahead, scoring, model assignment, the ledger, data checks, pounds, the `forecast.py` command line and dashboard queries). `tests/test_stocks_ag.py` is slow and needs the `autogluon` extra. `ruff check scripts tools tests` (line length 120) is configured in `pyproject.toml`. If `uv run` would re-sync away an installed extra, run `.venv/Scripts/python.exe -m pytest tests` (Windows) instead.

## Monitoring

- Web page: each script's last result, its output log, and the Pi health card.
- Pi: `journalctl -u remote-worker-web.service -f`, and `logs/` for per-run logs.
