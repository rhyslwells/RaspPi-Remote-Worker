"""
Which model to trust: a model's standing, and the rules that turn it into a pick.

Two picks live here, and the dashboard and the nightly run both go through this module:
- the assigned model, one per stock and hold length (``assign``, ``assigned``), and
- the pooled winner, all stocks together (``pooled_winner``), the pick when no stock is chosen. A stock with no
  assignment is never given the pooled winner: its suggestion is naive, a hold, labelled the fallback.
``pick_model`` is the order of those two picks. ``AUTO_MODEL`` is the dropdown value that means "use that pick".

The assigned model: one per stock and hold length, refreshed after every forecaster run.

For each (stock, daily horizon) the forecasts whose target fell in the last CHAMPION_STOCK_WINDOW_DAYS
days are ranked by error skill: 1 - MAE(model) / MAE(yardstick) on the return, against naive (predicts 0), drift
(the trailing 60-session pace carried forward) and seasonal_naive, taking the smallest. A real model (not a baseline: naive, seasonal_naive) qualifies with
positive skill that a Diebold-Mariano test finds real against naive and against drift (one-sided p <=
CHAMPION_SKILL_P, overlapping targets allowed for) and positive skill against seasonal_naive, and then must pass the profit gate: at least CHAMPION_STOCK_MIN_SAMPLE scored
trades, a positive average after costs, and a lead over both always-long and naive. The sitting champion keeps
the title unless a challenger's skill beats its skill by CHAMPION_MARGIN, so the assignment does not flip on noise.
Nobody qualifying clears the assignment (the suggestion is then naive's, labelled the fallback).
Every change is appended to champion_history. Reads forecasts and forecast_evals, writes only
champions and champion_history.
"""

import logging
import math
import sqlite3
from bisect import bisect_right
from datetime import datetime, timedelta, timezone

from stocks.collector import config
from stocks.forecaster.models import BASELINES

logger = logging.getLogger(__name__)
FMT = "%Y-%m-%dT%H:%M:%SZ"
DRIFT_DAYS = 60  # sessions of past returns behind the drift yardstick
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


def error_skill(diffs: list, naive_abs: list, horizon: int):
    """
    (skill, p) of a model against naive over matured forecasts in target order. ``diffs`` is naive's absolute
    error minus the model's (positive = the model was closer), ``naive_abs`` is naive's absolute error (the
    absolute actual return). skill = mean(diffs) / mean(naive_abs). p is the one-sided Diebold-Mariano p-value
    that the model's mean error is below naive's: the variance uses Bartlett-weighted autocovariances up to
    ``horizon - 1`` lags because a hold of h days shares h-1 days with the next forecast, and the normal
    distribution is used (no small-sample correction). (None, None) when there is nothing to compare.
    """
    n = len(diffs)
    base = sum(naive_abs) / n if n else 0.0
    if n < 2 or base <= 0:
        return None, None
    mean = sum(diffs) / n
    dev = [d - mean for d in diffs]
    lrv = sum(x * x for x in dev) / n
    for k in range(1, min(horizon, n)):
        lrv += 2 * (1 - k / horizon) * sum(dev[i] * dev[i - k] for i in range(k, n)) / n
    skill = mean / base
    if lrv <= 0:
        return skill, (0.0 if mean > 0 else 1.0)
    z = mean / math.sqrt(lrv / n)
    return skill, 0.5 * math.erfc(z / math.sqrt(2))


def drift_forecast(window, h: int) -> float:
    """The drift yardstick's forecast: the average daily log return across ``window`` (DRIFT_DAYS + 1 closes,
    oldest first, the last one the issue day's), carried forward ``h`` sessions, as a simple return."""
    mean_log = (math.log(window[-1]) - math.log(window[0])) / (len(window) - 1)
    return math.exp(mean_log * h) - 1


def drift_loader(conn):
    """A function (symbol, issued_at, horizon, actual_return) -> the absolute error of a constant-drift forecast,
    or None. The drift forecast is ``drift_forecast``: the average daily log return of the 60 sessions up to the
    issue day, carried forward ``horizon`` sessions. It only reads bars on or before the issue day."""
    cache: dict = {}

    def loader(symbol, issued_at, h, actual):
        if symbol not in cache:
            rows = conn.execute("SELECT date, close FROM bars_1d WHERE symbol=? AND close IS NOT NULL AND close > 0 "
                                "ORDER BY date", (symbol,)).fetchall()
            cache[symbol] = ([r[0] for r in rows], [r[1] for r in rows])
        dates, closes = cache[symbol]
        idx = bisect_right(dates, issued_at[:10]) - 1
        if idx < DRIFT_DAYS:
            return None
        return abs(actual - drift_forecast(closes[idx - DRIFT_DAYS: idx + 1], h))

    return loader


