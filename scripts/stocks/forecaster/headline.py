"""
The headline measure: what following the suggestions earned, against cash and against buy-and-hold.

This is the number every change to the champion rule is judged by (OBJECTIVE.md, "How progress is judged").
For one hold length it takes every stored suggestion (source ``replay``: the walk-forward replay; or ``live``:
the nightly run's own) whose call has been scored, and reports, as a share of the stake net of costs:

- ``followed``: what following every suggestion earned. A hold earns 0, which is cash.
- ``buy_hold``: what owning the stock over the same windows earned, with no cost (buy-and-hold buys once, so it does
  not pay the cost again every window).
- ``gap``: followed minus buy-and-hold. Shown, not judged: the default stance is cash, so the rule is in the market
  on a minority of days and cannot beat owning the stock all the time in a rising market, whatever its timing.
- ``long``: what buying on the same days earned, net of the cost every time (always-long, the capability
  yardstick the champion rule scores against).
- ``matched``: what a random timer would have earned that is in the market as often as the rule and in the same
  direction mix: ``exposure_buy * long + exposure_sell * short`` over every suggestion, where a short earns
  ``-buy_hold - cost``. Costs are paid, drift is earned in proportion to the time spent in the market, and nothing
  about when to trade is known.
- ``edge``: followed minus matched. This is the timing skill, and the one the verdict judges. It is zero in
  expectation for a rule with no skill, however bullish or bearish its mix, and it is what the placebo run's
  models are meant to show up as.

Both gaps carry an 80% interval that allows for overlap. A suggestion is issued every day and a hold of h days
shares its window with the next h-1 suggestions, so the days are not independent. The interval comes from the
difference averaged over the stocks on each issue day (stocks move together) with a Newey-West standard error over
the hold length, never from counting suggestions as independent samples.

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


def _interval(diffs: list[tuple[str, float]], hold: int, mean: float | None) -> tuple[float | None, float | None]:
    """The 80% interval around ``mean`` (the average of ``diffs``, (issue day, difference) pairs): the differences
    are averaged over the stocks on each day, then given a Newey-West error over the hold length."""
    per_day: dict = defaultdict(list)
    for day, d in diffs:
        per_day[day].append(d)
    se = newey_west_se([sum(v) / len(v) for _, v in sorted(per_day.items())], hold)
    if mean is None or math.isnan(se):
        return None, None
    return mean - Z80 * se, mean + Z80 * se


def summarise(rows: list, hold: int) -> dict:
    """The headline for one hold length from its scored suggestions (mappings as ``_ROWS`` returns them)."""
    n = len(rows)
    buys = [r["followed"] for r in rows if r["action"] == "buy"]
    sells = [r["followed"] for r in rows if r["action"] == "sell"]
    e_buy, e_sell = len(buys) / n, len(sells) / n
    # what a random timer in the market as often, in the same mix, earns on this suggestion's own window: it is
    # long with chance e_buy (earning always-long) and short with chance e_sell (earning -buy-and-hold less cost)
    matched_rows = [e_buy * r["long_"] + e_sell * (r["long_"] - 2 * r["hold_"]) for r in rows]
    followed = _mean([r["followed"] for r in rows])
    buy_hold = _mean([r["hold_"] for r in rows])
    matched = _mean(matched_rows)
    gap, edge = followed - buy_hold, followed - matched
    gap_lo, gap_hi = _interval([(r["day"], r["followed"] - r["hold_"]) for r in rows], hold, gap)
    edge_lo, edge_hi = _interval([(r["day"], r["followed"] - m) for r, m in zip(rows, matched_rows, strict=True)],
                                 hold, edge)
    out = {
        "hold": hold, "n": n, "days": len({r["day"] for r in rows}), "buys": len(buys), "sells": len(sells),
        "exposure": e_buy + e_sell, "followed": followed, "long": _mean([r["long_"] for r in rows]),
        "buy_hold": buy_hold, "gap": gap, "gap_lo": gap_lo, "gap_hi": gap_hi,
        "matched": matched, "edge": edge, "edge_lo": edge_lo, "edge_hi": edge_hi,
        "followed_gbp": sum(r["followed_gbp"] for r in rows), "hold_gbp": sum(r["hold_gbp"] for r in rows),
        "buy_mean": _mean(buys), "sell_mean": _mean(sells), "independent": independent_trades(rows),
    }
    out["verdict"], out["failures"] = verdict(out)
    return out


def verdict(r: dict) -> tuple[bool, list[str]]:
    """Whether ``summarise``'s result passes the first four tests of OBJECTIVE.md's "Done when", and every test
    it fails: above cash; above a random timer in the market as often (the ``edge``) with the 80% interval's
    lower end above zero; at least ``HEADLINE_MIN_TRADES`` independent trades; sells that earn on their own (a
    hold length with no sells has nothing to prove there)."""
    fails = []
    if r["followed"] is None or r["followed"] <= 0:
        fails.append("does not beat cash")
    if r["edge"] is None or r["edge"] <= 0:
        fails.append("does not beat a random timer in the market as often")
    elif r["edge_lo"] is None or r["edge_lo"] <= 0:
        fails.append("lead over a random timer is not clear of zero")
    if r["independent"] < config.HEADLINE_MIN_TRADES:
        fails.append(f"only {r['independent']} independent trades (needs {config.HEADLINE_MIN_TRADES})")
    if r["sells"] and r["sell_mean"] <= 0:
        fails.append("the sells lose money")
    return not fails, fails


def holds(conn, source: str = "replay") -> list[int]:
    """The hold lengths that have stored daily suggestions from ``source``, shortest first."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}")
    return sorted({r[0] for r in conn.execute(
        "SELECT DISTINCT horizon_bars FROM suggestions WHERE bar_size = '1d' AND source = ?", (source,))})


