# Repository Structure

```
RaspPi-Remote-Worker/
├── scripts/
│   ├── run_script.py          # Runs one task script as its own process (used by the web UI)
│   ├── web/                   # Web UI: engine.py, app.py, health.py, docs.py (Docs tab), notebooks.py (notebook list + server), static/index.html, deploy/ (units, timer, install_web.sh, install_notebooks.sh)
│   ├── test_connection.py     # Sheet connectivity check
│   ├── prime_hunter.py        # Example parameterised task
│   ├── restart_pi.py          # Schedules a web-service restart or Pi reboot via sudo + systemd
│   ├── db_report.py           # Reports contents of data/*.db (task + CLI)
│   ├── git_pull_update.py     # Pi self-update (pull, uv sync, restart-needed report); no ControlPanel
│   ├── pi_sync.py             # Installs packages and grid/stocks timers (Pi tab)
│   ├── pulse_monitor.py       # Pi health sampler, run by pulse-sample.timer (not a page task)
│   ├── grid_collect.py, stocks_collect.py, stocks_forecast.py   # Run collector jobs from the page
│   ├── marimo/                # Marimo notebooks (one .py each), cards on the web UI's Marimo tab; see docs/notebooks.md
│   ├── grid/                  # GB grid collector + Dash dashboard (own timers); see docs/grid.md
│   │   ├── collect.py, seed_demo.py
│   │   ├── collector/         # fetch (elexon, agile, gsp), gsp_units.py (data), store (data/grid.db), summarise, prune, CLI
│   │   ├── dashboard/         # Dash app, queries.py, pages/
│   │   └── deploy/            # systemd timers and install_grid.sh
│   ├── stocks/                # Stock bar collector, forecaster and dashboard (own timers); see docs/stocks.md
│   │   ├── collect.py, forecast.py, seed_demo.py
│   │   ├── explore.py         # Pure statistics for the stocks notebooks (scripts/marimo/stocks_*.py)
│   │   ├── collector/         # config (watchlist), store (data/stocks.db), Yahoo fetch, CLI
│   │   ├── forecaster/        # baseline models and the scoring engine
│   │   ├── dashboard/         # Dash app, queries.py, pages/
│   │   └── deploy/            # systemd timers, dashboard unit, install scripts
│   ├── other-ideas.py         # Notes for future scripts (not runnable)
│   └── utils/
│       ├── control_panel.py   # ControlPanel + ScriptStatus (Sheet login, Log and System Health writes)
│       ├── script_db.py       # Per-script SQLite DBs (stdlib); run_script.py records each run here
│       ├── params.py          # PARAMS validation, NOT_TASK_SCRIPTS
│       ├── collector_base.py  # Code shared by the grid and stocks collectors
│       └── health_metrics.py  # Pi health readings (sampler and page)
├── tools/dev.py               # Run the web UI, a dashboard or the notebooks locally with hot reload
├── tests/                     # Offline pytest suite (uv run pytest)
├── docs/
│   ├── setup.md               # Setup, service, helper script, troubleshooting
│   ├── scripts.md             # How scripts run, writing scripts, Sheet mirror, included scripts
│   ├── web-ui.md, notebooks.md, grid.md, stocks.md
│   ├── script_ideas.md        # Script backlog (ideas)
│   ├── improvements.md        # Open improvements (proposed)
│   ├── knowledge/             # Symbolic_Regression, SD_CARD_FORMAT
│   └── notes.md               # gitignored scratch (private; do not read or copy)
├── setup_initial.sh           # Pi first-time setup
├── raspi-helper.sh            # SSH helper functions (source it)
├── pyproject.toml, uv.lock    # Dependencies (uv) and the project version; lock must match the version
├── CHANGELOG.md               # One entry per version
├── README.md
├── credentials.json           # SECRET, gitignored
├── .raspi-config              # Pi IP for the helper script (gitignored, private)
├── logs/                      # Runtime logs (gitignored)
├── data/                      # SQLite DBs, created at runtime (gitignored)
└── .claude/                   # This directory
```

## Where new things go

| Adding | Location |
|--------|----------|
| A task the Pi should run | `scripts/<name>.py` following [SCRIPT_CONTRACT.md](SCRIPT_CONTRACT.md) |
| Shared helper code | `scripts/utils/` |
| Code the grid and stocks collectors both need | `scripts/utils/collector_base.py` |
| Documentation for a script | a short paragraph in `docs/scripts.md` |
| Setup or ops reference | `docs/setup.md` |
| General learning notes | `docs/knowledge/` |
| A half-formed script idea | `docs/script_ideas.md` |
| A proposed change to the web UI or scripts | `docs/improvements.md` |
| A local launcher for an app | `tools/dev.py` |
| A test for pure logic | `tests/` (offline only) |
| Pi-side automation | `*.sh` next to the thing it installs (`scripts/<product>/deploy/`) or root-level for first-time setup |

## Surface area policy

- Keep the web engine and `ControlPanel` small; new behavior belongs in scripts first.
- Do not create new top-level directories or CI config unless requested (`tools/` and `tests/` exist).
- Do not create supplementary examples or scaffolding unrequested.
- Scripts put `scripts/` on `sys.path` with `sys.path.insert(0, str(Path(__file__).parent))` and import `from utils...`. Keep that pattern.
