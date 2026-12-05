"""
The phone notification text for the stocks suggestions: for each stock, what its assigned
(champion) model says to do over each hold length, from the latest forecast. The same trade
ideas as the dashboard's Suggestions page; this only formats them.
"""

from stocks.collector import config
from stocks.dashboard import queries

CHAR_BUDGET = 3800  # ntfy messages are limited to 4096 bytes


def _short_horizon(n: int) -> str:
    return {1: "1d", 2: "2d", 5: "5d", 10: "10d", 21: "21d"}.get(n, f"{n}d")


def _line(trade: dict) -> str:
    idea = trade["idea"]
    expected = idea["cases"][1] if len(idea["cases"]) > 1 else None
    move = f" {expected['move'] * 100:+.1f}% (GBP {expected['pnl']:+.2f})" if expected else ""
    return f"{idea['action']}{move}"


def build(symbol: str = None) -> tuple:
    """
    Returns (title, message, n_trades). ``symbol`` is a Yahoo symbol or ticker; None means every stock.
    Each stock lists one entry per hold length: Buy or Sell short with the expected move and profit on
    the GBP stake, "no trade", or "no forecast" when the champion has nothing upcoming.
    """
    stocks = {s["yahoo"]: s for s in queries.symbols()}
    if symbol:
        wanted = symbol.upper()
        stocks = {y: s for y, s in stocks.items() if wanted in (y.upper(), s["ticker"].upper())}
        if not stocks:
            raise ValueError(f"Not in the watchlist: {symbol}")
    per_stock = {y: [] for y in stocks}
    n_trades = 0
    for n in config.DAILY_HORIZONS:
        horizon = f"1d:{n}"
        result = queries.suggestions(None, horizon)
        trades = {t["fc"]["symbol"]: t for t in result["trades"]}
        for yahoo, s in stocks.items():
            if yahoo in trades:
                n_trades += 1
                per_stock[yahoo].append((_short_horizon(n), _line(trades[yahoo]), trades[yahoo]["fc"]["model"]))
            elif s["ticker"] in result["fallback"]:
                per_stock[yahoo].append((_short_horizon(n), "hold (no model beat naive)", None))
            elif s["ticker"] in result["no_trade"]:
                per_stock[yahoo].append((_short_horizon(n), "no trade", None))
            else:
                per_stock[yahoo].append((_short_horizon(n), "no forecast", None))
    blocks = []
    for yahoo, entries in per_stock.items():
        models = sorted({m for _, _, m in entries if m})
        head = f"{stocks[yahoo]['ticker']}" + (f" ({', '.join(models)})" if models else "")
        blocks.append("\n".join([head, *(f"  {h}: {text}" for h, text, _ in entries)]))
    message = "\n\n".join(blocks)
    if len(message) > CHAR_BUDGET:
        message = message[:CHAR_BUDGET].rsplit("\n", 1)[0] + "\n..."
    title = (f"{next(iter(stocks.values()))['ticker']} suggestions" if symbol
             else f"Stock suggestions: {n_trades} trade idea(s)")
    return title, message, n_trades