def skill_stats(h: int, series: dict) -> dict:
    """
    {model: {skill, p, skill_drift, p_drift, skill_seas, p_seas, rank_skill, n_err}} for one stock and hold
    length. ``series`` is {model: [(issued_at, actual_return, abs_error, drift_abs_error or None), ...]} in
    target order. Each model is scored against three yardsticks on the same issue days: naive (no change),
    drift (the trailing average pace carried forward, so a model cannot look skilled just by leaning long in a
    rising market) and seasonal_naive (a short-term reversal bet). ``rank_skill`` is the smallest of the skills
    that could be worked out: a model is only as good as the hardest yardstick it faces.
    """
    seas = {i: err for i, _a, err, _d in series.get("seasonal_naive", [])}
    out = {}
    for model, items in series.items():
        s = {"n_err": len(items)}
        sets = {
            "": ([abs(a) - err for _i, a, err, _d in items], [abs(a) for _i, a, _e, _d in items]),
            "_drift": ([d - err for _i, _a, err, d in items if d is not None],
                       [d for _i, _a, _e, d in items if d is not None]),
            "_seas": ([seas[i] - err for i, _a, err, _d in items if i in seas],
                      [seas[i] for i, _a, _e, _d in items if i in seas]),
        }
        for tag, (d, base) in sets.items():
            s["skill" + tag], s["p" + tag] = error_skill(d, base, h)
        known = [s[k] for k in ("skill", "skill_drift", "skill_seas") if s[k] is not None]
        s["rank_skill"] = min(known) if known else None
        out[model] = s
    return out


def model_stats(conn, since: str) -> dict:
    """{(symbol, horizon): {model: {n, mean, long, <skill_stats fields>}}} since ``since``: profit over scored
    daily trades (n, mean, long, shares of the stake) and error skill over every matured forecast."""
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
        out.setdefault((r["symbol"], r["h"]), {})[r["model"]] = {
            "n": r["n"], "mean": r["mean"], "long": r["long_"], "skill": None, "p": None, "rank_skill": None, "n_err": 0}
    errs = conn.execute(
        "SELECT f.symbol, f.horizon_bars AS h, f.model, f.issued_at, e.actual_return AS a, e.abs_error AS err "
        "FROM forecast_evals e JOIN forecasts f ON f.id = e.forecast_id "
        "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade') AND e.abs_error IS NOT NULL "
        "AND f.target_ts >= ? ORDER BY f.target_ts, f.issued_at", (since,)).fetchall()
    drift = drift_loader(conn)
    series: dict = {}
    for r in errs:
        series.setdefault((r["symbol"], r["h"]), {}).setdefault(r["model"], []).append(
            (r["issued_at"], r["a"], r["err"], drift(r["symbol"], r["issued_at"], r["h"], r["a"])))
    for key, by_model in series.items():
        for model, st in skill_stats(key[1], by_model).items():
            if model in out.get(key, {}):
                out[key][model].update(st)
    return out


def pinball(y: float, q: float, tau: float) -> float:
    """Quantile loss of the forecast ``q`` for the outcome ``y`` at level ``tau`` (0 is perfect)."""
    d = y - q
    return tau * d if d >= 0 else (tau - 1) * d


