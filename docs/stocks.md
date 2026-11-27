# Stocks

`scripts/stocks/` collects stock bars on systemd timers, separate from the sheet runner. Same shape as [grid](grid.md): a collector writes `data/stocks.db`, later jobs read it, nothing imports another job's code. Specs and locked scopes for the planned forecaster, evaluator, trained models and reporting are in `debug/stocks/` (one folder per feature; gitignored, local only).

## Status

Feature 1 (collector) is built. Not yet installed on the Pi.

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

`python debug_stocks.py` (port 8052, `--demo`, `--reseed`) will run the dashboard with hot reload once feature 5 exists, like `debug_grid.py` for grid.

## Install on the Pi

From the web page (no SSH): Pi tab, `git_pull_update`, then `restart_pi` mode `web` if it says restart needed, then `pi_sync` with action `dependencies`, then `pi_sync` with action `install_stocks`. `pi_sync` status lists the timers. Over SSH the same thing is:

```
uv sync --locked --extra grid --extra stocks
bash scripts/stocks/deploy/install_stocks.sh
```

Logs: `journalctl -u 'stocks-collector@*'` and `logs/stocks_collector.log`.
