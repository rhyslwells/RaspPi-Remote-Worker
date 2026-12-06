"""
The headline measure: what following the suggestions earned, against cash and against buy-and-hold.

This is the number every change to the champion rule is judged by (OBJECTIVE.md, "How progress is judged").
For one hold length it takes every stored suggestion (source ``replay``: the walk-forward replay; or ``live``:
the nightly run's own) whose call has been scored, and reports, as a share of the stake net of costs:

- ``followed``: what following every suggestion earned. A hold earns 0, which is cash.
- ``buy_hold``: what owning the stock over the same windows earned, with no cost (buy-and-hold buys once, so it does
  not pay the cost again every window). This is the yardstick for the gap.
- ``long``: what buying on the same days earned, net of the cost every time (always-long, the capability
  yardstick the champion rule scores against). At short holds it sits a cost below ``buy_hold``, so a gap measured
  against it would flatter a strategy that simply trades less.
- ``gap``: followed minus buy-and-hold, with an 80% interval that allows for overlap. A suggestion is issued every day
  and a hold of h days shares its window with the next h-1 suggestions, so the days are not independent. The
  interval comes from the gap averaged over the stocks on each issue day (stocks move together) with a
  Newey-West standard error over the hold length, never from counting suggestions as independent samples.
- ``independent``: buys and sells that could have been taken one after another per stock (each opened on or
  after the previous one's target day), summed over the stocks.
- the buys and the sells separately, because a buy earns what buy-and-hold earns less its cost, so only a sell or
  a well-timed hold can make the gap.

``verdict`` applies the first four tests of OBJECTIVE.md's "Done when". The fifth (a placebo run at the same
champion bar crowns about one lucky pair in 50) is a property of the rule, not of a hold length: see
``tools/stocks_placebo.py``. Reads suggestions, forecasts and forecast_evals; writes nothing.
"""

import math
from collections import defaultdict

import numpy as np

from stocks.collector import config

SOURCES = ("replay", "live")
Z80 = 1.2816  # two-sided 80% interval of a normal distribution

_ROWS = (
    "SELECT s.symbol, substr(s.issued_at, 1, 10) AS day, f.target_ts, s.action, "
    "e.pnl_gbp / e.stake_gbp AS followed, e.baseline_long_pnl_gbp / e.stake_gbp AS long_, "
    "e.baseline_long_pnl_gbp / e.stake_gbp + e.cost_bps / 10000.0 AS hold_, "
    "e.pnl_gbp AS followed_gbp, e.baseline_long_pnl_gbp + e.stake_gbp * e.cost_bps / 10000.0 AS hold_gbp "
    "FROM suggestions s JOIN forecasts f ON f.id = s.forecast_id "
    "JOIN forecast_evals e ON e.forecast_id = s.forecast_id "
    "WHERE s.source = ? AND s.bar_size = '1d' AND s.horizon_bars = ? AND e.status IN ('scored', 'no_trade') "
    "ORDER BY s.symbol, s.issued_at"
)


def newey_west_se(x, lag: int) -> float:
    """Standard error of the mean of ``x`` (a daily series) allowing for correlation up to ``lag`` days apart
    (Bartlett weights, so the variance cannot go negative). NaN for fewer than 2 values."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2:
        return math.nan
    d = x - x.mean()
    var = float(d @ d) / n
    for k in range(1, min(lag, n - 1) + 1):
        var += 2 * (1 - k / (lag + 1)) * float(d[k:] @ d[:-k]) / n
    return math.sqrt(max(var, 0.0) / n)


def independent_trades(rows: list) -> int:
    """How many of the buys and sells in ``rows`` (sorted by stock and day) could be taken one after another:
    per stock, each opens on or after the previous one's target day."""
    count, free_from, symbol = 0, "", None
    for r in rows:
        if r["symbol"] != symbol:
            symbol, free_from = r["symbol"], ""
        if r["action"] != "hold" and r["day"] >= free_from:
            count += 1
            free_from = r["target_ts"][:10]
    return count


def _mean(values) -> float | None:
    return sum(values) / len(values) if values else None


