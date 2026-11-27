# Stocks

`scripts/stocks/` collects stock bars on systemd timers, separate from the sheet runner. Same shape as [grid](grid.md): a collector writes `data/stocks.db`, later jobs read it, nothing imports another job's code. Specs and locked scopes for the planned forecaster, evaluator, trained models and reporting are in `debug/stocks/` (one folder per feature; gitignored, local only).

## Status

Feature 1 (collector) is built. The dashboard is built too (it reads forecast tables that nothing fills yet, so it only shows real bars on the Decide price chart and the Status page until the forecaster, evaluator and trainer exist). Neither is served on the Pi yet, and the forecaster, evaluator and trainer are not built. Where things stand and what is next: `debug/stocks/progress.md` (local, gitignored).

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

`stocks.db` (WAL): `bars_5m` (UTC bar start), `bars_1d` (exchange-local trading day), `symbols` (ticker, exchange, currency; feeds the dashboard ticker picker), `collector_runs`. Yahoo only keeps about 60 days of 5m history, so the history builds up over time; each run re-fetches the last 5 days.

Timers: `stocks-fetch` Mon-Fri 17:15 and 22:15 UK, `stocks-backup` Sundays 04:00 (newest 4 kept), `stocks-prune` Sundays 04:30.

## Local dashboard

`python debug_stocks.py` runs the dashboard with hot reload on port 8052, like `debug_grid.py` for grid: real data in `data/stocks.db` if it exists, otherwise synthetic demo data; `--demo` forces the demo and `--reseed` rebuilds it. Open http://127.0.0.1:8052.

**Horizons.** This is about holding for days, not day trading. A forecast horizon is a number of bars of a size: `1d` (1, 2, 5, 10 or 21 trading days, up to about a month) or `5m` (12 bars, one hour). The dashboard is labelled "Hold for" and defaults to 2 days; the 5-minute horizon stays available. Schema v3 stores this as `forecasts.bar_size` (existing rows are `5m`). Longer horizons give far fewer scored forecasts, so they stay "too few to judge" for a long time, which is expected.

Each page has one job, with nothing repeated between them:

- **Suggestions**: upcoming trade ideas across every stock. Pick a model, hold length, stake and minimum confidence; it lists each stock's latest not-yet-scored forecast as a trade (buy or sell short, entry, sell-by date, chance of gain, expected profit, worst to best case, and whether the model's overall track record backs it), best expected profit first, with the no-trade stocks listed underneath.
- **Decide**: the forward look at one stock. Pick a stock, model and horizon. Shows the latest forecast with a verdict, a trade idea (buy or short now, close by the target time, the model's chance of a gain, and profit on your stake, default £100, in an optimistic, expected and pessimistic case; or "no trade"), the recent price with the forecast drawn on it, a "bigger picture" section (daily closes over 30 days to 1 year with a 5-day average and fitted trend: descriptive context from the daily bars, not a forecast) and the latest individual calls. The model defaults to the best-ranked one.
- **Models**: which model is best. A "best so far" call-out (highest net P&L per trade among models with at least 100 scored trades), a bar chart against always-long, the leaderboard per horizon with hit rate and band coverage, and the chosen model broken down by stock.
- **What if**: the backward look. Pick a stock (or all), model, horizon, stake per trade and time frame (a day to all history) and see the net result, return on the money staked, wins, best and worst trade, worst dip and a cumulative P&L curve against always-long and naive. It replays scored forecasts.
- **Status**: bars per stock, model versions and collector runs.

The verdict says a trade is backed only if the model has at least 100 scored trades that are positive after the assumed cost (`COST_BPS`) and ahead of always-long on the same windows. It is an experiment, not financial advice. Needs Dash (the `grid` extra).

## Install on the Pi

From the web page (no SSH): Pi tab, `git_pull_update`, then `restart_pi` mode `web` if it says restart needed, then `pi_sync` with action `dependencies`, then `pi_sync` with action `install_stocks`. `pi_sync` status lists the timers. Over SSH the same thing is:

```
uv sync --locked --extra grid --extra stocks
bash scripts/stocks/deploy/install_stocks.sh
```

Logs: `journalctl -u 'stocks-collector@*'` and `logs/stocks_collector.log`.
