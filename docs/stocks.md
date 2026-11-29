# Stocks

`scripts/stocks/` collects stock bars on systemd timers, separate from the web UI. Same shape as [grid](grid.md): a collector writes `data/stocks.db`, later jobs read it, nothing imports another job's code. Specs and locked scopes for the planned forecaster, evaluator, trained models and reporting are in `debug/stocks/` (one folder per feature; gitignored, local only).

## Direction

This is about **holding for days, not day trading**, and it does not need live data. The intended pipeline runs once a night:

```mermaid
flowchart LR
    Y[Yahoo daily bars] -->|nightly timer| D[(stocks.db)]
    D --> T[train on daily bars<br/>up to a cutoff date]
    T --> F[forecast 1 to 21<br/>trading days ahead]
    F --> D
    D --> E[evaluate on holdout days<br/>after the cutoff]
    E --> D
    D --> W[dashboard:<br/>Suggestions, Decide,<br/>Models, What if]
```

- **Data:** daily bars only, fetched once a night after the last close (0.19.0). The collector no longer fetches 5-minute bars; the old `bars_5m` table and any rows in it stay, unused.
- **Models:** trained on daily bars, forecasting 1, 2, 5, 10 and 21 trading days ahead (up to about a month). Suggestions rest on the general trend of the daily data over roughly the last month, not on intraday noise.
- **Honest scoring:** a model is trained only on days before a cutoff. Forecasts it issues for days after the cutoff are the holdout test, scored as simulated trades net of cost against always-long and naive. The dashboard only calls a model best, or a trade backed, once it has at least 100 scored trades.
- **Nothing here is financial advice.** It is an experiment to see whether any model beats the naive baseline after costs.

## Decisions so far

What was agreed while building this, so it does not have to be re-derived. Each has its detail further down.

1. **Hold for days, on daily bars.** Forecast 1, 2, 5, 10 and 21 trading days ahead. No intraday trading, no live data.
2. **Real data starts small.** AAPL, MSFT and SHEL.L only, until the pipeline has earned more. Add a ticker by backfilling it first.
3. **History once, then only the gap.** `collect.py backfill` loads a ticker's history one time; after that `fetch` asks only for bars back to the newest one stored, so a missed night or week fills itself.
4. **Nothing is scheduled yet.** The Pi may be off overnight, so fetching and forecasting are manual runs from the control panel's Stocks tab (`stocks_collect`, then `stocks_forecast`). A nightly timer is a later, ask-first change.
5. **Start with baselines, not trained models.** `naive` (the bar to beat), `drift_60` and `momentum_20`: no new dependency, nothing fitted. AutoGluon comes later, after the Pi memory and time check, as more models writing to the same tables.
6. **Judged out of sample, after costs.** Each forecast uses only data up to its issue day and is scored as a simulated trade (stake and cost from `config.py`) against always-long and naive. Consecutive daily forecasts overlap, so counts overstate independent samples.
7. **One winner, re-ranked, and honest about none.** Suggestions, Decide and What if default to the winning model for the chosen hold length (see The winning model). If no model qualifies they suggest nothing.
8. **The dashboard is phone-first and answer-first.** Page order: Suggestions, Decide, What if, Models, Status. Decide leads with the trade idea; the selectors sit behind a one-line button on a phone.
9. **No schema change without asking.** The winner is computed on each page load rather than stored; storing it (with history) is parked in `debug/stocks/4-stocks-future-ideas.md`.
10. **Experiment, not advice.** The aim is to find out whether any model beats naive and always-long after costs. The best-looking result is a candidate to re-test on fresh forecasts. Treat every number as noise until there are enough independent samples.

## Status (2026-11-27)