def rows(conn, source: str, hold: int, symbols: list[str] | None = None) -> list:
    """The scored suggestions of one source and hold length, in stock then issue-day order, as ``summarise``
    takes them: symbol, day, target_ts, action, and the shares of the stake ``followed`` (what following the
    suggestion earned, net of the cost stored on the row), ``long_`` (always-long, net of the same cost) and
    ``hold_`` (buy-and-hold, cost free), with ``followed_gbp`` and ``hold_gbp`` in pounds.
    ``symbols`` (Yahoo symbols) limits the stocks; None is every stock."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}")
    got = conn.execute(_ROWS, (source, hold)).fetchall()
    return [r for r in got if symbols is None or r["symbol"] in symbols]


def measure(conn, source: str = "replay", symbols: list[str] | None = None) -> list[dict]:
    """The headline for each hold length that has scored suggestions from ``source`` ('replay' or 'live'),
    shortest hold first. ``symbols`` (Yahoo symbols) limits the stocks; None is every stock."""
    out = []
    for h in holds(conn, source):
        got = rows(conn, source, h, symbols)
        if got:
            out.append(summarise(got, h))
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
        "windows and pays no cost. 'Same exposure' is a random timer in the market as often as the rule, in the same "
        "long and short mix; the edge over it is the timing skill, and the 80% interval allows for overlapping hold "
        "windows. The gap to buy-and-hold is shown, not judged.", "",
        f"{'hold':>8}{'in market':>10}{'followed':>10}{'buy&hold':>10}{'gap':>8}{'same exp.':>11}{'edge':>8}  "
        f"{'80% interval':<17}{'followed GBP':>13}{'indep.':>8}{'sells':>14}  verdict",
    ]
    for r in results:
        interval = "-" if r["edge_lo"] is None else f"({_cell(r['edge_lo'])} to {_cell(r['edge_hi'])})"
        sells = "none" if not r["sells"] else f"{_cell(r['sell_mean'], 1)}% x {r['sells']}"
        lines.append(
            f"{str(r['hold']) + ' day' + ('s' if r['hold'] != 1 else ''):>8}{100 * r['exposure']:>9.0f}%"
            f"{_cell(r['followed']):>10}{_cell(r['buy_hold']):>10}{_cell(r['gap']):>8}{_cell(r['matched']):>11}"
            f"{_cell(r['edge']):>8}  {interval:<17}{r['followed_gbp']:>+13.2f}{r['independent']:>8}{sells:>14}  "
            f"{'MEETS the four tests' if r['verdict'] else 'no'}")
    for r in results:
        if r["failures"]:
            lines.append(f"  {r['hold']} day{'s' if r['hold'] != 1 else ''}: " + "; ".join(r["failures"]))
    lines += ["", "The fifth test, that luck alone crowns about one lucky pair in 50, is checked by "
                  "tools/stocks_placebo.py."]
    return "\n".join(lines)
