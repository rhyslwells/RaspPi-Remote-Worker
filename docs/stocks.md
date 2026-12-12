# Stocks

`scripts/stocks/` collects daily and hourly stock bars for a watchlist, forecasts them 1 to 21 trading days ahead (forecasts are daily; the hourly bars are model inputs), scores every forecast as a simulated trade, and shows the results on a phone-first Dash dashboard. It runs on systemd timers, separate from the web UI, jobs share `data/stocks.db` and nothing imports another job's code.

It is about **holding for days, not day trading**, and it is an experiment, **not financial advice**: the question is whether any model beats doing nothing (naive) and simply buying (always-long) after costs. 

**The purpose of the application is that following its suggestions makes the most profit, and that each suggestion is confident in its capability. The main objective is to build models that provide champions for stocks.** For each stock and hold length (1, 2, 5, 10 and 21 trading days), a champion makes the most money after costs and is the most accurate forecast, ahead of every other model and the baselines (naive, seasonal_naive, always-long). Hourly bars are the inputs; forecasts are daily and nothing trades hourly. Today's rule is stricter on accuracy and uses profit as a gate (see [Which model is suggested](#which-model-is-suggested)). A stock with no champion gets naive's hold, which is a valid answer: suggestions assume you hold no position, so "hold" means stay in cash, not keep what you own; a sell is scored as if shares were backing it (a short trade that makes money when the price falls). What each model does: [models.md](models.md). Explanations you can click through on real data: the stocks notebooks in [notebooks.md](notebooks.md).

## How it runs

```mermaid
flowchart LR
    Y[Yahoo daily and hourly bars<br/>and GBP rates] -->|collect.py fetch| D[(stocks.db)]
    D -->|forecast.py ag-run<br/>optional, one model| D
    D -->|forecast.py run| F[issue forecasts,<br/>score matured ones,<br/>assign a model per stock,<br/>record the ledger]
    F --> D
    D --> W[dashboard:<br/>Suggestions, Decide, What if,<br/>Models, Ledger, Status]
```

One unit does the night's work: `stocks-nightly.timer` (Mon-Fri 22:15 UK, `Persistent=true`, so a night the Pi was off runs at the next boot) starts `stocks-nightly.service`, which runs `collect.py fetch` (daily bars, GBP rates, then hourly bars; the hourly part is best effort), then `forecast.py ag-run` (best effort; prints "skipped" without the `autogluon` extra), then `forecast.py run`. A failed fetch stops the forecast. Both steps fill in every day missed. `stocks-notify.timer` (Mon-Fri 09:00 UTC, the zone is in the unit so it ignores the Pi's timezone) sends the phone notification described under Notifications below. Other timers: `stocks-backup` Sundays 04:00 (newest 4 copies kept) and `stocks-prune` Sundays 04:30.

Every step can also be run by hand, from the control panel's Stocks tab (`stocks_collect`, `stocks_forecast`, or `stocks_update` for fetch then run) or from a shell (see [Commands](#commands)).

## Watchlist

Ten tickers: AMZN, MSFT, GOOGL, NFLX, AAPL, V, SAP, JPM, SHEL, COST. They are `WATCHLIST` in `scripts/stocks/collector/config.py`, as `(ticker, exchange)`. The exchange sets the Yahoo suffix: `LON` -> `.L`, `TSE` -> `.TO`, `ETR` -> `.DE`, `NASDAQ` and `NYSE` -> none. LSE prices are in pence and stored raw.

To add a ticker: add it, `collect.py backfill --symbol X`, `collect.py check --symbol X`, then `forecast.py backtest --symbol X` to give the models a record on it, and `forecast.py replay` so the stock pages show its history. A command with no `--symbol` covers the whole watchlist.

## Commands

