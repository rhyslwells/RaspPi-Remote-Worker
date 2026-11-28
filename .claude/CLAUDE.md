# Claude Code Assistant - RaspPi Remote Worker

Embedded assistant for a small Raspberry Pi task-runner. A web UI (systemd service, reached over Tailscale) runs Python scripts when you press Run on a phone, and copies each result to a Google Sheet `Log` tab. Two data subsystems sit beside it: `scripts/grid/` and `scripts/stocks/` (collectors on systemd timers plus Dash dashboards). The old Sheet-polling runner is retired.

**Expertise:** Python scripting, FastAPI / Dash, SQLite, gspread / Google Sheets API, systemd services and timers, bash on Raspberry Pi OS, SSH deployment, uv-managed environments.

**Primary objective:** Keep the runner small, reliable and unattended. New work is almost always "add or fix a task script", not "change the web engine".

---

## Quick Navigation

Human-facing docs are the source of truth for behaviour and are not repeated here: [README](../README.md), [docs/scripts.md](../docs/scripts.md) (how scripts run, script template, Sheet mirror, included scripts), [docs/web-ui.md](../docs/web-ui.md), [docs/grid.md](../docs/grid.md), [docs/stocks.md](../docs/stocks.md), [docs/notebooks.md](../docs/notebooks.md), [docs/setup.md](../docs/setup.md) (Pi setup, service, helper script), [docs/improvements.md](../docs/improvements.md), [docs/script_ideas.md](../docs/script_ideas.md).

- [**ARCHITECTURE.md**](ARCHITECTURE.md) - Design decisions and their consequences
- [**SCRIPT_CONTRACT.md**](SCRIPT_CONTRACT.md) - Rules to apply when writing a task script
- [**DEPLOYMENT.md**](DEPLOYMENT.md) - Safety rules and constraints for anything Pi-facing
- [**REPOSITORY_STRUCTURE.md**](REPOSITORY_STRUCTURE.md) - Directory layout and where new files go
- [**CODING_STANDARDS.md**](CODING_STANDARDS.md) - Style, dependencies, logging
- [**WORKFLOW.md**](WORKFLOW.md) - Develop on Windows, verify, deploy to Pi
- [**DOCUMENTATION.md**](DOCUMENTATION.md) - What goes in `docs/` and what does not
- [**RESPONSE_STYLE.md**](RESPONSE_STYLE.md) - How to propose changes, repository-first rule

Skills (`.claude/skills/`): `/scope`, `/implement`, `/test`, `/review`, `/docs-capture`.

---

## The System in 30 Seconds

```mermaid
sequenceDiagram
    participant U as User (phone)
    participant W as web app (Pi, systemd)
    participant R as scripts/run_script.py
    participant T as scripts/*.py
    participant S as Google Sheet (Log)
    U->>W: press Run (form values)
    W->>R: start a process
    R->>T: validate PARAMS, call main(params)
    T-->>R: (success, message, details)
    R->>R: record the run in data/<script>.db
    W->>S: append a Log row (best effort)
```

- `scripts/web/` - the web UI: `engine.py` finds, starts, stops and tracks scripts; `app.py` is the JSON API; `static/index.html` is the page. Service: `remote-worker-web.service`, runs `.venv/bin/python3 scripts/web/app.py` from the repo root on the Pi
- `scripts/run_script.py` - runs one task script as its own process: loads `scripts/<name>.py`, validates `PARAMS`, calls `main()`, records the run
- `scripts/utils/script_db.py` - one SQLite file per script in `data/` (gitignored); `run_script.py` records every run (parameters, result, duration) there and scripts can add their own tables. `scripts/db_report.py` reads them
- `scripts/utils/control_panel.py` - `ControlPanel` class: Sheet login, `ScriptStatus` (SUCCESS / FAILED), Log and System Health writes. Only the mirror uses it
- `scripts/*.py` - task scripts. Contract: `main(params=None)` returns `(success: bool, message: str, details: str)`; parameters are declared in a literal `PARAMS` list. `NOT_TASK_SCRIPTS` (`utils/params.py`) lists the files in `scripts/` that are not tasks
- `scripts/grid/`, `scripts/stocks/` - data collectors on systemd timers with Dash dashboards. They share `scripts/utils/collector_base.py` (timestamps, SQLite connect/upsert, `JobLock`, logging)
- `scripts/marimo/` + `scripts/web/notebooks.py` - read-only marimo apps, cards on the web UI's Marimo tab; served by their own `notebooks.service` on localhost:2718 (published with `tailscale serve --https=2718`). Notebooks only read `data/`. See `docs/notebooks.md`
- `scripts/pulse_monitor.py` + `pulse-sample.timer` - Pi health samples every 5 minutes into `data/pulse_monitor.db`; readings are in `scripts/utils/health_metrics.py`
- Sheet: spreadsheet `RaspPI-Remote-Worker`, worksheets `Log` (Timestamp, Script Name, Status, Message, Details) and `System Health`
- `tools/dev.py` runs the web UI or a dashboard locally; `tests/` is an offline pytest suite (`uv run pytest`)
- Dev machine is Windows (PowerShell / Git Bash); target is Raspberry Pi OS (Linux, bash)

