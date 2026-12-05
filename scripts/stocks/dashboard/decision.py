"""
The trade call the dashboard shows: a forecast as a trade plan, a verdict on it, and the
interval maths behind the hit rate. Pure functions: plain dicts in, plain dicts out, no SQL,
so they can be tested without a database and every page reads them the same way.
"""

import math

from stocks.collector import config


def wilson(hits: int, n: int, z: float = 1.96):
    """95% Wilson score interval for a proportion (None, None when n is 0)."""
    if n == 0:
        return None, None
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def trade_idea(fc: dict, stake: float = None):
    """
    The forecast as a trade plan: open at the last close when the forecast was issued,
    close at the target time. Returns None for a no-trade call. ``p_win`` is the model's
    chance that the price ends on the right side of the entry (up for a long, down for a
    short). The three cases are the model's own optimistic, expected (median) and
    pessimistic outcomes (10% chance of better or worse than the outer two), net of cost.
    """
    if fc["direction"] not in ("long", "short"):
        return None
    stake = stake or config.STAKE_GBP
    cost = stake * config.COST_BPS / 10_000
    sign = 1 if fc["direction"] == "long" else -1
    p_up = fc["p_up"]
    # For a long the high price is the good case; for a short the low price is.
    good, bad = ("q90", "q10") if sign == 1 else ("q10", "q90")
    cases = []
    for label, key in (("Optimistic (1 in 10 chance of better)", good), ("Expected (median)", "pred_close"),
                       ("Pessimistic (1 in 10 chance of worse)", bad)):
        price = fc[key]
        if price is None:
            continue
        move = price / fc["last_close"] - 1
        cases.append({"case": label, "price": price, "move": move, "pnl": sign * stake * move - cost})
    return {
        "action": "Buy" if sign == 1 else "Sell short", "sign": sign, "entry": fc["last_close"],
        "stake": stake, "cost": cost, "p_win": None if p_up is None else (p_up if sign == 1 else 1 - p_up),
        "cases": cases,
    }


def verdict(fc, rec: dict, min_sample: int = None) -> dict:
    """
    One plain statement from the latest forecast and the model's track record.
    Returns text, a Bootstrap colour name and a one-line reason. It never says a trade
    is a good idea unless the track record backs it after costs with enough samples.
    """
    if fc is None:
        return {"label": "No forecast yet", "colour": "secondary",
                "why": "This model has not issued a forecast for this ticker and horizon."}
    direction = fc["direction"]
    move = (fc["pred_close"] / fc["last_close"] - 1) * 100
    if direction == "no_trade":
        return {"label": "No trade", "colour": "secondary",
                "why": f"Median move {move:+.2f}% is inside the {config.DIRECTION_THRESHOLD_BPS / 100:g}% threshold."}
    word = "Long (buy)" if direction == "long" else "Short (sell)"
    n, mean = rec["n_trades"], rec["mean_pnl"]
    min_sample = min_sample or config.MIN_SAMPLE
    if n < min_sample:
        return {"label": f"{word}: unproven", "colour": "warning",
                "why": f"Only {n} scored trades (need {min_sample}) so the track record cannot be trusted."}
    beats_long = rec["mean_long"] is None or mean > rec["mean_long"]
    if mean is not None and mean > 0 and beats_long:
        return {"label": f"{word}: backed by track record", "colour": "success",
                "why": f"Averaged £{mean:+.3f} per trade after costs over {n} trades, ahead of always-long."}
    if mean is not None and mean > 0:
        return {"label": f"{word}: profitable, but no better than always-long", "colour": "warning",
                "why": f"Averaged £{mean:+.3f} per trade after costs over {n} trades, but simply buying and holding "
                       f"averaged £{rec['mean_long']:+.3f}."}
    return {"label": f"{word}: track record not positive", "colour": "danger",
            "why": f"Averaged £{(mean or 0):+.3f} per trade after costs over {n} trades."}
