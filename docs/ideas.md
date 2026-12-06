# Ideas

Everything proposed and not built, in one place. It replaces `docs/improvements.md`, `docs/script_ideas.md` and the open part of the local stocks backlog (`debug/stocks/ARCHIVE/4-stocks-future-ideas.md`), merged on 2026-11-29.

**Status of everything here: idea, not implemented.** Nothing on this page is a plan. Before building one, scope it (`/scope`) and check it against the ask-first list in `.claude/CLAUDE.md` (schema, systemd, dependencies). When an idea is built, delete it here and document it where it belongs; [CHANGELOG.md](../CHANGELOG.md) keeps the history. Stocks ideas keep their old numbers (S2, S25, ...) so older notes still point at the right one. Most stocks ideas below have a local scope stub in `debug/stocks/future/` (one folder each, gitignored); The rows under "Stocks: champions" and "Stocks: cleanup decisions" (added 2026-12-06) have no stub; each row carries its own reason, and the goal and working defaults are in [OBJECTIVE.md](../OBJECTIVE.md).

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
| **Clearer stocks buttons on the control panel.** Group the stocks actions by what they do and say what each one runs | The stocks buttons do not flow and it is unclear what they do (user, 2026-12-05). 0.34.0 fixed accessibility only. The page is `scripts/web/static/index.html` | M |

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
| S28 | The assigned model's P&L split into long calls and short calls, per stock | A model that only works in one direction is a common false positive, and in a rising market shorts look worse than they are. The placebo run found real sells worse than luck at long holds (21 days: -4.9% each over 84 sells, placebo +0.5%), though those 84 are overlapping calls on a few stocks, so it is a pattern to look at, not a proof | S |
| S2 | Replace the fixed 20% stickiness margin with a test on the per-trade difference (bootstrap or Diebold-Mariano) | A fixed margin ignores how noisy the P&L is, and guards poorly against picking the best of many by luck. The *why this model* notebook already shows the bootstrap of the gap | L |
| S24 | Score against the market as well as always-long (VUSA, or the stock's own index), and show the excess | Separates skill from just being long in a rising market | M |
| S26 | Calibration on the Models page: band coverage against 80%, and how often a "60% chance" came true | Shows whether the chance figures mean anything. The *reading a suggestion* notebook does this for one model | M |
| S4 | Tune the windows and minimum trades per hold length | 60 days and 100 trades may leave 10 and 21-day holds without a winner for a long time. Look at real data first | S |
| - | A direction threshold that grows with the hold length | 0.15% is the same for a 1-day and a 21-day hold, though a 21-day move is far noisier | S |

## Stocks: champions

The goal is in [OBJECTIVE.md](../OBJECTIVE.md): following the suggestions should make the most profit, and a champion should be the most profitable and the most accurate model for its stock and hold length. Measured on 2026-12-05 (10 stocks, 400-day replay): followed suggestions trail buy-and-hold at 5 to 21 days and sells lose money. **Placebo run, 2026-12-06** (built in 0.35.2, [stocks.md](stocks.md#is-a-champion-luck-the-placebo-run); 12 rounds, models with no skill put through the same replay): luck alone crowned 4.4 of the 50 pairs on the last day (1 to 10) against the real 7, and 17.8 pairs at some point (13 to 23) against the real 19, so the count of champions cannot be told from luck. Following placebo suggestions earned about nothing (21 days: +0.05% a suggestion, range -0.10 to +0.36), and the real +0.22% sits inside that range, so no hold length shows a profit that luck cannot explain. The real models did hold the title on more days than any placebo round (8.5% of suggestion-days against 1.9 to 7.3%), the one sign of something. Real sells were worse than luck at long holds (21 days: -4.9% each over 84 sells, placebo +0.5%). The rounds share one history, so read the middle as the answer and the range as indicative. None of the ideas below is built, and they have no scope stubs. The open definition questions (which of profit and accuracy wins, which sample, the significance test) are listed in OBJECTIVE.md with working defaults, which are placeholders until the user answers; take them as the default, say so, and change the champion rule only in line with them.

| # | Idea | Why | Cost |
|---|---|---|---|
| - | Set the significance bar with the placebo run: let it take `CHAMPION_SKILL_P` and the minimum trades, find the setting where placebos crown about one pair or none, and count how many real champions survive it | The rule at p at most 0.10 lets luck crown about 4 pairs in 50 (placebo run), so about 4 of today's 7 are expected to be luck. This answers "keep the Diebold-Mariano requirement, and any multiple-testing correction" in OBJECTIVE.md with a number instead of a guess. It needs no new data | S |
| - | Judge champions on timing alpha, buys and sells separately: the outcome after the call minus the stock's own average, an overlap-aware t, both halves of the sample agreeing | A buy earns exactly what always-long earns, so the "ahead of always-long" gate can only be passed through sells; error on the median return is mostly drift | M |
| - | Prove the model across stocks and holds first, then assign per stock among proven models, shrunk toward the pooled result | Picking the best of 50 pairs mostly picks luck (the placebo run: 4.4 lucky champions on the last day against the real 7): the 10 stocks are about 2.9 independent bets, and the smallest edge provable in the 19-month window is about 2.2% per 21 days | L |
| - | A headline measure on the dashboard: followed-suggestions profit against buy-and-hold and against cash, per hold length, walk-forward, with an overlap-aware interval | The stored `replay` suggestions hold the data. It is the number every rule change should be judged by | M |
| - | Market-neutral pooled ridge: target the stock's return minus the cross-section's, features demeaned per day | Skill can no longer be drift, and a sell becomes "underperformer in a weak market" with its own gate | M |
| - | Aim the hourly features at the 1-day hold: buys only until sells prove themselves, and a no-trade zone in units of the band | The one hold where drift cannot flatter a buy. The hourly ridge models show a thin 1-day lead that needs replicating, and it only survives costs up to about 14 to 21 bps (see S9) | M |
| - | Daily-only features for the long holds: 12-1 month momentum, distance from the 52-week high, volume shock, market-adjusted 1-week reversal (numpy, no new dependency) | Uses the 1,500 daily bars the ridge models ignore. Expect small effects that only show across stocks | M |
| - | Shrink each forecast by the slope of outcome on forecast from the model's own backtest (between 0 and 1) | `ridge_pooled` is 2.2% worse than naive at 21 days because it predicts moves it cannot back up | S |
| - | An act-or-skip meta-model: a calibrated chance that a call earns after costs, from signal-to-noise, model agreement, volatility and earnings inside the window | The confidence half of the purpose. Needs more evidence first | L |
| - | Show two confidences on each suggestion (how proven the model is, and the expected move against costs), and say "no trade (stay in cash)" instead of "hold" | "Hold" reads as "keep what you own", but the default stance is cash | S |

## Stocks: cleanup decisions

From the redundancy audit of 2026-12-06. The safe part is built (0.35.1: 5-minute leftovers, unused features, one drift definition, stale text). What is left changes documented behaviour, the schema or a dependency, so it needs a decision first. Each row below carries its reason.

| # | Idea | Why | Cost |
|---|---|---|---|
| - | Remove the pooled winner (the model with the best profit over 60 days across all stocks), so "no champion" means naive everywhere, and use one definition of "proven" on Decide, Suggestions and the champion rule | The pooled winner ranks on profit with no skill test, and `decision.verdict` and `standing.qualifying` can disagree on one screen. "Winner (auto)" with no stock chosen would mean naive | M |
| - | One stored record for "the suggestion": the Suggestions page and the phone digest read the stored live row instead of recomputing it | The page, the notification and the Ledger can disagree after a partial run. The digest also imports the dashboard's `queries`, against the rule that jobs do not import each other | M |
| - | Narrow `forecast_paths`: store the full path only for the assigned models and naive, or stop at the five stored horizons | Every model forecasts steps 1 to 21 each night (about four times the ridge fits) and the table grows about 140 MB a year, yet vintages do not feed champion selection. Measure the first Pi week first | M |
| - | Freeze the seven explainer notebooks (`predictability`, `backtest`, `hourly_features`, `suggestion`, `agreement`, `price_forecasts`, `what_if`) as static snapshots (`/notebook-snapshot`) and stop serving them live, with `explore.py` | About 1,600 lines that explain a result instead of judging a champion. Decide first whether the rule models (momentum, mean reversion, trend), now only in `stocks_backtest`, are wanted as yardsticks | M |
| - | Trim the pages that overlap (Decide, What if, FAQ), and make the `stocks_update` card run `ag-run` as `stocks-nightly.service` does | None of them measures the headline, and the card and the timer do different things | M |
| - | Drop `statsmodels` and `requests` from the `stocks` extra | Neither is imported (`yfinance` brings `requests`). Decide together with "A local linear trend model" under more models, which would use `statsmodels` | S, Ask |

## Stocks: trading realism

| # | Idea | Why | Cost |
|---|---|---|---|
| S9 | Costs per exchange (UK stamp duty, wider spreads on small caps) instead of one 10 bps | One flat cost flatters some stocks and punishes others. Trading 212 charges no commission, but by search summaries (not yet checked on their page) a GBP-funded US share pays about 30 bps round trip in currency conversion and a UK share about 50 bps with stamp duty. It only decides the 1 to 2 day holds. Check one real round trip in the Trading 212 history first; scores change, so rebuild | M |
| S27 | A long-only switch on Suggestions and What if | Many UK retail accounts (an ISA) cannot short. **Decided against on 2026-12-05:** sells stay, scored as if stock backed them, so the sell side has to earn its profit | S |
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
| - | A `/grill-me` pass on the marimo notebooks, so they teach the concepts alongside the numbers | Wanted so the concepts are easier to follow while viewing the notebooks (user, 2026-12-05). Not started; settle the explainer-notebook decision under cleanup decisions first | S |

## Repo and Pi hygiene

- `docs/notes.md` (gitignored) holds private details and should not live in the repo folder.
- On the Pi, remove the retired `remote-worker.service` (steps in [setup.md](setup.md#6-web-ui-service), `--stop-sheet-runner`).
- An old `credentials.json` (the retired Sheet's service-account key) may still sit in the repo folder: delete it and revoke the key in Google Cloud.