```
python scripts/stocks/collect.py fetch                    # whole watchlist, only the bars missing since the newest stored
python scripts/stocks/collect.py fetch --symbol AAPL SAP  # pick tickers
python scripts/stocks/collect.py fetch --dump SHEL        # print parsed bars, write nothing
python scripts/stocks/setup.py --all                      # first run on a new machine: the whole sequence below, resumable
python scripts/stocks/collect.py backfill --days 1500     # one-off: years of daily bars for the whole watchlist
python scripts/stocks/collect.py backfill --symbol AAPL --days 1500   # one-off: years of daily bars, one ticker
python scripts/stocks/collect.py backfill --symbol AAPL --interval 1h # one-off: up to 700 days of hourly bars (the model inputs)
python scripts/stocks/collect.py check --symbol AAPL      # audit stored bars (read-only)
python scripts/stocks/forecast.py backtest --symbol AAPL MSFT --holdout-days 400 [--rebuild]
python scripts/stocks/forecast.py run                     # closes since the last run, then score what matured
python scripts/stocks/forecast.py ag-backtest --symbol AAPL --holdout-days 60   # the AutoGluon model (slow); use 400 to judge it against the others (20 fits, about 75 s for 10 stocks locally)
python scripts/stocks/forecast.py replay [--symbol AAPL] [--window-days 600]   # rebuild the walk-forward suggestions
python scripts/stocks/forecast.py wipe --yes              # delete all forecasts, scores, ledger rows and champions (bars kept, no backup)
python scripts/stocks/forecast.py status                  # is every model writing? (read-only)
python scripts/stocks/forecast.py headline [--source replay|live]   # what following the suggestions earned, against cash and buy-and-hold (read-only)
python tools/stocks_placebo.py [--rounds 12] [--symbol AAPL]   # how many champions come from luck alone (scratch copy, read-only on stocks.db)
python tools/stocks_placebo.py --skill-p 0.10 0.01 --min-trades 30 60   # the same, trying several champion bars
python scripts/stocks/collect.py backup                   # copy stocks.db to data/backups/
python scripts/stocks/collect.py prune                    # trim run history
```

The control panel jobs take the same choices: `stocks_collect` (fetch, backfill with a bar size of 1d or 1h, check), `stocks_forecast` (run, backtest, ag_backtest, status).

## Data

`stocks.db` (SQLite, WAL, schema v9; migrations are append-only in `collector/db.py`):

| Table | Holds |
|---|---|
| `symbols` | ticker, exchange, currency, time zone (feeds the dashboard pickers) |
| `bars_1d` | daily bars, by exchange-local trading day |
| `bars_1h` | hourly bars, by UTC bar start (raw prices); the input of the ridge models. Yahoo offers about 730 days, `backfill --interval 1h` loads up to 700 |
| `model_params` | the newest fit of each ridge model (per stock and hold length, or `ALL` for the pooled one), written by live runs |
| `fx_1d` | daily GBP exchange rates (`FX_PAIRS`), for showing prices in pounds |
| `forecasts` | append-only: one row per stock, model, issue time and hold length, with the median, q10, q90, chance of a rise and the call (long, short or no trade) |
| `forecast_paths` | append-only: every step 1 to 21 of each model's forecast path per stock and issue day (median, q10, q90, `trained_at`, `model_version`, `live` or `backfill`); what the Vintages page draws. See [vintages.md](vintages.md) |
| `forecast_evals` | one scored simulated trade per forecast once its target day has a bar |
| `suggestions` | one row per stock, hold length, day and source (`live`: written by the nightly run; `replay`: the walk-forward replay): action (buy, sell, hold), model, reason code, the reason as JSON and as a sentence |
| `champions`, `champion_history` | each stock's assigned model per hold length, and every change of it |
| `paper_trades` | the ledger: forecasts recorded by live runs at the moment they were made |
| `collector_runs` | run history (pruned after `RUN_HISTORY_DAYS`) |
| `bars_5m` | no longer filled (5-minute bars were dropped in 0.19.0); old rows stay |

