# Ideas

Everything proposed and not built, in one place. It replaces `docs/improvements.md`, `docs/script_ideas.md` and the open part of the local stocks backlog (`debug/stocks/ARCHIVE/4-stocks-future-ideas.md`), merged on 2026-11-29.

**Status of everything here: idea, not implemented.** Nothing on this page is a plan. Before building one, scope it (`/scope`) and check it against the ask-first list in `.claude/CLAUDE.md` (schema, systemd, dependencies). When an idea is built, delete it here and document it where it belongs; [CHANGELOG.md](../CHANGELOG.md) keeps the history. Stocks ideas keep their old numbers (S2, S25, ...) so older notes still point at the right one. Every stocks idea below that is still wanted has a local scope stub in `debug/stocks/future/` (one folder each, gitignored); stale ones are in `debug/stocks/ARCHIVE/`.

Cost: **S** under an hour, **M** a session, **L** needs design first. **Ask** marks a change that needs agreement first (schema, systemd unit, dependency).

## Running task scripts

| Idea | Why | Cost |
|---|---|---|
| **Scheduling.** A script declares a literal `SCHEDULE`, and a small systemd timer (written by `pi_sync`) runs it through `run_script.py` | Every run needs a person to press Run today; monitoring and data-pull scripts need this. The stocks and pulse jobs use their own timers instead | L, Ask |
| **Failure notification.** Push or email when a run, a collector or the nightly stocks unit fails | An unattended job failing is only noticed by opening the page. Would also carry S5 (model changes) | M |
| **Restart after an update.** `git_pull_update` restarts the web service itself when the pull touched `scripts/web/` or `utils/` | Today it reports "restart needed" and `restart_pi` mode `web` is a second step | M, Ask |
| **Longer or detached runs.** A per-script timeout above 30 minutes, or a run that outlives the page | Needed by every long-running idea below | M, Ask |
| **Result files.** Bulky output goes to a file in `data/`, and the result carries its path | `prime_hunter` still returns every prime in `details` | S |
| **Systemd `PATH`.** Add `/usr/local/bin:/usr/bin:/bin` to the web unit's `PATH` | Scripts cannot call `git` and other system tools by name (`git_pull_update` searches `/usr/bin` as a workaround) | S, Ask |

## New task scripts

Each must finish within the timeout and fit the Pi's ARM CPU and memory. Prefer the standard library; a new dependency is an ask-first change.

**Work today (seconds to minutes, started from the page):**

| Script | What it does | Parameters |
|---|---|---|
| `network_check.py` | Ping the gateway and a public host, report public IP and DNS | hosts |
| `log_cleanup.py` | Delete or rotate old files in `logs/`, with a dry run first | days to keep |
| `service_report.py` | `systemctl status` and the last lines of each service's log | lines |
| `weather_fetch.py` | Forecast from Open-Meteo (no key) for a location | lat, lon |
| `url_status.py` | HTTP status and latency for a list of sites | urls |
| `monte_carlo_pi.py` | A short seeded Monte Carlo: a safe test of parameter handling | samples, seed |

**Need scheduling or long runs first:**

| Idea | Needs |
|---|---|
| Hourly API poll into SQLite (ETL) | Scheduling |
| Change-point detector (CUSUM or Bayesian) on a polled series, with state stored per timestamp | Scheduling, a state table |
| MCMC posterior updates (PyMC) every few hours on the last 30 days | Long runs, a memory check on the Pi, a new dependency |
| Symbolic regression with `gplearn` (see `docs/knowledge/Symbolic_Regression.md`) | Long runs, checkpoints to disk, a new dependency |
| Parameter sweep of a differential equation (stable islands, chaotic transitions) | Long runs, result files |
| Optuna trial worker against a shared database | Long runs, a reachable database |
| Polite, rate-limited scraping for a corpus; a literature graph (arXiv metadata, NetworkX centrality) | Scheduling, a terms check |

## Energy data

The earlier GB grid collector and dashboard were removed in 0.25.0 (recoverable from git history before that version). Local notes in `debug/LATER/energy/` (gitignored). Each should start as a notebook before it becomes a collector.

| Idea | Why |
|---|---|
| **Carbon intensity.** GB generation mix and Scotland's regional mix from the National Grid ESO Carbon Intensity API | Reads the grid data against what the grid is running on, particularly wind's share |
| **Modelled wind** for Scotland from Open-Meteo, manual fetch first | Context for the grid data |
| **Energy dashboard direction.** Show what has been collected and derived, with forecasts and their accuracy tracked, as the stocks pipeline does | The grid collector was removed; this would start again from a notebook |

## Stocks: evidence

