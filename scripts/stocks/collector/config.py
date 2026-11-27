"""
Stocks collector settings. Edit WATCHLIST to change what is collected; nothing
else needs touching. STOCKS_DB (env) points the collector at another database.

Every later stocks job (forecast, evaluate, report, dashboard) reads this file
and the database. They never import each other's code.
"""

import os
from pathlib import Path

# (ticker, exchange). The exchange picks the Yahoo suffix and the currency note.
WATCHLIST = [
    ("AMZN", "NASDAQ"), ("VUSA", "LON"), ("MSFT", "NASDAQ"), ("GOOGL", "NASDAQ"),
    ("NFLX", "NASDAQ"), ("CRM", "NYSE"), ("AAPL", "NASDAQ"), ("ADBE", "NASDAQ"),
    ("SPGI", "NYSE"), ("V", "NYSE"), ("UBER", "NYSE"), ("BKNG", "NASDAQ"),
    ("DUOL", "NASDAQ"), ("INTU", "NASDAQ"), ("CSU", "TSE"), ("SAP", "ETR"),
    ("JPM", "NYSE"), ("BLK", "NYSE"), ("SHEL", "LON"), ("COST", "NASDAQ"),
    ("NG", "LON"),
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

BAR_INTERVAL = "5m"
FETCH_LOOKBACK_DAYS = 5   # 5m bars re-fetched each run, so a missed run self-heals
DAILY_LOOKBACK_DAYS = 10  # daily bars re-fetched each run
BATCH_SIZE = 25           # tickers per yf.download call
BATCH_PAUSE_S = 2.0       # pause between batches (Yahoo's unofficial limits)

RUN_HISTORY_DAYS = 90     # collector_runs
BACKUPS_KEPT = 4          # weekly backups of stocks.db kept in data/backups/

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
DB_PATH = Path(os.environ.get("STOCKS_DB") or DATA_DIR / "stocks.db")
LOG_DIR = Path(__file__).resolve().parents[3] / "logs"
LOCK_DIR = DATA_DIR
LOCK_STALE_S = 15 * 60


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