| Part | State |
|------|-------|
| Collector (daily bars, 21 tickers) | built, committed; **not installed on the Pi**, so no real history is accumulating yet |
| Schema v5 (`fx_1d` added in 0.21.0; `symbols`, `bars_5m` (no longer filled), `bars_1d`, `collector_runs`, `forecasts` with `bar_size`, `forecast_evals`, `champions`, `champion_history`) | built |
| Dashboard (Suggestions, Decide, What if, Models, Status) | built, run locally only, on real data (AAPL, MSFT, SHEL.L); not served on the Pi; not yet reviewed in a browser |
| Forecaster and evaluator (`forecast.py`, baseline models) | **built, run locally** on AAPL, MSFT and SHEL.L real daily bars (0.13.0). No timer yet; not on the Pi |
| Trained models (AutoGluon), training scripts | **not built**; the Pi memory and time check comes first |
| Nightly timers for the daily-only pipeline, dashboard service | fetch timer once a night (22:15 UK) and a forecast timer (22:45 UK) written; nothing re-installed on the Pi yet |

Two exploration notebooks sit beside the dashboard (Marimo tab, [docs/notebooks.md](notebooks.md)): `stocks_predictability` asks whether the daily closes hold any signal worth forecasting, and `stocks_sample_size` shows how many independent trades it takes to tell an edge from luck. Run them before building trained models.

Planning notes, specs and the next steps are in `debug/stocks/` (local, gitignored): start at `debug/stocks/progress.md`.

## Watchlist

Edit `WATCHLIST` in `scripts/stocks/collector/config.py` as `(ticker, exchange)`. The exchange sets the Yahoo suffix: `LON` -> `.L`, `TSE` -> `.TO`, `ETR` -> `.DE`, `NASDAQ` and `NYSE` -> none. LSE prices are in pence and are stored raw.

## Commands

```
python scripts/stocks/collect.py fetch                    # whole watchlist
python scripts/stocks/collect.py fetch --symbol AAPL SAP  # pick tickers
python scripts/stocks/collect.py fetch --dump SHEL        # print parsed bars, write nothing
python scripts/stocks/collect.py backfill --symbol AAPL MSFT SHEL.L --days 1500   # one-off: years of daily bars
python scripts/stocks/forecast.py backtest --symbol AAPL MSFT SHEL.L --holdout-days 120 --rebuild
python scripts/stocks/forecast.py run --symbol AAPL MSFT SHEL.L   # newest close only, then score what matured
python scripts/stocks/collect.py backup                   # copy stocks.db to data/backups/
python scripts/stocks/collect.py prune                    # trim run history
```

## Data

`stocks.db` (WAL, schema v5; `fx_1d` holds daily GBP exchange rates for showing prices in pounds): `bars_5m` (UTC bar start; no longer filled), `bars_1d` (exchange-local trading day), `symbols` (ticker, exchange, currency; feeds the dashboard ticker picker), `collector_runs`, and the two tables the forecaster and evaluator will fill: `forecasts` (append-only; one row per stock, model, issue time and horizon, with `bar_size` `5m` or `1d`, median, q10, q90, chance of a rise and a long, short or no-trade call) and `forecast_evals` (one scored simulated trade per forecast once its target has passed). History is loaded once per ticker with `collect.py backfill`; after that each `fetch` only asks for daily bars back to that ticker's newest stored bar (at least 10 days, at most 1500), so missed nights fill themselves in. Yahoo only keeps about 60 days of 5m history, so the history builds up over time; each run re-fetches the last 5 days. Daily bars are what the multi-day models need, and the install-day order matters: every night the timers are not running is a day of history lost.

Timers: `stocks-nightly` Mon-Fri 22:15 UK (one unit: `collect.py fetch`, then `forecast.py run` for the whole watchlist; a failed fetch stops the forecast; `Persistent=true`, so a night the Pi was off runs at the next boot, and both steps fill in every day missed), `stocks-backup` Sundays 04:00 (newest 4 kept), `stocks-prune` Sundays 04:30.

## Local dashboard

`python tools/dev.py stocks` runs the dashboard with hot reload on port 8052, like `tools/dev.py grid` for grid: it reads the real `data/stocks.db` (there is no demo data; without the file it says so). Open http://127.0.0.1:8052.