History is loaded once per ticker with `backfill`; after that `fetch` asks only for bars back to the ticker's newest stored bar (at least `DAILY_LOOKBACK_DAYS`, at most `DAILY_BACKFILL_MAX_DAYS`), so missed nights fill themselves in. Hourly bars work the same way (`HOURLY_LOOKBACK_DAYS`, `HOURLY_BACKFILL_MAX_DAYS`); a bar still forming in the current hour is never stored.

## Forecasts and scoring

- **Models** are in `forecaster/models.py` (baselines, the two ridge models, an ensemble), `forecaster/features.py` (the hourly-bar features) and `forecaster/ag.py` (the optional AutoGluon model). Each one and when to trust it: [models.md](models.md). Every model forecasts only on days that have hourly features (at least 4 hourly bars), so all models cover the same days; the ridge models read the hourly bars, `ag_direct` does not (see [models.md](models.md#the-autogluon-model)). A ridge model that has too little training data also abstains.
- **Walk-forward.** A forecast issued on a day uses only the closes up to that day. A backtest is "issue on each of the last N trading days, then score"; the nightly run is the same with N covering the days since the last run (at most `CATCHUP_MAX_DAYS`). `tests/test_stocks_models.py` checks the models for look-ahead.
- **Scoring.** Each forecast becomes a trade at `STAKE_GBP` (£10): long if the median move is above `DIRECTION_THRESHOLD_BPS` (0.15%), short if below minus that, otherwise no trade. It opens at the issue close and closes at the target close, net of `COST_BPS` (10 bps), and is compared with always-long over the same window. A target on an exchange holiday is scored `skipped_no_bar`.
- **Overlap.** Forecasts issued on consecutive days for the same hold share most of their price path, so scored counts overstate the independent samples. The dashboard's evidence and the notebooks allow for this.

## Which model is suggested

- **Per stock** (`forecaster/standing.py`, after every run): over the last `CHAMPION_STOCK_WINDOW_DAYS` (600), a real model (never a baseline) is ranked on **error skill** (`1 - MAE_model / MAE_yardstick` on the return) against three yardsticks on the same days: naive (predicts 0), drift (the last 60 sessions' average pace carried forward, so leaning long in a rising market does not count) and `seasonal_naive`. It needs positive skill that a one-sided Diebold-Mariano test (allowing for overlapping targets) finds real, `CHAMPION_SKILL_P` (p at most 0.10), against naive and drift, and positive skill against seasonal_naive; it is ranked on the smallest of the three and must then pass a profit gate: `CHAMPION_STOCK_MIN_SAMPLE` (30) scored trades on that stock, a positive average after costs, and a lead over always-long and naive. No model qualifying means no champion and the suggestion is naive's hold. The sitting model keeps the title unless a challenger's skill beats it by `CHAMPION_MARGIN` (20%). Stored in `champions`, every change in `champion_history`. The Models page also shows each model's **band quality** (share of outcomes inside the q10 to q90 band, aim 80%, and pinball skill against naive's band).
- **Pooled winner** (`queries.champion`, worked out on each page load): all stocks over the last `CHAMPION_WINDOW_DAYS` (60), at least `MIN_SAMPLE` (100) trades, positive and ahead of always-long and naive. It is the pick only where no stock is chosen (Winner (auto) on What if for all stocks, the default of the model pickers); a stock's own suggestion never uses it. Flagged "narrow" when the lead is under 20%.
- A stock with no model of its own gets **naive** (a hold), labelled "No model beat naive after costs": the pages never fall back to an unproven model. There is no "least bad model" tier. Picking a model by hand overrides all of this.

## Suggestions and the replay

The suggestion for a stock and hold length on a day is stored in `suggestions` with its reason (structured fields and a sentence). The nightly `run` stores the live one. `forecast.py replay` rebuilds the past: on each issue day the champion is picked using only forecasts whose target had arrived by then and whose target fell in the last `--window-days` (default 600), with the live rules (30-trade minimum, 20% stickiness), and that day's suggestion is stored as source `replay`. The first days have no champion until 30 trades have matured (longer for long holds), so the replay prints how many days had one. The replay is a better record than a champion's own backtest score, but it is still backfilled, not live out-of-sample: only the ledger is that. The Decide page lists the history with each reason, built from the stored fields rather than the stored sentence (`dashboard/decision.py`, `reason_bullets`): a few short lines that leave out whatever the card and page already say, so rows written before that change read short too. A hold is scored as zero profit and shows what buying would have made.

The *Stocks: why this model* notebook shows these rules applied to each stock, and *Stocks: accurate in which sense?* measures the three readings of "most accurate" (return error, pinball loss, ranking quality) side by side and counts the stocks where they disagree.

### The headline: what following the suggestions earned

`forecast.py headline` (read-only, and the top of the dashboard's Ledger page) is the number every change to the champion rule is judged by ([OBJECTIVE.md](../OBJECTIVE.md)). For each hold length it takes every stored suggestion of one source (`replay` by default, or `live`) whose call has been scored, and shows, as a share of the stake after costs:

- **followed**: what following every suggestion earned. A hold earns 0, so cash is 0. **In market** is the share of suggestions that were a buy or a sell.
- **buy-and-hold**: owning the stock over the same windows with no cost, since it buys once. The **gap** to it is shown but not judged: the default stance is cash, so the rule is in the market on a minority of days and cannot beat owning the stock all the time in a rising market whatever its timing.
- **same exposure** and the **edge**: what a random timer would have earned that is in the market as often as the rule and in the same buy and sell mix, paying the same costs and knowing nothing about when to trade, and followed minus that. The edge is the timing skill. Being bullish in a rising market earns none, and it is zero in expectation for a rule with no skill. This is the number the verdict judges.
- an **80% interval on the edge** that does not count overlapping suggestions as independent: a suggestion is issued every day and a 5-day hold shares its window with the next four, so the edge is averaged over the stocks on each issue day (they move together) and given a Newey-West standard error over the hold length.
- **independent trades** (buys and sells that could be taken one after another on each stock) and the **sells** on their own.

The *Stocks: the headline measure* notebook takes this apart on real rows, including what a different cost assumption would do to it ([notebooks.md](notebooks.md)).

The verdict applies the first four tests of "Done when" in OBJECTIVE.md: above cash; above the random timer with the interval's lower end above zero; at least `HEADLINE_MIN_TRADES` (30) independent trades; sells that earn on their own. The fifth, that luck alone crowns about one lucky pair in 50, is the placebo run below. The replay is the walk-forward rule on stored history; only the `live` source is out of sample. Always-long (buying on the same days and paying the cost every window, which is what the champion rule scores against) is in the result as `long`, not in the table.

### Is a champion luck? The placebo run

`tools/stocks_placebo.py` answers the question the champion rule cannot answer about itself: how many champions does it crown, and what does following them earn, when no model has any skill? It copies `stocks.db` to a scratch file (the original is only read), measures the real models with the real replay, then repeats the replay with every real model swapped for a **placebo**: that model's own forecasts moved in time, so on each issue day it makes the call the model made `shift` days later (wrapping round). Size, direction mix, run-lengths and bands are the model's own; only the link to what followed is cut. One shift is used for every stock, hold and model in a round, so the models still agree with each other and the stocks still move together: the number of independent bets stays the real one. Placebo forecasts are written by `engine.insert_forecast` and scored by `engine.evaluate` (same costs, stake and always-long), and `suggest.replay` picks champions walk-forward, so the only thing that changes is the models.

The report sets the real models beside the placebo rounds: pairs holding a champion on the last day and on some day, the share of suggestion-days that came from a champion, and, per hold length, what following every suggestion earned against always-long (a hold earns 0), with the sells shown separately. If the placebo rounds crown about as many champions as the real models do, the real champions cannot be told from luck. Rounds use shifts spread over the middle half of the history, so they are not independent draws: read the middle as the answer and the range as indicative. `--skill-p` and `--min-trades` take one or several values: with several, the same forecasts and placebo rounds are replayed at every combination of champion bar and a table sets the real champion count beside the placebo's at each, which is how the bar is chosen. `--rounds` sets how many (12 by default; about a minute each for 10 stocks); `--symbol` limits the stocks; `--keep PATH` keeps the scratch database. A model with under 168 days of forecasts for some stock is refused, since it cannot be shifted clear of a 21-day hold.

## The ledger

A live `run` (nightly or by hand, never a backtest) records every forecast it made from the newest close, for every model, in `paper_trades`, marking the one from the stock's assigned model (the suggestion). They are scored like any forecast. `--rebuild` never deletes them. Because a ledger row can only exist if it was written before the outcome was known, it is the honest out-of-sample record; the backtest is flattered by having picked the best model on it. Dashboard page **Ledger**; notebook *Stocks: what the ledger tells you*.

## Safety checks

- **Hourly bars.** `fetch`, `backfill` and `check` also audit hourly bars: duplicates, bad prices, pence vs pounds, zero-volume bars, days with fewer than 4 bars (no features that day) and days with more bars than the session has hours. `check` prints the bars per day (min, median, max) for each stock.
- **Bars.** `check` audits stored bars and changes nothing: moves over 20% (serious only if the ratio matches a stock split, otherwise a "big move" note, since these are usually earnings days), a ~100x move (pence vs pounds), bad prices, zero-volume days and gaps over 7 days. `fetch` and `backfill` run the same checks on what they download, plus a restatement check (a re-downloaded close more than 0.5% from the stored one), print the problems and still write the bars. Thresholds: `CHECK_*` in `collector/config.py`.
- **Forecast runs.** `run` skips a ticker whose newest bar is older than `STALE_BAR_DAYS` (5), names it, and fails if every ticker is stale; its older forecasts are still scored. `--rebuild` first copies the database to `data/backups/pre-rebuild-<date>-<time>.db` (newest 3 kept) and deletes nothing if the copy fails.
- **Model health.** `forecast.py status` lists each model's forecasts, newest issue, scored trades and ledger rows, and fails if an expected model wrote nothing (MISSING) or stopped writing (BEHIND). A ridge model that skips days without hourly features shows `abstaining`.

## Dashboard

Pages, in order:

- **Suggestions** (home): the latest not-yet-scored forecast for every stock, from its assigned model, as a trade (buy or sell short, entry, sell-by date, chance of gain, expected profit, worst to best case, and the evidence behind it), best expected profit first; no-trade and unassigned stocks listed underneath.
- **Decide**: one stock: the latest forecast with a verdict, the trade idea, the price with the forecast drawn on it, a longer-term chart (descriptive, not a forecast) and the recent calls. Model defaults to Winner (auto).
- **What if**: replay the scored forecasts for a stock (or all), model, hold, stake and period: net result, wins, best and worst trade, worst dip, and a P&L curve against always-long and naive.
- **Models**: the leaderboard per hold length (hit rate, band coverage, net per trade), the pooled winner and each stock's assigned model, a grid of every stock against every model's skill versus naive, and band quality. Each heading names the window it covers, because the leaderboard is all stored history while the assignment, skill and band sections are the last `CHAMPION_STOCK_WINDOW_DAYS` days.
- **Vintages**: what a model said on an earlier day against what it says now and what happened: compare two days, overlay the recent ones, or follow one target date. Defaults to the stock's assigned model. [vintages.md](vintages.md); notebook *Stocks: how a forecast changes as it is re-made*.
- **Ledger**: the headline measure (what following the suggestions earned against cash and buy-and-hold, for the replay and live), the suggestions with their outcome, and every model's live record.
- **Status**: newest bar and forecast, database size and disk free; each stock's newest daily and hourly bar and newest forecast with a STALE mark; model versions; the last 20 collector runs, which is also where you read when each job last ran.

**Pounds.** Money is shown in pounds. Profit and cost are stake times return, so they are pounds already; share prices are converted with `fx_1d` at the rate on the forecast's issue day (pence divided by 100) and shown as `£163.74 (195.64 EUR)`, or in local currency alone when no rate is stored. Forecasts and scores stay in local currency, so currency moves are not modelled.

**Charts, then the numbers.** Where a table was long enough to be hard to read (the headline per hold length, models in the ledger, skill against naive, band quality) the page leads with a chart and keeps the table behind a closed *Show the numbers*. Chart colours live in `dashboard/charts.py`: the dark-mode switch is CSS only, so one set of colours has to work on both cards, and above/below zero is blue against red rather than green against red, which a red-green colour blind reader cannot separate.

**Phones and links.** At phone width the navbar becomes a menu, the selectors sit behind a one-line button, and every table becomes one card per row. Pages accept query strings: `/decide?symbol=AAPL&horizon=1d:5&model=naive`, `/?horizon=1d:5`. Unknown values are ignored.

**Locally:** `python tools/dev.py stocks` serves it with hot reload at http://127.0.0.1:8052 from the real `data/stocks.db` (there is no demo data). It needs Dash (in the `stocks` extra). The dashboard is read-only; `tools/dev.py` applies any missing migrations to an older local database first.

## Install on the Pi

From the web page, no SSH: Pi tab, `git_pull_update`, `pi_sync` action `dependencies`, `pi_sync` action `install_stocks` (timers), then `pi_sync` action `install_stocks_dashboard`. `pi_sync` status lists the timers. Over SSH:

```
uv sync --locked --extra stocks --extra notebooks
bash scripts/stocks/deploy/install_stocks.sh
bash scripts/stocks/deploy/install_stocks_dashboard.sh
```

- **Dashboard service:** `stocks-dashboard.service` (gunicorn, one worker, `127.0.0.1:8052`, read-only on `stocks.db`), published to the tailnet only with `tailscale serve --https=8052`; the control panel's "Open dashboard" button points at it. Needs Tailscale set up (`install_web.sh`). Never use `tailscale funnel`: it shows trade ideas. `--uninstall` removes it.
- **AutoGluon (optional, one model, `ag_direct`; about 2 GB with torch):** `pi_sync` action `install_autogluon`. After that `git_pull_update` and `pi_sync` dependencies keep it. Fit time and peak memory on the Pi are not yet measured: watch the first nights.
- **Notifications (ntfy):** setup is under `notify_test` in [scripts.md](scripts.md). `forecast.py` notifies when `run`, `ag-run` (only if it fitted), a backtest finishes or any job fails. `forecast.py notify [--symbol X]` and the `stocks_notify` card send each stock's champion-model suggestion for 1, 2, 5, 10 and 21 days (`stocks/digest.py` formats what the Suggestions page shows); `stocks-notify.timer` sends it for every stock at 09:00 UTC on weekdays. Needs `install_stocks` re-run once to add the timer.
- **Logs:** `journalctl -u stocks-nightly`, `logs/stocks_collector.log`, `logs/stocks-dashboard.log`.

## Limits

- Hourly bars from Yahoo are capped near 730 days and can have gaps, so the ridge models start with a few hundred training days and long holds (10 and 21 days) are thin. Early assignments are provisional.
- Daily bars from Yahoo through yfinance, an unofficial API: a ticker can fail or be restated, which the checks report.
- Costs, fills and stake are assumptions (`COST_BPS`, close-to-close fills, £10). Currency moves are not modelled.
- Samples are small: a per-stock assignment rests on a few dozen overlapping trades, so it is a candidate to re-test, not a result. The *how long until we can tell* notebook puts numbers on this.
- A newer-schema `stocks.db` is rejected by older code, so update every checkout (laptop and Pi) before it reads that file. Migrations are append-only.
- The daily `UNIQUE (symbol, model, issued_at, horizon_bars)` constraint predates `bar_size`, so daily horizons must never use 12 as a step count. Current horizons: 1, 2, 5, 10 and 21 trading days.
- Planning notes are in `debug/stocks/` (local, gitignored); open ideas in [ideas.md](ideas.md).