| # | Idea | Why | Cost |
|---|---|---|---|
| S25 | A non-overlapping scoring view (one forecast per hold window) with a bootstrap range on P&L per trade, on the dashboard | Daily-issued forecasts overlap, so counts overstate independent samples. The notebooks show block-bootstrap ranges; the dashboard does not | M |
| S28 | The assigned model's P&L split into long calls and short calls, per stock | A model that only works in one direction is a common false positive, and in a rising market shorts look worse than they are | S |
| S2 | Replace the fixed 20% stickiness margin with a test on the per-trade difference (bootstrap or Diebold-Mariano) | A fixed margin ignores how noisy the P&L is, and guards poorly against picking the best of many by luck. The *why this model* notebook already shows the bootstrap of the gap | L |
| S24 | Score against the market as well as always-long (VUSA, or the stock's own index), and show the excess | Separates skill from just being long in a rising market | M |
| S26 | Calibration on the Models page: band coverage against 80%, and how often a "60% chance" came true | Shows whether the chance figures mean anything. The *reading a suggestion* notebook does this for one model | M |
| S4 | Tune the windows and minimum trades per hold length | 60 days and 100 trades may leave 10 and 21-day holds without a winner for a long time. Look at real data first | S |
| - | A direction threshold that grows with the hold length | 0.15% is the same for a 1-day and a 21-day hold, though a 21-day move is far noisier | S |

## Stocks: trading realism

| # | Idea | Why | Cost |
|---|---|---|---|
| S9 | Costs per exchange (UK stamp duty, wider spreads on small caps) instead of one 10 bps | One flat cost flatters some stocks and punishes others | M |
| S27 | A long-only switch on Suggestions and What if | Many UK retail accounts (an ISA) cannot short | S |
| S8 | Cap the number of open trades, and size by confidence | Overlapping trades can tie up more than one stake; What if ignores this | M |
| S30 | Exchange holiday calendars for target days | A target on a holiday is scored `skipped_no_bar`, and the "sell by" date shown is wrong | M |
| S17 | Order tickets: entry, target and stop on a card | Depends on the suggestions being trustworthy first | L |

## Stocks: more models

Cheapest first. The model docs are in [models.md](models.md).

| Idea | Cost |
|---|---|
| Moving-average crossover, and longer or volatility-scaled momentum (numpy, no new dependency) | S |
| A local linear trend model (statsmodels `UnobservedComponents`, already installed) | S |
| Cross-sectional momentum: rank the stocks against each other instead of forecasting each alone | M |
| More AutoGluon models through `AG_HYPERPARAMETERS` (PerStepTabular, Chronos-Bolt): config only, but heavier on the Pi. Measure the current one (`ag_direct`) on the Pi first | S |
| Anything from a new library (statsforecast, `arch` for GARCH bands, scikit-learn) | M, Ask |

## Stocks: vintages

Built: [vintages.md](vintages.md). Not built:

| # | Idea | Why | Cost |
|---|---|---|---|
| S31 | Run the previous model version on the new day's data, so a retrain is compared with the same inputs | Day to day, the model and the data it has seen both change; this separates the two. Doubles the daily forecast work | L |
| S32 | A retention policy for `forecast_paths` (keep every vintage for the assigned models and a thinned set for the rest) | About 140 MB a year for the full watchlist and the weekly backup copies it | M |
| S33 | Alert when a forecast shifts sharply between two vintages | A jump with no new information is worth a look | S |
| S34 | Judge calibration from the earlier stated band width, not only coverage | Shows whether a wider band at issue time meant a harder day | M |

## Stocks: dashboard and phone

| # | Idea | Why | Cost |
|---|---|---|---|
| S11 | Check every page in a real phone browser, then a screenshot script for regressions | The phone layout was only seen in headless Chrome at about 500 px | S |
| S12 | Add-to-home-screen support (web manifest and icon) | Opens like an app from the phone | S |
| S5 / S39 | Say when a stock's assigned model changes: a line after each forecast run, and a notice on the page | `champion_history` records changes but nothing reports them | M |
| S14 | Card view for the Models leaderboard and per-stock table on phones | They are still wide tables that scroll sideways | M |
| S15 | A "Today" strip on Suggestions: number of ideas, the best one, last data time | One glance without scrolling | S |
| S13 | A bottom tab bar instead of the menu button | Only if the menu proves slow in practice | S |
| S16 | Cache the leaderboard and pooled winner for a minute | Every page load recomputes every model's record | S |

## Repo and Pi hygiene

- `docs/notes.md` (gitignored) holds private details and should not live in the repo folder.
- On the Pi, remove the retired `remote-worker.service` (steps in [setup.md](setup.md#6-web-ui-service), `--stop-sheet-runner`).
- An old `credentials.json` (the retired Sheet's service-account key) may still sit in the repo folder: delete it and revoke the key in Google Cloud.
