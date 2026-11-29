# RaspPi Remote Worker

Version 0.18.3 ([changelog](CHANGELOG.md), [how to bump](docs/scripts.md#versioning)). The version is shown in every update message.

A Raspberry Pi task runner with a web page for your phone. A systemd service on the Pi serves the page over Tailscale; each task script in `scripts/` appears on it as a card with a form for its parameters, a Run and Stop button, live output and its run history. Finished runs are also copied to a Google Sheet `Log` tab. (The older Sheet-polling runner has been retired.)

Two more subsystems live beside it: `scripts/grid/` collects GB grid data and Octopus Agile prices on systemd timers and serves a dashboard ([docs/grid.md](docs/grid.md)); `scripts/stocks/` collects stock bars for a watchlist, forecasts them and serves a dashboard ([docs/stocks.md](docs/stocks.md)).

## How it works

```mermaid
flowchart LR
    P[Phone browser] -->|Tailscale| W[scripts/web app]
    W -->|subprocess| R[scripts/run_script.py]
    R -->|main params| T[scripts/*.py]
    R --> D[(data/script.db runs table)]
    W -.->|best effort| L[Sheet Log tab]
```

| Component | What it is |
|-----------|-----------|
| Web UI | `scripts/web/` (`engine.py`, `app.py`, `static/index.html`), run as `remote-worker-web.service`; see [docs/web-ui.md](docs/web-ui.md) |
| Script runner | `scripts/run_script.py`: runs one script as its own process, validates parameters, records the run |
| Tasks | `scripts/*.py`, one module per task, each with a `main()` returning `(success, message, details)` |
| Sheet mirror | `scripts/utils/control_panel.py` (`ControlPanel`): authenticates and appends to the `Log` and `System Health` tabs |
| Pi health | `pulse-sample.timer` runs `scripts/pulse_monitor.py --sample --no-sheet` every 5 minutes; the readings are in `scripts/utils/health_metrics.py` |

## Quick start

1. On the Pi: `bash setup_initial.sh`, then `bash scripts/web/deploy/install_web.sh` (installs the service, the health timer and Tailscale).
2. Optional, for the Sheet copy: create the Google Cloud service account, download `credentials.json`, share the sheet with it, and `scp` the file to the Pi (never through git).
3. Open the address the installer prints on your phone (Tailscale on) and run `test_connection` or `prime_hunter`.

Full steps: [docs/setup.md](docs/setup.md). On a laptop: `python tools/dev.py control`.

## Adding a script

Create `scripts/my_task.py` with a `main(params=None)` that returns `(success, message, details)` and a literal `PARAMS` list. It appears on the page by itself. Template and rules: [docs/scripts.md](docs/scripts.md).

## Repository layout

```
scripts/
  run_script.py            runs one task script as its own process
  web/                     the web UI (engine, API, page, deploy units)
  utils/control_panel.py   ControlPanel: Sheet login and Log / System Health writes
  utils/params.py          PARAMS validation, NOT_TASK_SCRIPTS
  utils/script_db.py       per-script SQLite databases (data/<script>.db)
  utils/collector_base.py  code shared by the grid and stocks collectors
  utils/health_metrics.py  Pi health readings
  db_report.py             shows what is stored in those databases
  restart_pi.py            restarts the web service or reboots the Pi
  test_connection.py       checks Sheet access
  prime_hunter.py          example task with parameters
  git_pull_update.py       pulls the latest code on the Pi
  pi_sync.py               installs packages and grid/stocks timers from the web page
  pulse_monitor.py         Pi health sampler (run by pulse-sample.timer)
  grid_collect.py, stocks_collect.py, stocks_forecast.py   run collector jobs from the page
  grid/, stocks/           the two data subsystems (collector, dashboard, deploy units)
  other-ideas.py           notes for future scripts (not runnable)
  marimo/                  marimo notebooks, cards on the control panel Marimo tab (read-only apps)
tools/dev.py             run the web UI, a dashboard or the notebooks locally with hot reload
tests/                   offline pytest suite (uv run pytest)
docs/                    setup, reference, ideas, improvements
setup_initial.sh         Pi first-time install
raspi-helper.sh          SSH helper functions for the dev machine
pyproject.toml           dependencies and the project version
CHANGELOG.md             what changed in each version
credentials.json         service-account key (gitignored, never commit)
logs/                    runtime logs (generated)
data/                    SQLite databases (generated, gitignored)
.claude/                 guidance for Claude Code
```

## Documentation

| Doc | Contents |
|-----|----------|
| [docs/setup.md](docs/setup.md) | Google Cloud, flashing and connecting to the Pi, install, service management, helper script, troubleshooting |
| [docs/scripts.md](docs/scripts.md) | How scripts run, writing scripts, the Sheet mirror, the included scripts, versioning |
| [docs/web-ui.md](docs/web-ui.md) | The web UI: purpose, design, how to use it |
| [docs/notebooks.md](docs/notebooks.md) | Marimo notebook tabs: how they run, adding one, setup |
| [docs/grid.md](docs/grid.md), [docs/stocks.md](docs/stocks.md) | The grid and stocks subsystems |
| [docs/faq.md](docs/faq.md) | Quick answers: does the Pi auto-update, what needs a restart |
| [docs/script_ideas.md](docs/script_ideas.md) | Backlog of scripts to try (ideas, not implemented) |
| [docs/improvements.md](docs/improvements.md) | Open improvements (not implemented) |
| [docs/knowledge/](docs/knowledge/) | Reference notes: symbolic regression, SD card recovery on Windows |

## Limitations

Task scripts are started by a person from the page; there is no scheduler for them (the grid and stocks collectors and the health sampler use systemd timers). See [docs/improvements.md](docs/improvements.md).

## License

Open source, intended for personal and educational use.
