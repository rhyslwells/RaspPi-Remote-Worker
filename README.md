# RaspPi Remote Worker

Version 0.37.0 ([changelog](CHANGELOG.md), [how to bump](docs/scripts.md#versioning)). The version is shown in every update message.

A Raspberry Pi task runner with a web page for your phone. A systemd service on the Pi serves the page over Tailscale; each task script in `scripts/` appears on it as a card with a form for its parameters, a Run and Stop button, live output and its run history. (The older Google Sheet runner and the Sheet copy of results have been retired.)

One more subsystem lives beside it: `scripts/stocks/` collects stock bars for a watchlist, forecasts them and serves a dashboard ([docs/stocks.md](docs/stocks.md)).

## How it works

```mermaid
flowchart LR
    P[Phone browser] -->|Tailscale| W[scripts/web app]
    W -->|subprocess| R[scripts/run_script.py]
    R -->|main params| T[scripts/*.py]
    R --> D[(data/script.db runs table)]
```

| Component | What it is |
|-----------|-----------|
| Web UI | `scripts/web/` (`engine.py`, `app.py`, `static/index.html`), run as `remote-worker-web.service`; see [docs/web-ui.md](docs/web-ui.md) |
| Script runner | `scripts/run_script.py`: runs one script as its own process, validates parameters, records the run |
| Tasks | `scripts/*.py`, one module per task, each with a `main()` returning `(success, message, details)` |
| Pi health | `pulse-sample.timer` runs `scripts/pulse_monitor.py --sample` every 5 minutes; the readings are in `scripts/utils/health_metrics.py` |

## Quick start

1. On the Pi: `bash setup_initial.sh`, then `bash scripts/web/deploy/install_web.sh` (installs the service, the health timer and Tailscale).
2. Open the address the installer prints on your phone (Tailscale on) and run `test_connection` (checks the Pi is working correctly) or `prime_hunter`.

Full steps: [docs/setup.md](docs/setup.md). On a laptop: `python tools/dev.py control`.

## Adding a script

Create `scripts/my_task.py` with a `main(params=None)` that returns `(success, message, details)` and a literal `PARAMS` list. It appears on the page by itself. Template and rules: [docs/scripts.md](docs/scripts.md).

## Repository layout

```
scripts/
  run_script.py            runs one task script as its own process
  web/                     the web UI (engine, API, page, deploy units)
  utils/params.py          PARAMS validation, NOT_TASK_SCRIPTS
  utils/script_db.py       per-script SQLite databases (data/<script>.db)
  utils/collector_base.py  code shared by the stocks collector
  utils/health_metrics.py  Pi health readings
  db_report.py             shows what is stored in those databases
  restart_pi.py            restarts the web service or reboots the Pi
  test_connection.py       checks the Pi is working (health, folders, clock, network, services)
  prime_hunter.py          example task with parameters
  git_pull_update.py       pulls the latest code on the Pi
  pi_sync.py               installs packages and stocks timers from the web page
  pulse_monitor.py         Pi health sampler (run by pulse-sample.timer)
  stocks_collect.py, stocks_forecast.py, stocks_update.py   run collector jobs from the page
  stocks/                  the data subsystem (collector, dashboard, deploy units)
  other-ideas.py           notes for future scripts (not runnable)
  marimo/                  marimo notebooks by subject (results, forecasts, models, evidence, system),
                           cards on the control panel Marimo tab (read-only apps)
tools/dev.py             run the web UI, a dashboard or the notebooks locally with hot reload
tests/                   offline pytest suite (uv run pytest)
docs/                    setup, reference, ideas
setup_initial.sh         Pi first-time install
raspi-helper.sh          SSH helper functions for the dev machine
pyproject.toml           dependencies and the project version
CHANGELOG.md             what changed in each version
OBJECTIVE.md             what the repo is for and how progress is judged (read first for stocks work)
logs/                    runtime logs (generated)
data/                    SQLite databases (generated, gitignored)
.claude/                 guidance for Claude Code
```

## Documentation

| Doc | Contents |
|-----|----------|
| [OBJECTIVE.md](OBJECTIVE.md) | What the repo is for, the stocks goal (champions and profit), how progress is judged, the current focus |
| [docs/setup.md](docs/setup.md) | Flashing and connecting to the Pi, install, service management, helper script, troubleshooting |
| [docs/scripts.md](docs/scripts.md) | How scripts run, writing scripts, the included scripts, versioning |
| [docs/web-ui.md](docs/web-ui.md) | The web UI: purpose, design, how to use it |
| [docs/notebooks.md](docs/notebooks.md) | Marimo notebook tabs: how they run, adding one, setup |
| [docs/stocks.md](docs/stocks.md) | The stocks subsystem |
| [docs/models.md](docs/models.md) | Stocks forecasting models: what each does, strengths, weaknesses, when to trust it |
| [docs/vintages.md](docs/vintages.md) | Stocks forecast vintages: how a forecast changes after retraining, the stored paths and the Vintages page |
| [docs/faq.md](docs/faq.md) | Quick answers: does the Pi auto-update, what needs a restart |
| [docs/ideas.md](docs/ideas.md) | Every idea not yet built: scripts, the web UI, stocks |
| [docs/knowledge/](docs/knowledge/) | Reference notes: symbolic regression, SD card recovery on Windows |

## Limitations

Task scripts are started by a person from the page; there is no scheduler for them (the stocks collector and the health sampler use systemd timers). Scheduling is the first idea in [docs/ideas.md](docs/ideas.md).

## License

Open source, intended for personal and educational use.
