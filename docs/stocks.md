# Stocks

`scripts/stocks/` collects stock bars on systemd timers, separate from the sheet runner. Same shape as [grid](grid.md): a collector writes `data/stocks.db`, later jobs read it, nothing imports another job's code. Specs and locked scopes for the planned forecaster, evaluator, trained models and reporting are in `debug/stocks/` (one folder per feature; gitignored, local only).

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

- **Data:** daily bars fetched once a night after the last close. The 5-minute bars are not needed for this and the collector's twice-nightly 5-minute fetch can be trimmed later.
- **Models:** trained on daily bars, forecasting 1, 2, 5, 10 and 21 trading days ahead (up to about a month). Suggestions rest on the general trend of the daily data over roughly the last month, not on intraday noise.
- **Honest scoring:** a model is trained only on days before a cutoff. Forecasts it issues for days after the cutoff are the holdout test, scored as simulated trades net of cost against always-long and naive. The dashboard only calls a model best, or a trade backed, once it has at least 100 scored trades.
- **Nothing here is financial advice.** It is an experiment to see whether any model beats the naive baseline after costs.

## Status (2026-11-27)

| Part | State |
|------|-------|
| Collector (daily and 5-minute bars, 21 tickers) | built, committed; **not installed on the Pi**, so no real history is accumulating yet |
| Schema v3 (`symbols`, `bars_5m`, `bars_1d`, `collector_runs`, `forecasts` with `bar_size`, `forecast_evals`) | built |
| Dashboard (Suggestions, Decide, What if, Models, Status) | built, run locally only, **on synthetic demo data**; not served on the Pi; not yet reviewed in a browser |
| Forecaster, evaluator, training scripts | **not built**. Nothing writes forecasts or scores yet, so on real data the dashboard shows only the price and trend sections on Decide and the Status page |
| Nightly timers for the daily-only pipeline, dashboard service | not set up (the installed timer set is still the original twice-nightly fetch) |

Planning notes, specs and the next steps are in `debug/stocks/` (local, gitignored): start at `debug/stocks/progress.md`.

## Watchlist

Edit `WATCHLIST` in `scripts/stocks/collector/config.py` as `(ticker, exchange)`. The exchange sets the Yahoo suffix: `LON` -> `.L`, `TSE` -> `.TO`, `ETR` -> `.DE`, `NASDAQ` and `NYSE` -> none. LSE prices are in pence and are stored raw.

## Commands

```
python scripts/stocks/collect.py fetch                    # whole watchlist
python scripts/stocks/collect.py fetch --symbol AAPL SAP  # pick tickers
python scripts/stocks/collect.py fetch --dump SHEL        # print parsed bars, write nothing
python scripts/stocks/collect.py backup                   # copy stocks.db to data/backups/
python scripts/stocks/collect.py prune                    # trim run history
```

## Data

`stocks.db` (WAL, schema v3): `bars_5m` (UTC bar start), `bars_1d` (exchange-local trading day), `symbols` (ticker, exchange, currency; feeds the dashboard ticker picker), `collector_runs`, and the two tables the forecaster and evaluator will fill: `forecasts` (append-only; one row per stock, model, issue time and horizon, with `bar_size` `5m` or `1d`, median, q10, q90, chance of a rise and a long, short or no-trade call) and `forecast_evals` (one scored simulated trade per forecast once its target has passed). Yahoo only keeps about 60 days of 5m history, so the history builds up over time; each run re-fetches the last 5 days. Daily bars are what the multi-day models need, and the install-day order matters: every night the timers are not running is a day of history lost.

Timers: `stocks-fetch` Mon-Fri 17:15 and 22:15 UK, `stocks-backup` Sundays 04:00 (newest 4 kept), `stocks-prune` Sundays 04:30.

## Local dashboard

A sample of the multi-day view needs data the forecaster does not produce yet, so the dashboard is explored on synthetic demo data (a year of daily bars plus invented models with made-up skill: **do not read anything into which demo model wins**).

`python debug_stocks.py` runs the dashboard with hot reload on port 8052, like `debug_grid.py` for grid: real data in `data/stocks.db` if it exists, otherwise synthetic demo data; `--demo` forces the demo and `--reseed` rebuilds it. Open http://127.0.0.1:8052.

**Horizons.** This is about holding for days, not day trading. A forecast horizon is a number of bars of a size: `1d` (1, 2, 5, 10 or 21 trading days, up to about a month) or `5m` (12 bars, one hour). The dashboard is labelled "Hold for" and defaults to 2 days; the 5-minute horizon stays available. Schema v3 stores this as `forecasts.bar_size` (existing rows are `5m`). Longer horizons give far fewer scored forecasts, so they stay "too few to judge" for a long time, which is expected.

Each page has one job, with nothing repeated between them:

- **Suggestions**: upcoming trade ideas across every stock. Pick a model (default "Winner (auto)", see below), hold length, stake and minimum confidence; it lists each stock's latest not-yet-scored forecast as a trade (buy or sell short, entry, sell-by date, chance of gain, expected profit, worst to best case, and whether the model's overall track record backs it), best expected profit first, with the no-trade stocks listed underneath.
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

### The winning model

Suggestions, Decide and What if use "Winner (auto)" by default: the model that currently ranks first for the chosen hold length. It is the highest net P&L per trade over the last 60 days (`CHAMPION_WINDOW_DAYS` in `stocks/collector/config.py`), all stocks pooled, among real (non-naive) models with at least 100 scored trades in that window (`MIN_SAMPLE`), a positive average after costs, and ahead of both always-long and naive. If no model qualifies the pages say so and suggest nothing, rather than fall back to an unproven model. If the lead over the runner-up is under 20% (`CHAMPION_MARGIN`) the line under the controls says it is narrow. Picking a model by hand overrides the winner. It is worked out from the scored forecasts each time a page loads (`queries.champion`), nothing is stored, so it re-ranks itself as new forecasts are scored but keeps no history of who held the title. Storing it (a `champion` table written by the evaluator) would add that history and stop the winner flipping between loads; it is a schema change, so not done yet. What "winner" should ultimately mean (window length, minimum trades, how much it must lead by) is a judgement to revisit once real forecasts exist.

### Dashboard on the Pi

After the timers, `pi_sync` with action `install_stocks_dashboard` (or `bash scripts/stocks/deploy/install_stocks_dashboard.sh` over SSH) installs `stocks-dashboard.service` (gunicorn, one worker, `127.0.0.1:8052`, read-only on `stocks.db`) and publishes it to your tailnet only with `tailscale serve --https=8052`, so the phone opens `https://<pi-name>.<tailnet>.ts.net:8052`. It needs Tailscale already set up (`install_web.sh`) and the `grid` extra for Dash (`pi_sync` dependencies). The control panel's Stocks tab "Open dashboard" button points at this address. `--uninstall` removes it. Log: `logs/stocks-dashboard.log`. Never use `tailscale funnel` for it: it shows trade ideas.

### Deep links and phones

Pages accept query strings: `/decide?symbol=AAPL&horizon=1d:5&model=naive` (Decide; `symbol` takes `AAPL` or `SHEL.L`) and `/?horizon=1d:5&model=naive` (Suggestions, the home page). Unknown values are ignored and your last choices stay. Pages are ordered Suggestions, Decide, What if, Models, Status. On a phone-width screen (about 390 px) the navbar collapses to a menu button, the selectors sit behind a one-line button that shows the current choices, Decide shows the trade idea first, and Suggestions and the Decide history show one card per row instead of a table; each Suggestions card links to Decide for that stock.