**Horizons.** This is about holding for days, not day trading. A forecast horizon is a number of bars of a size: `1d` (1, 2, 5, 10 or 21 trading days, up to about a month) or `5m` (12 bars, one hour). The dashboard is labelled "Hold for" and defaults to 2 days; the 5-minute horizon stays available. Schema v3 stores this as `forecasts.bar_size` (existing rows are `5m`). Longer horizons give far fewer scored forecasts, so they stay "too few to judge" for a long time, which is expected.

Each page has one job, with nothing repeated between them:

- **Suggestions**: upcoming trade ideas across every stock. It always uses the winning model (see below); pick a hold length, stake and minimum confidence; it lists each stock's latest not-yet-scored forecast as a trade (buy or sell short, entry, sell-by date, chance of gain, expected profit, worst to best case, and whether the model's overall track record backs it), best expected profit first, with the no-trade stocks listed underneath.
- **Decide**: the forward look at one stock. Pick a stock, model and horizon. Shows the latest forecast with a verdict, a trade idea (buy or short now, close by the target time, the model's chance of a gain, and profit on your stake, default £100, in an optimistic, expected and pessimistic case; or "no trade"), the recent price with the forecast drawn on it, a "bigger picture" section (daily closes over 30 days to 1 year with a 5-day average and fitted trend: descriptive context from the daily bars, not a forecast) and the latest individual calls. The model defaults to "Winner (auto)".
- **Models**: which model is best. A "Winner" call-out (see below), a bar chart against always-long, the leaderboard per horizon with hit rate and band coverage, and the chosen model broken down by stock.
- **What if**: the backward look. Pick a stock (or all), model, horizon, stake per trade and time frame (a day to all history) and see the net result, return on the money staked, wins, best and worst trade, worst dip and a cumulative P&L curve against always-long and naive. It replays scored forecasts.
- **Status**: bars per stock, model versions and collector runs.

The verdict says a trade is backed only if the model has at least 100 scored trades that are positive after the assumed cost (`COST_BPS`) and ahead of always-long on the same windows. It is an experiment, not financial advice. Needs Dash (the `grid` extra). When the real database was created before schema v3, `debug_stocks.py` opens it once writable to apply the missing additive migrations, because the dashboard itself is read-only.

## Install on the Pi

From the web page (no SSH): Pi tab, `git_pull_update`, then `restart_pi` mode `web` if it says restart needed, then `pi_sync` with action `dependencies`, then `pi_sync` with action `install_stocks`. `pi_sync` status lists the timers. Over SSH the same thing is:

```
uv sync --locked --extra grid --extra stocks
bash scripts/stocks/deploy/install_stocks.sh
```

Logs: `journalctl -u 'stocks-collector@*'` and `logs/stocks_collector.log`.

### Running it by hand

Nothing is scheduled while the Pi may be off overnight. From the control panel's Stocks tab: `stocks_collect` with **fetch** and the tickers you want brings them up to date (it only asks for what is missing), then `stocks_forecast` with **run** issues new forecasts and scores what has matured (or use `stocks_update`, which does both in that order and stops if the fetch fails); **backtest** replays recent history; `stocks_collect` **backfill** loads a new ticker's history once. The same commands work over SSH or locally (see Commands). A nightly timer for `forecast.py run` can be added later; it is a systemd unit and install-script change.

**Pounds.** Money amounts on the dashboard are pounds. Profit, cost and What-if are stake times return, so they were always pounds; share prices (entry, median, band) are converted using `fx_1d` rates (`FX_PAIRS` in `collector/config.py`, refreshed by `fetch` and `backfill`) at the rate on the day the forecast was issued, pence divided by 100, and shown as `£163.74 (195.64 EUR)`. Without a stored rate the local price is shown alone. The forecast and its scoring stay in the local currency, so exchange-rate moves a pound investor would also carry are not modelled. The default stake is `STAKE_GBP` (£10).

**Data checks on the bars.** `stocks_collect` job **check** (or `collect.py check --symbol AAPL`) audits the stored daily bars and changes nothing: close-to-close moves over 20% (serious only if the ratio matches a stock split such as 2:1 or 3:2; otherwise a minor "big move" note, because on real data these are earnings days), a ~100x move (pence vs pounds), bad prices (close not positive or outside the high-low range), zero-volume days and gaps over 7 days. Fetch and backfill run the same checks on the bars they download, plus a comparison of each re-downloaded close with the stored one: a difference over 0.5% means Yahoo has restated history (a split or adjustment) and old and new bars would sit on different bases. They print the problems (up to 10 lines, serious first) and still write the bars. Run **check** for each new ticker after its backfill, before trusting its numbers. Thresholds are `CHECK_*` in `collector/config.py`.

**Safety checks on a forecast run.** `run` skips any ticker whose newest daily bar is more than 5 days old (`STALE_BAR_DAYS`), names it in the output, and fails if every ticker is stale; its older forecasts are still scored. A backtest never does this. `--rebuild` (the "Replace old rows" choice) first copies the database to `data/backups/pre-rebuild-<date>-<time>.db` (newest 3 kept, separate from the weekly `stocks-<date>.db` copies) and does not delete anything if that copy fails.

### Forecaster and baseline models

What each model does, its strengths and weaknesses and when to trust it: [models.md](models.md).

`forecast.py` (code in `scripts/stocks/forecaster/`) reads `bars_1d` and writes `forecasts` and `forecast_evals`; it does not fetch. Models are in `forecaster/models.py` (0.22.0): baselines `naive` (never trades) and `seasonal_naive` (same weekday last week); rules `drift_60`, `momentum_20`, `mean_reversion_20` and `trend_21` (numpy); statistical `ets` (damped Holt), `theta` and `arima` (ARIMA(1,0,0) on returns), refitted by statsmodels on the last 250 closes at every issue date, so a backtest is walk-forward; and `ensemble`, the mean of the non-baseline models. A backtest issues a forecast on each of the last N trading days from only the closes up to that day, then scores it once its target day has a bar: net of `COST_BPS`, at `STAKE_GBP`, against always-long. Forecasts issued on consecutive days overlap, so the number of scored forecasts overstates the independent samples (the dashboard says so). A live `run` forecasts from every close since its last run (up to `CATCHUP_MAX_DAYS`), and records the forecasts from the newest close in the paper-trade ledger (`paper_trades`, schema v6; dashboard Ledger page), which a backtest or `--rebuild` never touches. Holiday targets in a nightly run use plain weekday arithmetic, so a target on an exchange holiday is scored `skipped_no_bar`. AutoGluon models write to the same tables (next section). `forecast.py status` (or `stocks_forecast` job `status`) shows, per model, its forecasts, newest issue, scored trades, hit rate and ledger rows, and fails if an expected model has written nothing or has stopped writing.

### AutoGluon models (optional)

Three more models come from [AutoGluon](https://auto.gluon.ai) (`forecaster/ag.py`, extra `autogluon`): `ag_direct` and `ag_recursive` (LightGBM tabular models that learn from every stock at once) and `ag_ensemble` (AutoGluon's weighted blend of the two). Their q10 to q90 band is AutoGluon's own quantile forecast rather than the shared volatility band. They are **walk-forward**: the issue dates are split into blocks of `AG_REFIT_DAYS` (21), and each block's model is fitted only on bars up to the block's first date (the last `AG_TRAIN_DAYS`, about three years, capped at `AG_TIME_LIMIT_S` per fit). The fitted model is deleted after its block; only the forecasts are kept.

- Install (opt-in, about 2 GB with torch): `pi_sync` action `install_autogluon`, or `uv sync --locked --extra grid --extra stocks --extra notebooks --extra autogluon`. Once installed, `git_pull_update` and `pi_sync` dependencies keep it.
- Backtest: `python scripts/stocks/forecast.py ag-backtest --symbol AAPL MSFT SHEL.L --holdout-days 60` (or `stocks_forecast` job `ag_backtest`). It is much slower than the other models: one fit per 21 trading days.
- Nightly: `stocks-nightly` runs `forecast.py ag-run` between the fetch and the main run, best effort. Without the extra it prints "skipped" and the night carries on; if it fails, the main run still happens. Its forecasts are scored, ranked and recorded in the ledger by the main run.
- Not yet measured on the Pi: fit time and peak memory. Watch the first nights in `journalctl -u stocks-nightly`.

### The winning model

Suggestions, Decide and What if use "Winner (auto)" by default: the model that currently ranks first for the chosen hold length. It is the highest net P&L per trade over the last 60 days (`CHAMPION_WINDOW_DAYS` in `stocks/collector/config.py`), all stocks pooled, among real models (not the baselines `naive` and `seasonal_naive`) with at least 100 scored trades in that window (`MIN_SAMPLE`), a positive average after costs, and ahead of both always-long and naive. If no model qualifies the pages say so and suggest nothing, rather than fall back to an unproven model. If the lead over the runner-up is under 20% (`CHAMPION_MARGIN`) the line under the controls says it is narrow. Picking a model by hand overrides the winner. It is worked out from the scored forecasts each time a page loads (`queries.champion`), nothing is stored, so it re-ranks itself as new forecasts are scored but keeps no history of who held the title. Storing it (a `champion` table written by the evaluator) would add that history and stop the winner flipping between loads; it is a schema change, so not done yet. What "winner" should ultimately mean (window length, minimum trades, how much it must lead by) is a judgement to revisit once real forecasts exist.

### Dashboard on the Pi

After the timers, `pi_sync` with action `install_stocks_dashboard` (or `bash scripts/stocks/deploy/install_stocks_dashboard.sh` over SSH) installs `stocks-dashboard.service` (gunicorn, one worker, `127.0.0.1:8052`, read-only on `stocks.db`) and publishes it to your tailnet only with `tailscale serve --https=8052`, so the phone opens `https://<pi-name>.<tailnet>.ts.net:8052`. It needs Tailscale already set up (`install_web.sh`) and the `grid` extra for Dash (`pi_sync` dependencies). The control panel's Stocks tab "Open dashboard" button points at this address. `--uninstall` removes it. Log: `logs/stocks-dashboard.log`. Never use `tailscale funnel` for it: it shows trade ideas.

### Deep links and phones

Pages accept query strings: `/decide?symbol=AAPL&horizon=1d:5&model=naive` (Decide; `symbol` takes `AAPL` or `SHEL.L`) and `/?horizon=1d:5` (Suggestions, the home page; always the winner). Unknown values are ignored and your last choices stay. Pages are ordered Suggestions, Decide, What if, Models, Status. On a phone-width screen (about 390 px) the navbar collapses to a menu button, the selectors sit behind a one-line button that shows the current choices, Decide shows the trade idea first, and Suggestions and the Decide history show one card per row instead of a table; each Suggestions card links to Decide for that stock.

### One model per stock (0.19.0)

Each stock gets its own assigned model for each hold length, so one model need not suit every stock. After every `forecast.py` run, `forecaster/champions.py` ranks the models on that stock over the last `CHAMPION_STOCK_WINDOW_DAYS` (250) days. A real model (not a baseline) qualifies with at least `CHAMPION_STOCK_MIN_SAMPLE` (30) scored trades, a positive average after costs, and a lead over always-long and naive on that stock. The sitting model keeps the title unless a challenger beats its average by `CHAMPION_MARGIN` (20%), so it does not flip on noise. If nobody qualifies the assignment is cleared. The result is stored in `champions`, and every change is appended to `champion_history`, so there is a record of who held the title and when.

Suggestions use each stock's own model; Decide and What if use it when their Model box says Winner (auto). A stock with no assignment falls back to the pooled winner above, and with neither it is left out and listed as having no model. The Models page shows the assignment per stock. Per-stock samples are small (a few dozen trades per hold length in the window), so an assignment is a candidate to re-test, not a result.

No models are kept between runs: the baselines (naive, drift_60, momentum_20) hold no fitted state, so there is nothing to retain, and forecasts (not model files) are what is stored. When a trained model arrives, refit it per stock on a recent window and keep only the forecasts.