def summarise(rows: list, hold: int) -> dict:
    """The headline for one hold length from its scored suggestions (mappings as ``_ROWS`` returns them)."""
    per_day: dict = defaultdict(list)
    for r in rows:
        per_day[r["day"]].append(r["followed"] - r["hold_"])
    series = [sum(v) / len(v) for _, v in sorted(per_day.items())]
    followed = _mean([r["followed"] for r in rows])
    long_ = _mean([r["long_"] for r in rows])
    buy_hold = _mean([r["hold_"] for r in rows])
    gap = None if followed is None else followed - buy_hold
    se = newey_west_se(series, hold)
    buys = [r["followed"] for r in rows if r["action"] == "buy"]
    sells = [r["followed"] for r in rows if r["action"] == "sell"]
    out = {
        "hold": hold, "n": len(rows), "days": len(series), "buys": len(buys), "sells": len(sells),
        "followed": followed, "long": long_, "buy_hold": buy_hold, "gap": gap,
        "gap_lo": None if gap is None or math.isnan(se) else gap - Z80 * se,
        "gap_hi": None if gap is None or math.isnan(se) else gap + Z80 * se,
        "followed_gbp": sum(r["followed_gbp"] for r in rows), "hold_gbp": sum(r["hold_gbp"] for r in rows),
        "buy_mean": _mean(buys), "sell_mean": _mean(sells), "independent": independent_trades(rows),
    }
    out["verdict"], out["failures"] = verdict(out)
    return out


def verdict(r: dict) -> tuple[bool, list[str]]:
    """Whether ``summarise``'s result passes the first four tests of OBJECTIVE.md's "Done when", and every test
    it fails: above cash; above buy-and-hold with the 80% interval's lower end above zero; at least
    ``HEADLINE_MIN_TRADES`` independent trades; sells that earn on their own (a hold length with no sells has
    nothing to prove there)."""
    fails = []
    if r["followed"] is None or r["followed"] <= 0:
        fails.append("does not beat cash")
    if r["gap"] is None or r["gap"] <= 0:
        fails.append("does not beat buy-and-hold")
    elif r["gap_lo"] is None or r["gap_lo"] <= 0:
        fails.append("lead over buy-and-hold is not clear of zero")
    if r["independent"] < config.HEADLINE_MIN_TRADES:
        fails.append(f"only {r['independent']} independent trades (needs {config.HEADLINE_MIN_TRADES})")
    if r["sells"] and r["sell_mean"] <= 0:
        fails.append("the sells lose money")
    return not fails, fails


def measure(conn, source: str = "replay", symbols: list[str] | None = None) -> list[dict]:
    """The headline for each hold length that has scored suggestions from ``source`` ('replay' or 'live'),
    shortest hold first. ``symbols`` (Yahoo symbols) limits the stocks; None is every stock."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}")
    out = []
    for h in sorted({r[0] for r in conn.execute(
            "SELECT DISTINCT horizon_bars FROM suggestions WHERE bar_size = '1d' AND source = ?", (source,))}):
        rows = [r for r in conn.execute(_ROWS, (source, h)).fetchall() if symbols is None or r["symbol"] in symbols]
        if rows:
            out.append(summarise(rows, h))
    return out


def _cell(value, digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:+.{digits}f}"


def report(results: list[dict], source: str) -> str:
    """The text table for ``measure``'s result, with each hold length's verdict and the tests it fails."""
    if not results:
        return f"headline: no scored {source} suggestions yet"
    what = "walk-forward replay of the champion rule" if source == "replay" else "the nightly run's own suggestions"
    lines = [
        f"Headline ({what}): following every suggestion, GBP {config.STAKE_GBP:g} each, net of "
        f"{config.COST_BPS:g} bps costs.",
        "Shares are % of the stake per suggestion; a hold earns 0 (cash). Buy-and-hold owns the stock over the same "
        "windows and pays no cost; always-long pays the cost every window, as the champion rule scores it. The gap "
        "is followed minus buy-and-hold; its 80% interval allows for overlapping hold windows.", "",
        f"{'hold':>8}{'scored':>8}{'followed':>10}{'always-long':>13}{'buy&hold':>10}{'gap':>8}  {'80% interval':<17}"
        f"{'followed GBP':>13}{'indep.':>8}{'sells':>14}  verdict",
    ]
    for r in results:
        interval = "-" if r["gap_lo"] is None else f"({_cell(r['gap_lo'])} to {_cell(r['gap_hi'])})"
        sells = "none" if not r["sells"] else f"{_cell(r['sell_mean'], 1)}% x {r['sells']}"
        lines.append(
            f"{str(r['hold']) + ' day' + ('s' if r['hold'] != 1 else ''):>8}{r['n']:>8}{_cell(r['followed']):>10}"
            f"{_cell(r['long']):>13}{_cell(r['buy_hold']):>10}{_cell(r['gap']):>8}  {interval:<17}"
            f"{r['followed_gbp']:>+13.2f}{r['independent']:>8}{sells:>14}  {'MEETS the four tests' if r['verdict'] else 'no'}")
    for r in results:
        if r["failures"]:
            lines.append(f"  {r['hold']} day{'s' if r['hold'] != 1 else ''}: " + "; ".join(r["failures"]))
    lines += ["", "The fifth test, that luck alone crowns about one lucky pair in 50, is checked by "
                  "tools/stocks_placebo.py."]
    return "\n".join(lines)
