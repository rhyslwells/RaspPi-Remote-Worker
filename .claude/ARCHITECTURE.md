# Architecture

Behaviour (how scripts run, the web UI, the Sheet mirror) is documented in [docs/scripts.md](../docs/scripts.md), [docs/web-ui.md](../docs/web-ui.md) and the README. This file holds the design decisions and what follows from them.

## Shape

Phone browser (Tailscale) -> web app (`scripts/web/`, `remote-worker-web.service`) -> `scripts/run_script.py` (one process per run) -> task scripts (`scripts/*.py`). Finished runs are copied to the Google Sheet `Log` tab. Everything that touches Google Sheets goes through `ControlPanel`; scripts and the web app do not call gspread directly.

The Sheet-polling runner (`runner.py`, the `Config` tab, `remote-worker.service`) was retired and deleted in v0.14.0.

## Design decisions

- **Scripts run as their own processes** through `run_script.py`, started by `web/engine.py`. A script can be stopped, has a timeout (`TIMEOUT_S`, default 30 minutes), and its output is written to `logs/`. The web service reads script files with `ast` (not import), so `PARAMS`, `SECTION`, `CONFIRM`, `TIMEOUT_S`, `DESCRIPTION` and `DASHBOARD` must be plain literals.
- **Result as a return tuple** `(success, message, details)`. Exceptions are still caught and reported as FAILED.
- **Parameters are declared in the script** (`PARAMS`) and validated by `utils/params.py`; the page builds its form from them.
- **One list of non-task scripts**: `NOT_TASK_SCRIPTS` in `utils/params.py` (`run_script`, `pulse_monitor`), used by both the web app and `run_script.py`.
- **Service-account auth via `credentials.json`** with `oauth2client` + `gspread.authorize`. Legacy but working; only the Sheet mirror uses it. Dropping the mirror removes the dependency (see `docs/improvements.md`).
- **systemd owns persistence**: `remote-worker-web.service` (`Restart=always`), `pulse-sample.timer`, and the grid and stocks timers.
- **Run history lives in SQLite, one file per script** (`data/<script>.db`, stdlib `sqlite3` via `scripts/utils/script_db.py`). `run_script.py` records every run; scripts add their own tables with `connect()`. Recording is best effort: a database error is logged and never changes the script's result. The web app's own state is in `data/pi_control/state.db`.
- **A script cannot restart its own service inline.** `restart_pi.py` schedules the restart (`systemd-run --on-active` or `shutdown -r +1`) and returns first, so the result is recorded. Do the same for any script that stops or restarts the service.
- **Repeating work uses a systemd timer, not a loop in a script.** `pulse-sample.timer` runs `pulse_monitor.py --sample --no-sheet`; the grid and stocks collectors have their own timers.
- **The grid and stocks collectors share one module**, `utils/collector_base.py` (timestamp format, SQLite connect/upsert/run recording, `JobLock`, logging). Each keeps its own schema, config, fetchers and dashboard. Do not copy that code back into either package.
- **Pi health readings live in `utils/health_metrics.py`**, used by the sampler and by the page's health card.

## Consequences to keep in mind

- `scripts/web/` and `scripts/utils/` are loaded once at service start; a pull does not take effect until `remote-worker-web.service` restarts (task scripts are read on every run).
- `ControlPanel` hits the live Sheet when constructed (`web/engine.py` mirror, `pulse_monitor.py` without `--no-sheet`, `test_connection.py`). Set `PI_CONTROL_SHEET_LOG=0` to keep the web service off the Sheet; `tools/dev.py control` does that by default.
- The `runs` schema in `script_db.py`, and the `grid.db` and `stocks.db` schemas, do not migrate old files on the Pi (grid and stocks have an append-only `MIGRATIONS` list).
