"""
The suggestion for a stock and hold length on a day, stored with the reason it was made (``suggestions``).

Two writers, one shape:
- ``replay``: walk-forward over past days. On each issue day t the champion is worked out from the matured
  forecasts whose target had arrived by t (the maturity lag: a 5-day call counts only once its target close
  is known) and whose target fell in the last ``window_days`` days, using the same rules as the live
  assignment (``standing.qualifying`` and ``standing.choose``, including the stickiness margin). That day's
  suggestion is the champion's forecast issued on t. Nothing after t is used, so the record is not flattered
  by the data that picked the champion. Rows are source 'replay' and are regenerated each time.
- ``record_live``: the nightly run stores the suggestion it makes from the stock's assigned model
  (``champions``). Rows are source 'live' and are never changed once written.

When no real model qualifies the suggestion is naive's forecast (a hold) and says so. Reads forecasts,
forecast_evals and champions; writes only suggestions.
"""

import json
import logging
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from stocks.collector import config
from stocks.forecaster import standing

logger = logging.getLogger(__name__)
FMT = standing.FMT
ACTIONS = {"long": "buy", "short": "sell", "no_trade": "hold"}
CODES = ("champion", "naive_fallback", "champion_abstained")


def _move(fc) -> float:
    return fc["pred_close"] / fc["last_close"] - 1


def build(fc, code: str, champ: dict | None, window_days: int, horizon: int) -> dict:
    """The suggestion row (action, reason fields and sentence) for forecast ``fc`` (a mapping with the
    forecasts columns). ``champ`` is {model, n, mean, long} (shares of the stake) or None for the fallback."""
    action = ACTIONS[fc["direction"]]
    move = _move(fc)
    stake = config.STAKE_GBP
    fields = {
        "model": fc["model"], "horizon_days": horizon, "move_pct": round(100 * move, 3),
        "threshold_pct": config.DIRECTION_THRESHOLD_BPS / 100, "cost_bps": config.COST_BPS,
        "q10_pct": None if fc["q10"] is None else round(100 * (fc["q10"] / fc["last_close"] - 1), 3),
        "q90_pct": None if fc["q90"] is None else round(100 * (fc["q90"] / fc["last_close"] - 1), 3),
        "p_up": fc["p_up"], "window_days": window_days,
        "min_sample": config.CHAMPION_STOCK_MIN_SAMPLE,
        "champion_trades": champ["n"] if champ else None,
        "champion_skill_pct": None if not champ or champ.get("rank_skill") is None else round(100 * champ["rank_skill"], 2),
        "champion_skill_p": None if not champ or champ.get("p") is None else round(champ["p"], 4),
        "champion_mean_gbp": None if not champ else round(champ["mean"] * stake, 4),
        "always_long_mean_gbp": None if not champ or champ.get("long") is None else round(champ["long"] * stake, 4),
    }
    span = f"{horizon} trading day{'s' if horizon != 1 else ''}"
    if action == "hold":
        what = (f"Hold: {fc['model']} expects {100 * move:+.2f}% over {span}, inside the "
                f"{fields['threshold_pct']:g}% threshold, so a trade would not cover its costs.")
    else:
        what = (f"{action.capitalize()}: {fc['model']} expects {100 * move:+.2f}% over {span}"
                + (f" (range {fields['q10_pct']:+.1f}% to {fields['q90_pct']:+.1f}%)"
                   if fields["q10_pct"] is not None and fields["q90_pct"] is not None else "")
                + (f", chance of a rise {fc['p_up']:.0%}." if fc["p_up"] is not None else "."))
    if code == "champion" and champ:
        skill = (f"Its forecasts are {fields['champion_skill_pct']:.1f}% closer than naive's (p={fields['champion_skill_p']:.2f}). "
                 if fields["champion_skill_pct"] is not None else "")
        why = (f" It is this stock's best model for this hold. {skill}It made £{fields['champion_mean_gbp']:+.2f} per trade "
               f"after costs over {champ['n']} trades in the last {window_days} days"
               + (f", ahead of always-long (£{fields['always_long_mean_gbp']:+.2f})." if fields["always_long_mean_gbp"]
                  is not None else "."))
    elif code == "champion_abstained":
        why = " The stock's best model made no forecast that day, so naive is shown."
    else:
        why = (f" No model has shown forecasting skill here: it must be closer than naive and than a constant-drift forecast (p<={config.CHAMPION_SKILL_P:g}), "
               f"then make money after costs over {config.CHAMPION_STOCK_MIN_SAMPLE}+ trades in the last {window_days} days "
               "and beat always-long, so naive is shown.")
    return {"action": action, "reason_code": code, "fields": fields, "text": what + why}


def _store(conn, source: str, fc, built: dict, now: str) -> int:
    cur = conn.execute(
        "INSERT OR IGNORE INTO suggestions (symbol, bar_size, horizon_bars, issued_at, source, model, forecast_id, "
        "action, reason_code, reason_json, reason_text, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (fc["symbol"], "1d", fc["horizon_bars"], fc["issued_at"], source, fc["model"], fc["id"], built["action"],
         built["reason_code"], json.dumps(built["fields"]), built["text"], now))
    return cur.rowcount


def _now() -> str:
    return datetime.now(timezone.utc).strftime(FMT)