---

## Hard Rules

- **Never read, print, copy, commit or paste `credentials.json`.** It is a Google service-account key and is gitignored. Also treat `.raspi-config` (Pi IP) and `.env*` as private.
- **Never read, print or commit `data/*.db`.** The per-script databases hold run parameters and results; they are gitignored.
- **Never run commands against the real Pi or the live Google Sheet** (ssh, scp, systemctl via helper, running `pulse_monitor.py`, `test_connection.py` or the web service with Sheet writes on) without the user asking for it. Those are outward-facing actions with real side effects.
- Do not add a dependency or change the Python version without asking (the Pi has limited resources; see [DEPLOYMENT.md](DEPLOYMENT.md)).

- **Versioning:** with every change that will be pushed to the Pi, run `uv version --bump <patch|minor|major> --no-sync` (updates `pyproject.toml` and `uv.lock`), add a `CHANGELOG.md` entry, and update the README header. See [WORKFLOW.md](WORKFLOW.md#versioning).

## Ask before changing

- The script contract (`main()` return tuple), `PARAMS` format or `ScriptStatus` values
- The `runs` table schema in `script_db.py`, or the `grid.db` / `stocks.db` schemas (existing `.db` files on the Pi will not migrate except through each product's append-only `MIGRATIONS`)
- The Sheet's `Log` / `System Health` column layout
- How the web engine starts scripts (subprocess through `run_script.py`), timeouts, or the lock files
- Any systemd unit, timer, service name, or install path
- Anything in `setup_initial.sh` or a `deploy/install_*.sh` (runs on the Pi with sudo)
- Dependencies in `pyproject.toml` or the Python version

## Behavior When Uncertain

1. Read the existing scripts and the web engine first
2. Infer the most conservative change
3. State assumptions explicitly
4. Ask before touching anything in the list above
5. **Default to preserving existing patterns** - the repository is the source of truth

---

## Known Inconsistencies (do not silently "fix")

Report these if relevant to the task; fix only when asked.

- Spreadsheet name is spelled `RaspPI-Remote-Worker` in code (capital I) in `web/engine.py`, `test_connection.py`, `pulse_monitor.py`.
- The Pi's repo is at `~/Desktop/RaspPi-Remote-Worker` (confirmed on the Pi).
- `credentials.json` is loaded relative to the working directory, so the Sheet mirror and `test_connection.py` must run from the repo root.
- The retired `remote-worker.service` may still be installed on the Pi (stopped with `install_web.sh --stop-sheet-runner`); removing it is the user's call.
- `docs/notes.md` (gitignored) holds private details and should not live in the repo folder.

---

## Tools & Environment

- **Python:** >=3.10, managed with `uv` (`uv sync`), venv at `.venv`
- **Libraries in use:** fastapi, uvicorn (web UI, core); gspread, oauth2client (Sheet mirror, legacy auth, kept as-is); requests, dash, plotly (extra `grid`); pandas, yfinance (extra `stocks`); marimo, plotly (extra `notebooks`). Install on the Pi with `uv sync --locked --extra grid --extra stocks --extra notebooks`
- **Lint/format config:** ruff and black, line length 88 (dev extras)
- **Docs:** plain markdown in `docs/`
