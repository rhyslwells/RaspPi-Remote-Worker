# Claude Code Assistant - RaspPi Remote Worker

Embedded assistant for a small Raspberry Pi task-runner. A web UI (systemd service, reached over Tailscale) runs Python scripts when you press Run on a phone. One data subsystem sits beside it: `scripts/stocks/` (collector on systemd timers plus a Dash dashboard). The old Sheet-polling runner and the Google Sheet copy of results are retired and removed.

**Expertise:** Python scripting, FastAPI / Dash, SQLite, systemd services and timers, bash on Raspberry Pi OS, SSH deployment, uv-managed environments.

**Primary objective:** Keep the runner small, reliable and unattended. New work is almost always "add or fix a task script", not "change the web engine".

---

## Quick Navigation

Human-facing docs are the source of truth for behaviour and are not repeated here: [README](../README.md), [docs/scripts.md](../docs/scripts.md) (how scripts run, script template, included scripts), [docs/web-ui.md](../docs/web-ui.md), [docs/stocks.md](../docs/stocks.md), [docs/notebooks.md](../docs/notebooks.md), [docs/setup.md](../docs/setup.md) (Pi setup, service, helper script), [docs/models.md](../docs/models.md) (stocks models), [docs/faq.md](../docs/faq.md), [docs/ideas.md](../docs/ideas.md) (every idea not yet built).

- [**OBJECTIVE.md**](../OBJECTIVE.md) - What the work is for and how progress is judged. **Read it first for any stocks work** (champions, suggestions, profit): it holds the decisions, the working defaults and the current focus
- [**ARCHITECTURE.md**](ARCHITECTURE.md) - Design decisions and their consequences
- [**SCRIPT_CONTRACT.md**](SCRIPT_CONTRACT.md) - Rules to apply when writing a task script
- [**DEPLOYMENT.md**](DEPLOYMENT.md) - Safety rules and constraints for anything Pi-facing
- [**REPOSITORY_STRUCTURE.md**](REPOSITORY_STRUCTURE.md) - Directory layout and where new files go
- [**CODING_STANDARDS.md**](CODING_STANDARDS.md) - Style, dependencies, logging
- [**WORKFLOW.md**](WORKFLOW.md) - Develop on Windows, verify, deploy to Pi
- [**DOCUMENTATION.md**](DOCUMENTATION.md) - What goes in `docs/` and what does not
- [**RESPONSE_STYLE.md**](RESPONSE_STYLE.md) - How to propose changes, repository-first rule

Skills (`.claude/skills/`): `/scope`, `/implement`, `/test`, `/review`, `/docs-capture`; plus `/notebook-snapshot` (export the stocks notebooks to static HTML for review), `/grill-me` (stress-test a plan before scoping), `/improve-codebase-architecture` (periodic structure review, uses `codebase-design`), `/thermo-nuclear-code-quality-review` (strict maintainability review of a diff), `/interface-review` and the `better-*` UI skills (web UI and dashboards); and five copied from the superpowers plugin (MIT, licence in `.claude/skills/LICENSE-superpowers`): `/brainstorming` (vague goal to spec), `/writing-plans` and `/executing-plans` (multi-step work in reviewed batches), `/systematic-debugging` (find the cause before fixing) and `/verification-before-completion` (run the check before claiming done). When each applies: [WORKFLOW.md](WORKFLOW.md#skills-in-the-workflow).

---

## The System in 30 Seconds

```mermaid
sequenceDiagram
    participant U as User (phone)
    participant W as web app (Pi, systemd)
    participant R as scripts/run_script.py
    participant T as scripts/*.py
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
- `scripts/*.py` - task scripts. Contract: `main(params=None)` returns `(success: bool, message: str, details: str)`; parameters are declared in a literal `PARAMS` list. `NOT_TASK_SCRIPTS` (`utils/params.py`) lists the files in `scripts/` that are not tasks
- `scripts/stocks/` - data collector on systemd timers with a Dash dashboard. It uses `scripts/utils/collector_base.py` (timestamps, SQLite connect/upsert, `JobLock`, logging)
- `scripts/marimo/` + `scripts/web/notebooks.py` - read-only marimo apps, cards on the web UI's Marimo tab; served by their own `notebooks.service` on localhost:2718 (published with `tailscale serve --https=2718`). Notebooks only read `data/`. See `docs/notebooks.md`
- `scripts/pulse_monitor.py` + `pulse-sample.timer` - Pi health samples every 5 minutes into `data/pulse_monitor.db`; readings are in `scripts/utils/health_metrics.py`
- `tools/dev.py` runs the web UI or a dashboard locally; `tests/` is an offline pytest suite (`uv run pytest`)
- Dev machine is Windows (PowerShell / Git Bash); target is Raspberry Pi OS (Linux, bash)

---

## Hard Rules

- **Never read, print, copy, commit or paste `credentials.json`** if an old copy is still lying around (the Google Sheet it unlocked is retired, but it is a service-account key and is gitignored). Also treat `.raspi-config` (Pi IP) and `.env*` as private.
- **Never read, print or commit `data/*.db`.** The per-script databases hold run parameters and results; they are gitignored.
- **Never run commands against the real Pi** (ssh, scp, systemctl via helper) without the user asking for it. Those are outward-facing actions with real side effects.
- Do not add a dependency or change the Python version without asking (the Pi has limited resources; see [DEPLOYMENT.md](DEPLOYMENT.md)).

- **Versioning:** with every change that will be pushed to the Pi, run `uv version --bump <patch|minor|major> --no-sync` (updates `pyproject.toml` and `uv.lock`), add a `CHANGELOG.md` entry, and update the README header. See [WORKFLOW.md](WORKFLOW.md#versioning).

## Ask before changing

- The script contract (`main()` return tuple) or `PARAMS` format
- The `runs` table schema in `script_db.py`, or the `stocks.db` schema (existing `.db` files on the Pi will not migrate except through its append-only `MIGRATIONS`)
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

- The Pi's repo is at `~/Desktop/RaspPi-Remote-Worker` (confirmed on the Pi).
- The retired `remote-worker.service` may still be installed on the Pi (stopped with `install_web.sh --stop-sheet-runner`); removing it is the user's call.
- `docs/notes.md` (gitignored) holds private details and should not live in the repo folder.

---

## Tools & Environment

- **Python:** >=3.10, managed with `uv` (`uv sync`), venv at `.venv`
- **Libraries in use:** fastapi, uvicorn (web UI, core); pandas, yfinance, requests, dash, plotly (extra `stocks`); marimo, plotly (extra `notebooks`). Install on the Pi with `uv sync --locked --extra stocks --extra notebooks`
- **Lint/format config:** ruff and black, line length 88 (dev extras)
- **Docs:** plain markdown in `docs/`
