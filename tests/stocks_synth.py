"""Synthetic hourly bars for tests (a random walk, 7 bars a New York day). Not a test module."""

from datetime import date

import numpy as np


def add_hourly(conn, days: list[str], symbol: str = "AAPL", seed: int = 11, bars_per_day: int = 7) -> None:
    """Insert ``bars_per_day`` hourly bars for each local date in ``days`` (UTC 14:30 onward, still the same
    New York day). Days listed in the returned-by-caller skip set can be removed afterwards with a DELETE."""
    rng = np.random.default_rng(seed)
    price = 100.0
    rows = []
    for d in days:
        for k in range(bars_per_day):
            price *= float(np.exp(rng.normal(0.0001, 0.004)))
            rows.append((symbol, f"{date.fromisoformat(d).isoformat()}T{14 + k:02d}:30:00Z", price, price * 1.001,
                         price * 0.999, price, 1000.0))
    with conn:
        conn.executemany("INSERT OR REPLACE INTO bars_1h (symbol, ts, open, high, low, close, volume) "
                         "VALUES (?,?,?,?,?,?,?)", rows)
