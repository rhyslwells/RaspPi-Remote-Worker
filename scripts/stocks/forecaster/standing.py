"""
Which model to trust: a model's standing, and the rules that turn it into a pick.

Two picks live here, and the dashboard and the nightly run both go through this module:
- the assigned model, one per stock and hold length (``assign``, ``assigned``), and
- the pooled winner, all stocks together (``pooled_winner``), the fallback for a stock with no assignment.
``pick_model`` is that fallback order. ``AUTO_MODEL`` is the dropdown value that means "use that pick".

The assigned model: one per stock and hold length, refreshed after every forecaster run.

For each (stock, daily horizon) the scored forecasts whose target fell in the last
CHAMPION_STOCK_WINDOW_DAYS days are ranked by net profit per trade. A real model (not a baseline:
naive, seasonal_naive) qualifies with at least CHAMPION_STOCK_MIN_SAMPLE scored trades, a positive average after costs, and
a lead over both always-long and naive on the same stock; when none does, any real model with enough
trades and a positive average after costs will do. The sitting champion keeps the title
unless a challenger beats its average by CHAMPION_MARGIN, so the assignment does not flip on noise.
Nobody qualifying clears the assignment (the dashboard then falls back to the pooled winner).
Every change is appended to champion_history. Reads forecasts and forecast_evals, writes only
champions and champion_history.
"""

import logging
import sqlite3
from datetime import datetime, timedelta, timezone

from stocks.collector import config
from stocks.forecaster.models import BASELINES

logger = logging.getLogger(__name__)
FMT = "%Y-%m-%dT%H:%M:%SZ"
AUTO_MODEL = "__winner__"  # the model dropdown's "Winner (auto)" value


def pooled_winner(rows: list, days: int):
    """
    The winning model for a hold length, all stocks pooled. ``rows`` is the dashboard's leaderboard for
    the last ``days`` days, best first. To qualify a model must be a real one (not a baseline: naive,
    seasonal_naive) with at least MIN_SAMPLE scored trades, a positive average after costs, and be ahead
    of always-long and of naive. None when nobody qualifies, in which case the pages suggest nothing
    rather than fall back to an unproven model. ``narrow`` is set when the lead over the runner-up is
    under CHAMPION_MARGIN, a hint that the title could change at the next look.
    """
    ok = [r for r in rows
          if r["model"] not in BASELINES and r["n_trades"] >= config.MIN_SAMPLE
          and r["mean_pnl"] is not None and r["mean_pnl"] > 0
          and (r["mean_long"] is None or r["mean_pnl"] > r["mean_long"])
          and (r["mean_naive"] is None or r["mean_pnl"] > r["mean_naive"])]
    if not ok:
        return None
    top, runner = ok[0], (ok[1] if len(ok) > 1 else None)
    return {"model": top["model"], "row": top, "days": days,
            "runner_up": runner["model"] if runner else None,
            "narrow": bool(runner is not None and top["mean_pnl"] < runner["mean_pnl"] * (1 + config.CHAMPION_MARGIN))}


def assigned(conn, bar_size: str, horizon_bars: int) -> dict:
    """{yahoo symbol: row} of the models assigned to each stock for a hold length (champions table).
    Empty for a database from before schema v4, or before the forecaster has assigned anything."""
    try:
        rows = conn.execute("SELECT * FROM champions WHERE bar_size=? AND horizon_bars=?",
                            (bar_size, horizon_bars)).fetchall()
    except sqlite3.OperationalError:
        return {}
    return {r["symbol"]: dict(r) for r in rows}


def pick_model(assigned_row, pooled):
    """The model to use for one stock: its assigned model if it has one, else the pooled winner's, else None.
    ``assigned_row`` is a row from ``assigned``; ``pooled`` is what ``pooled_winner`` returned (or None)."""
    if assigned_row:
        return assigned_row["model"]
    return pooled["model"] if pooled else None


