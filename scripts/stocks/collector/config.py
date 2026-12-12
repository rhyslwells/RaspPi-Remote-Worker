"""
Stocks collector settings. Edit WATCHLIST to change what is collected; nothing
else needs touching. STOCKS_DB (env) points the collector at another database.

Every later stocks job (forecast, evaluate, report, dashboard) reads this file
and the database. They never import each other's code.
"""

import os
from pathlib import Path

# (ticker, exchange). The exchange picks the Yahoo suffix and the currency note.
# Ten tickers, chosen 2026-12-12: the ones the stored results are built on. Eleven others
# (VUSA, CRM, ADBE, SPGI, UBER, BKNG, DUOL, INTU, CSU, BLK, NG) were dropped before they
# ever collected a bar. Fewer tickers means a first-run backfill and backtest that finish.
WATCHLIST = [
    ("AMZN", "NASDAQ"), ("MSFT", "NASDAQ"), ("GOOGL", "NASDAQ"), ("NFLX", "NASDAQ"),
    ("AAPL", "NASDAQ"), ("V", "NYSE"), ("SAP", "ETR"), ("JPM", "NYSE"),
    ("SHEL", "LON"), ("COST", "NASDAQ"),
]

# exchange -> (Yahoo suffix, quote unit, IANA timezone)
# LSE prices on Yahoo are normally in pence (GBp). They are stored raw; returns
# are unit-free, so this only matters if a price is shown to a person.
EXCHANGES = {
    "NASDAQ": ("", "USD", "America/New_York"),
    "NYSE": ("", "USD", "America/New_York"),
    "LON": (".L", "GBp", "Europe/London"),
    "TSE": (".TO", "CAD", "America/Toronto"),
    "ETR": (".DE", "EUR", "Europe/Berlin"),
}

# Regular session in exchange-local hours (open, close). Used to hide the overnight
# gap on charts, and by the forecaster to avoid horizons that cross the close.
SESSIONS = {
    "NASDAQ": (9.5, 16.0), "NYSE": (9.5, 16.0), "TSE": (9.5, 16.0),
    "LON": (8.0, 16.5), "ETR": (9.0, 17.5),
}

# GBP exchange rates, so suggestions can show prices in pounds. Yahoo quotes GBPUSD=X as dollars per pound.
# Pence (GBp) needs no rate: divide by 100.
FX_PAIRS = {"USD": "GBPUSD=X", "EUR": "GBPEUR=X", "CAD": "GBPCAD=X"}

# Trade simulation shared by the evaluator and the dashboard.
STAKE_GBP = 10.0
COST_BPS = 10.0                 # assumed spread and fees per trade, basis points of the stake
DIRECTION_THRESHOLD_BPS = 15.0  # a forecast move smaller than this is "no_trade"
DAILY_HORIZONS = (1, 2, 5, 10, 21)  # trading days ahead that the forecaster issues
PATH_STEPS = 21                 # every step 1..this is also stored as a forecast path (a "vintage"); a month, so a vintage
                                # from two weeks ago still reaches past today and can be scored against a new one
VINTAGE_MIN_POINTS = 5          # fewer scored points than this in a vintage comparison is "too few to say"
MIN_SAMPLE = 100                # fewer scored forecasts than this is "too few to judge"
CHAMPION_WINDOW_DAYS = 60       # the winning model is ranked on forecasts whose target fell in this window
CHAMPION_STOCK_WINDOW_DAYS = 600  # per-stock assignment: about 400 trading days, the length of the default backtest (--holdout-days 400)
CHAMPION_STOCK_MIN_SAMPLE = 30    # per-stock assignment: scored trades a model needs in that window
CHAMPION_SKILL_P = 0.10          # a model must beat naive's error with one-sided Diebold-Mariano p at or below this
CHAMPION_MARGIN = 0.2           # a lead over the runner-up smaller than this share is flagged "narrow"
HEADLINE_MIN_TRADES = 30        # the headline measure needs this many independent (non-overlapping) trades per hold length

DAILY_LOOKBACK_DAYS = 10  # daily bars re-fetched each run (longer if a ticker's newest bar is older)
DAILY_BACKFILL_MAX_DAYS = 1500  # ceiling for that gap-fill and the default of `backfill`
HOURLY_LOOKBACK_DAYS = 10  # hourly bars re-fetched each run (longer if a ticker's newest hourly bar is older)
HOURLY_BACKFILL_MAX_DAYS = 700  # ceiling for that gap-fill and `backfill --interval 1h` (Yahoo allows about 730)
HOURLY_MIN_BARS = 4       # a day with fewer hourly bars than this gives no features (flagged as a short day)
BATCH_SIZE = 25           # tickers per yf.download call
BATCH_PAUSE_S = 2.0       # pause between batches (Yahoo's unofficial limits)

RUN_HISTORY_DAYS = 90     # collector_runs
BACKUPS_KEPT = 4          # weekly backups of stocks.db kept in data/backups/
REBUILD_BACKUPS_KEPT = 3  # copies taken just before a forecast rebuild, kept in data/backups/
CHECK_JUMP_PCT = 0.20     # data check: a close-to-close move bigger than this is noted as a big move
CHECK_SPLIT_FACTORS = (1.5, 2, 3, 4, 5, 8, 10, 20)  # ...and is serious only if its ratio matches one of these
CHECK_SPLIT_TOLERANCE = 0.015  # how close to a split ratio counts (real earnings moves such as NFLX -35% stay clear)
CHECK_RESTATED_PCT = 0.005  # data check: a re-downloaded close differing from the stored one by more is flagged
CHECK_GAP_DAYS = 7        # data check: more calendar days than this between bars is flagged
STALE_BAR_DAYS = 5        # forecast run skips a ticker whose newest daily bar is older than this (calendar days)
CATCHUP_MAX_DAYS = 30     # a forecast run fills in at most this many trading days missed since the last run

# AutoGluon model (optional extra `autogluon`; every AutoGluon job is skipped when it is not installed).
# One model: DirectTabular, LightGBM trained across every stock at once on daily closes. AutoGluon's fitted
# model name -> the name stored in forecasts. Only names listed here are written (its WeightedEnsemble and
# the recursive model are not).
AG_MODEL_NAMES = {"DirectTabular": "ag_direct"}
AG_HYPERPARAMETERS = {"DirectTabular": {"differences": [1]}}  # model daily changes, not price levels (levels were biased)
AG_REFIT_DAYS = 21        # walk-forward: refit every this many issue dates (about a month)
AG_TRAIN_DAYS = 750       # business days of history each fit sees (about three years)
AG_CONTEXT_DAYS = 300     # business days of history each forecast is made from
AG_TIME_LIMIT_S = 300     # cap on one fit

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
DB_PATH = Path(os.environ.get("STOCKS_DB") or DATA_DIR / "stocks.db")
LOG_DIR = Path(__file__).resolve().parents[3] / "logs"
LOCK_DIR = DATA_DIR
LOCK_STALE_S = 15 * 60


def forecast_steps() -> tuple:
    """Every number of trading days ahead the models are asked for: the stored horizons plus each step of a path."""
    return tuple(sorted(set(DAILY_HORIZONS) | set(range(1, PATH_STEPS + 1))))


def watchlist() -> list[dict]:
    """The watchlist as dicts: ticker, exchange, yahoo, currency, tz."""
    out = []
    for ticker, exchange in WATCHLIST:
        suffix, currency, tz = EXCHANGES[exchange]
        out.append(
            {"ticker": ticker, "exchange": exchange, "yahoo": ticker + suffix,
             "currency": currency, "tz": tz}
        )
    return out