def band_scores(conn, since: str, horizon: int) -> list:
    """
    How good the forecast distribution is, not just the middle: per model and hold length (all stocks together),
    the share of outcomes inside the q10 to q90 band (a good band holds 80%) and the pinball loss over the
    q10, q50 and q90 returns against naive's band on the same stock and day (``skill`` = 1 - loss / naive's
    loss; naive's band is centred on today's close with the shared volatility width). ``stocks_ahead`` counts
    the stocks where that skill is positive. Best skill first. Baselines are included so they can be read
    against; the shared volatility band means the band width alone differs little between models.
    """
    rows = conn.execute(
        "SELECT f.symbol, f.model, f.issued_at, f.last_close, f.pred_close, f.q10, f.q90, e.actual_return AS a, "
        "e.in_band FROM forecast_evals e JOIN forecasts f ON f.id = e.forecast_id "
        "WHERE f.bar_size = '1d' AND f.horizon_bars = ? AND e.status IN ('scored', 'no_trade') "
        "AND e.actual_return IS NOT NULL AND f.q10 IS NOT NULL AND f.q90 IS NOT NULL AND f.target_ts >= ?",
        (horizon, since)).fetchall()
    loss = {}
    for r in rows:
        c = r["last_close"]
        loss[(r["symbol"], r["model"], r["issued_at"])] = (
            pinball(r["a"], r["q10"] / c - 1, 0.1) + pinball(r["a"], r["pred_close"] / c - 1, 0.5)
            + pinball(r["a"], r["q90"] / c - 1, 0.9)) / 3
    agg: dict = {}
    for r in rows:
        base = loss.get((r["symbol"], "naive", r["issued_at"]))
        if base is None:
            continue
        a = agg.setdefault(r["model"], {"n": 0, "hit": 0, "loss": 0.0, "base": 0.0, "stocks": {}})
        mine = loss[(r["symbol"], r["model"], r["issued_at"])]
        a["n"] += 1
        a["hit"] += r["in_band"] or 0
        a["loss"] += mine
        a["base"] += base
        s = a["stocks"].setdefault(r["symbol"], [0.0, 0.0])
        s[0] += mine
        s[1] += base
    out = [{"model": m, "n": a["n"], "coverage": a["hit"] / a["n"], "skill": 1 - a["loss"] / a["base"],
            "stocks": len(a["stocks"]), "stocks_ahead": sum(1 for x, y in a["stocks"].values() if x < y)}
           for m, a in agg.items() if a["n"] and a["base"] > 0]
    return sorted(out, key=lambda r: -r["skill"])


def has_skill(s: dict) -> bool:
    """Closer than naive and than the constant-drift forecast with a real lead (p <= CHAMPION_SKILL_P), and
    closer than seasonal_naive. A yardstick with nothing to compare (``None``: too few bars or no seasonal
    forecasts on the same days) is not held against the model, but naive's test must be there."""
    if s.get("skill") is None or s["skill"] <= 0 or s.get("p") is None or s["p"] > config.CHAMPION_SKILL_P:
        return False
    if s.get("skill_drift") is not None and (s["skill_drift"] <= 0 or s["p_drift"] > config.CHAMPION_SKILL_P):
        return False
    return s.get("skill_seas") is None or s["skill_seas"] > 0


def qualifying(models: dict) -> list:
    """
    [(model, stats)] best first by error skill: real models (not baselines) whose error beats naive's with
    significance (skill > 0, p <= CHAMPION_SKILL_P) and that pass the profit gate: enough trades, an average
    positive after costs, ahead of both always-long and naive on the same stock. Empty when none does; the
    suggestion is then naive's, labelled as the fallback (``suggest``), never the least bad model.
    """
    naive = models.get("naive")
    out = []
    for name, s in models.items():
        if name in BASELINES or s["n"] < config.CHAMPION_STOCK_MIN_SAMPLE or s["mean"] is None or s["mean"] <= 0:
            continue
        if not has_skill(s):
            continue
        if s["long"] is not None and s["mean"] <= s["long"]:
            continue
        if naive and naive["mean"] is not None and s["mean"] <= naive["mean"]:
            continue
        out.append((name, s))
    return sorted(out, key=lambda x: -x[1]["rank_skill"])


def choose(ranked: list, incumbent):
    """The (model, stats) that should hold the title, or None. Applies the stickiness margin."""
    if not ranked:
        return None
    top = ranked[0]
    held = next((x for x in ranked if x[0] == incumbent), None)
    if held is None or top[0] == incumbent:
        return top
    return top if top[1]["rank_skill"] > held[1]["rank_skill"] * (1 + config.CHAMPION_MARGIN) else held


def assign(conn, now=None) -> dict:
    """Re-rank every stock and hold length. Returns {"changed": n, "assigned": n}."""
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime(FMT)
    since = (now - timedelta(days=config.CHAMPION_STOCK_WINDOW_DAYS)).strftime(FMT)
    stats = model_stats(conn, since)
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