def replay(conn, symbols: list[str] | None = None, window_days: int | None = None) -> dict:
    """Rebuild the replay suggestions for ``symbols`` (Yahoo symbols; None = every stock with forecasts).
    Existing 'replay' rows for those stocks are deleted first (they are derived, never a record). Returns
    {"written", "champion_days", "fallback_days", "first_champion"}, the last mapping stock to the first
    day a champion existed, so a reader sees how much of the history is honest champion record."""
    window_days = window_days or config.CHAMPION_STOCK_WINDOW_DAYS
    rows = conn.execute(
        "SELECT f.id, f.symbol, f.horizon_bars, f.model, f.issued_at, f.target_ts, f.last_close, f.pred_close, "
        "f.q10, f.q90, f.p_up, f.direction, e.status, e.pnl_gbp, e.baseline_long_pnl_gbp, e.stake_gbp, "
        "e.actual_return, e.abs_error "
        "FROM forecasts f LEFT JOIN forecast_evals e ON e.forecast_id = f.id WHERE f.bar_size = '1d'").fetchall()
    drift = standing.drift_loader(conn)
    groups: dict = defaultdict(list)
    for r in rows:
        if symbols is None or r["symbol"] in symbols:
            groups[(r["symbol"], r["horizon_bars"])].append(r)
    now = _now()
    out = {"written": 0, "champion_days": 0, "fallback_days": 0, "first_champion": {}}
    with conn:
        wanted = sorted({s for s, _ in groups})
        for symbol in wanted:
            conn.execute("DELETE FROM suggestions WHERE symbol = ? AND source = 'replay'", (symbol,))
        for (symbol, h), grp in sorted(groups.items()):
            by_day: dict = defaultdict(dict)
            for r in grp:
                by_day[r["issued_at"]][r["model"]] = r
            scored = sorted((r for r in grp if r["status"] == "scored"), key=lambda r: r["target_ts"])
            live: dict = defaultdict(deque)  # model -> (target_ts, pnl share, always-long share) inside the window
            sums: dict = defaultdict(lambda: [0.0, 0.0])
            errs_all = sorted((r for r in grp if r["status"] in ("scored", "no_trade") and r["abs_error"] is not None),
                              key=lambda r: (r["target_ts"], r["issued_at"]))
            errs: dict = defaultdict(deque)  # model -> (target_ts, issued_at, actual, error, drift error) in the window
            nxt, nxt_err, incumbent = 0, 0, None
            for day in sorted(by_day):
                while nxt < len(scored) and scored[nxt]["target_ts"] <= day:  # matured by this day
                    r = scored[nxt]
                    nxt += 1
                    item = (r["target_ts"], r["pnl_gbp"] / r["stake_gbp"], r["baseline_long_pnl_gbp"] / r["stake_gbp"])
                    live[r["model"]].append(item)
                    sums[r["model"]][0] += item[1]
                    sums[r["model"]][1] += item[2]
                while nxt_err < len(errs_all) and errs_all[nxt_err]["target_ts"] <= day:
                    r = errs_all[nxt_err]
                    nxt_err += 1
                    errs[r["model"]].append((r["target_ts"], r["issued_at"], r["actual_return"], r["abs_error"],
                                             drift(symbol, r["issued_at"], h, r["actual_return"])))
                cutoff = (datetime.strptime(day, FMT) - timedelta(days=window_days)).strftime(FMT)
                for q in errs.values():
                    while q and q[0][0] < cutoff:
                        q.popleft()
                for m, q in live.items():
                    while q and q[0][0] < cutoff:
                        old = q.popleft()
                        sums[m][0] -= old[1]
                        sums[m][1] -= old[2]
                skills = standing.skill_stats(h, {m: [e[1:] for e in q] for m, q in errs.items() if q})
                stats = {}
                for m, q in live.items():
                    if q:
                        stats[m] = {"n": len(q), "mean": sums[m][0] / len(q), "long": sums[m][1] / len(q),
                                    **skills.get(m, {"skill": None, "p": None, "rank_skill": None, "n_err": 0})}
                pick = standing.choose(standing.qualifying(stats), incumbent)
                incumbent = pick[0] if pick else None
                models = by_day[day]
                fc, code, champ = None, "naive_fallback", None
                if pick:
                    champ = {"model": pick[0], **pick[1]}
                    if pick[0] in models:
                        fc, code = models[pick[0]], "champion"
                    else:
                        code = "champion_abstained"
                if fc is None:
                    fc = models.get("naive")
                    if fc is None:
                        continue
                    out["fallback_days"] += 1
                else:
                    out["champion_days"] += 1
                    out["first_champion"].setdefault(symbol, day)
                out["written"] += _store(conn, "replay", fc, build(fc, code, champ if code == "champion" else None,
                                                                     window_days, h), now)
    return out


def record_live(conn, forecast_ids: list[int]) -> int:
    """Store the suggestion for each stock and hold length from the forecasts a live run just made
    (``forecast_ids``): the stock's assigned model's forecast, else naive's. Existing live rows are kept.
    Run after ``standing.assign`` so the assignment is current. Returns rows written."""
    if not forecast_ids:
        return 0
    marks = ",".join("?" * len(forecast_ids))
    fcs = conn.execute(f"SELECT * FROM forecasts WHERE id IN ({marks}) AND bar_size = '1d'", forecast_ids).fetchall()
    by_key: dict = defaultdict(dict)
    for f in fcs:
        by_key[(f["symbol"], f["horizon_bars"])][f["model"]] = f
    now, n = _now(), 0
    with conn:
        for (symbol, h), models in by_key.items():
            held = standing.assigned(conn, "1d", h).get(symbol)
            champ = None
            if held and held["model"] in models:
                champ = {"model": held["model"], "n": held["n_trades"], "mean": held["mean_pnl"], "long": None}
                fc, code = models[held["model"]], "champion"
            elif held:
                fc, code = models.get("naive"), "champion_abstained"
            else:
                fc, code = models.get("naive"), "naive_fallback"
            if fc is None:
                continue
            n += _store(conn, "live", fc, build(fc, code, champ, config.CHAMPION_STOCK_WINDOW_DAYS, h), now)
    return n