def _stats(conn, since: str) -> dict:
    """{(symbol, horizon): {model: {n, mean, long}}} over scored daily trades since ``since``."""
    rows = conn.execute(
        "SELECT f.symbol, f.horizon_bars AS h, f.model, count(*) AS n, "
        "avg(e.pnl_gbp / e.stake_gbp) AS mean, avg(e.baseline_long_pnl_gbp / e.stake_gbp) AS long_ "
        "FROM forecast_evals e JOIN forecasts f ON f.id = e.forecast_id "
        "WHERE f.bar_size = '1d' AND e.status = 'scored' AND f.target_ts >= ? "
        "GROUP BY f.symbol, f.horizon_bars, f.model",
        (since,),
    ).fetchall()
    out: dict = {}
    for r in rows:
        out.setdefault((r["symbol"], r["h"]), {})[r["model"]] = {"n": r["n"], "mean": r["mean"], "long": r["long_"]}
    return out


def qualifying(models: dict) -> list:
    """
    [(model, stats)] best first. Strict: real models that beat zero, always-long and naive with enough
    trades. If none does, fall back to the real models that merely average a profit after costs with
    enough trades, so a stock is not left bare just because always-long or naive happened to do better.
    """
    naive = models.get("naive")
    strict, relaxed = [], []
    for name, s in models.items():
        if name in BASELINES or s["n"] < config.CHAMPION_STOCK_MIN_SAMPLE or s["mean"] is None or s["mean"] <= 0:
            continue
        relaxed.append((name, s))
        if s["long"] is not None and s["mean"] <= s["long"]:
            continue
        if naive and naive["mean"] is not None and s["mean"] <= naive["mean"]:
            continue
        strict.append((name, s))
    return sorted(strict or relaxed, key=lambda x: -x[1]["mean"])


def choose(ranked: list, incumbent):
    """The (model, stats) that should hold the title, or None. Applies the stickiness margin."""
    if not ranked:
        return None
    top = ranked[0]
    held = next((x for x in ranked if x[0] == incumbent), None)
    if held is None or top[0] == incumbent:
        return top
    return top if top[1]["mean"] > held[1]["mean"] * (1 + config.CHAMPION_MARGIN) else held


def assign(conn, now=None) -> dict:
    """Re-rank every stock and hold length. Returns {"changed": n, "assigned": n}."""
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime(FMT)
    since = (now - timedelta(days=config.CHAMPION_STOCK_WINDOW_DAYS)).strftime(FMT)
    stats = _stats(conn, since)
    current = {
        (r["symbol"], r["horizon_bars"]): r
        for r in conn.execute("SELECT * FROM champions WHERE bar_size = '1d'")
    }
    changed = 0
    with conn:
        for key in set(stats) | set(current):
            symbol, h = key
            held = current.get(key)
            pick = choose(qualifying(stats.get(key, {})), held["model"] if held else None)
            if pick is None:
                if held:
                    conn.execute("DELETE FROM champions WHERE symbol=? AND bar_size='1d' AND horizon_bars=?", (symbol, h))
                    conn.execute(
                        "INSERT INTO champion_history (symbol, bar_size, horizon_bars, model, previous_model, changed_at) "
                        "VALUES (?, '1d', ?, NULL, ?, ?)", (symbol, h, held["model"], stamp))
                    changed += 1
                continue
            model, s = pick
            if held and held["model"] == model:
                conn.execute(
                    "UPDATE champions SET mean_pnl=?, n_trades=?, assigned_at=? "
                    "WHERE symbol=? AND bar_size='1d' AND horizon_bars=?", (s["mean"], s["n"], stamp, symbol, h))
                continue
            conn.execute(
                "INSERT OR REPLACE INTO champions (symbol, bar_size, horizon_bars, model, since, assigned_at, mean_pnl, n_trades) "
                "VALUES (?, '1d', ?, ?, ?, ?, ?, ?)", (symbol, h, model, stamp, stamp, s["mean"], s["n"]))
            conn.execute(
                "INSERT INTO champion_history (symbol, bar_size, horizon_bars, model, previous_model, changed_at) "
                "VALUES (?, '1d', ?, ?, ?, ?)", (symbol, h, model, held["model"] if held else None, stamp))
            changed += 1
    assigned = conn.execute("SELECT count(*) FROM champions WHERE bar_size = '1d'").fetchone()[0]
    logger.info("champions: %d change(s), %d assignment(s) now", changed, assigned)
    return {"changed": changed, "assigned": assigned}
