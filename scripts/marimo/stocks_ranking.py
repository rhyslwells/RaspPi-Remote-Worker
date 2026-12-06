# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/stocks_ranking.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/stocks_ranking.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path). Uses the same functions that
# pick the models (scripts/stocks/forecaster/standing.py and the dashboard's champion()).

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys
    from datetime import datetime, timedelta, timezone

    import marimo as mo
    import numpy as np
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parent))
    from stocks import explore
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from stocks.forecaster import standing
    from stocks.forecaster.models import BASELINES

    return BASELINES, standing, config, datetime, db, explore, go, mo, np, q, timedelta, timezone


@app.cell
def _(mo):
    mo.md("""
    # Stocks: why this model

    Shows why each stock has the model it has: every model's record on that stock, which rule
    each one passes or fails, whether the sitting model kept its title on the stickiness margin,
    and whether the leader's lead is bigger than luck. Then the same for the pooled winner. Read only.
    """)
    return


@app.cell
def _(config, mo):
    mo.accordion(
        {
            "The rules, in short": mo.md(
                f"""
                **Per stock** (the model the Suggestions page uses for that stock), refreshed after every
                forecaster run, from scored trades whose target fell in the last
                {config.CHAMPION_STOCK_WINDOW_DAYS} days:

                1. Baselines (naive, seasonal_naive) never hold the title. They are the bar to beat.
                2. Error skill: its forecasts are closer to the real return than naive's (skill above 0), and a
                   Diebold-Mariano test says that is real (p at most {config.CHAMPION_SKILL_P:g}). Models are
                   ranked by skill = 1 - model error / naive error.
                3. The profit gate: at least {config.CHAMPION_STOCK_MIN_SAMPLE} scored trades on that stock, a
                   positive average after costs ({config.COST_BPS:.0f} bps a trade), and ahead of always-long
                   (just buying) and of naive on the same stock. No model clears it: naive is suggested.
                4. The sitting model keeps the title unless a challenger beats its skill by
                   {config.CHAMPION_MARGIN:.0%}. Ranking happens every night, so this stops it flipping on noise.

                **Pooled winner** (used for a stock with no model of its own): all stocks together, last
                {config.CHAMPION_WINDOW_DAYS} days, at least {config.MIN_SAMPLE} trades, positive and ahead of
                always-long and naive. No relaxed fallback.
                """
            )
        }
    )
    return


@app.cell
def _(config, q):
    problem = None
    stocks, daily = [], []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        try:
            stocks = q.symbols()
            daily = [k for k in q.horizons() if q.is_daily(k)]
        except Exception as exc:
            problem = f"Could not read the database: {exc}"
        if problem is None and not daily:
            problem = "No daily forecasts yet (run stocks_forecast backtest or run)."
    return daily, problem, stocks


@app.cell
def _(daily, mo, problem, q, stocks):
    if problem:
        stock = hold = None
        controls = mo.callout(mo.md(problem), kind="warn")
    else:
        stock = mo.ui.dropdown({s["ticker"]: s["yahoo"] for s in stocks}, value=stocks[0]["ticker"], label="Stock")
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in daily}, value=q.horizon_label(daily[0]), label="Hold")
        controls = mo.hstack([stock, hold], justify="start", wrap=True)
    controls
    return hold, stock


@app.cell
def _(standing, config, datetime, db, hold, problem, q, stock, timedelta, timezone):
    # The per-stock numbers exactly as standing.assign() sees them, plus the current holder and its history.
    stats, held, history, daily_rets = {}, None, [], {}
    if not problem:
        _h = q.parse_horizon(hold.value)[1]
        _since = (datetime.now(timezone.utc) - timedelta(days=config.CHAMPION_STOCK_WINDOW_DAYS)).strftime(standing.FMT)
        _conn = db.connect_ro()
        try:
            stats = standing.model_stats(_conn, _since).get((stock.value, _h), {})
            try:
                _row = _conn.execute("SELECT * FROM champions WHERE symbol=? AND bar_size='1d' AND horizon_bars=?",
                                     (stock.value, _h)).fetchone()
                held = dict(_row) if _row else None
                history = [dict(r) for r in _conn.execute(
                    "SELECT changed_at, model, previous_model FROM champion_history "
                    "WHERE symbol=? AND bar_size='1d' AND horizon_bars=? ORDER BY changed_at DESC LIMIT 10",
                    (stock.value, _h))]
            except Exception:  # database from before the champions tables (schema v4)
                pass
            # Per-day net return per trade for each model, for the luck check below.
            for _r in _conn.execute(
                "SELECT f.model, substr(f.issued_at, 1, 10) AS day, e.pnl_gbp / e.stake_gbp AS ret "
                "FROM forecast_evals e JOIN forecasts f ON f.id = e.forecast_id "
                "WHERE f.symbol=? AND f.bar_size='1d' AND f.horizon_bars=? AND e.status='scored' AND f.target_ts >= ? "
                "ORDER BY f.issued_at", (stock.value, _h, _since)):
                daily_rets.setdefault(_r["model"], {})[_r["day"]] = _r["ret"]
        finally:
            _conn.close()
    return daily_rets, held, history, stats


@app.cell
def _(BASELINES, standing, config, held, history, mo, problem, stats, stock, q):
    if problem:
        per_stock = mo.md("")
    elif not stats:
        per_stock = mo.callout(mo.md("No scored trades for this stock and hold in the window yet."), kind="warn")
    else:
        _ranked = standing.qualifying(stats)
        _pool = {m for m, _ in _ranked}
        _naive = stats.get("naive")

        def _why(name, s):
            if name in BASELINES:
                return "baseline: never holds the title"
            if s["n"] < config.CHAMPION_STOCK_MIN_SAMPLE:
                return f"too few trades ({s['n']} of {config.CHAMPION_STOCK_MIN_SAMPLE} needed)"
            if s.get("skill") is None or s["skill"] <= 0:
                return "no closer to the truth than naive"
            if s["p"] is None or s["p"] > config.CHAMPION_SKILL_P:
                return f"closer than naive, but not significant (p={s['p']:.2f})" if s["p"] is not None else "no error record"
            if s["mean"] is None or s["mean"] <= 0:
                return "loses money after costs"
            if s["long"] is not None and s["mean"] <= s["long"]:
                return "behind always-long"
            if _naive and _naive["mean"] is not None and s["mean"] <= _naive["mean"]:
                return "behind naive"
            return "passes every rule"

        _lines = ["| Model | Trades | Net per trade | Always-long, same trades | Skill vs naive | p | Rank | Why |", "|---|---|---|---|---|---|---|---|"]
        _order = {m: i + 1 for i, (m, _) in enumerate(_ranked)}
        for _m, _s in sorted(stats.items(), key=lambda x: -(x[1].get("skill") if x[1].get("skill") is not None else -9)):
            _long = "n/a" if _s["long"] is None else f"{_s['long'] * 1e4:+.1f} bps"
            _skill = "n/a" if _s.get("skill") is None else f"{_s['skill']:+.1%}"
            _pval = "n/a" if _s.get("p") is None else f"{_s['p']:.3f}"
            _lines.append(f"| {_m} | {_s['n']} | {_s['mean'] * 1e4:+.1f} bps | {_long} | "
                          f"{_skill} | {_pval} | {_order.get(_m, '-')} | "
                          f"{_why(_m, _s)} |")
        _pick = standing.choose(_ranked, held["model"] if held else None)
        if _pick is None:
            _bottom = (f"**No model qualifies for {stock.selected_key}.** It has no model of its own; the Suggestions "
                       "page falls back to the pooled winner (below), or suggests nothing.")
        elif held and _pick[0] == held["model"] and _ranked[0][0] != held["model"]:
            _top = _ranked[0]
            _bottom = (f"**{held['model']} keeps the title** (held since {held['since'][:10]}). {_top[0]} is closer to the truth "
                       f"({_top[1]['skill']:+.1%} vs {_pick[1]['skill']:+.1%} skill) but not "
                       f"{config.CHAMPION_MARGIN:.0%} more, so the title does not move on what may be noise.")
        else:
            _since = f" (held since {held['since'][:10]})" if held and held["model"] == _pick[0] else ""
            _bottom = f"**{_pick[0]} is the assigned model**{_since}: the closest to the truth among the qualifying models."
        _hist = ["| When | New model | Previous |", "|---|---|---|"] + [
            f"| {r['changed_at'][:10]} | {r['model'] or '(none)'} | {r['previous_model'] or '(none)'} |" for r in history]
        per_stock = mo.vstack([
            mo.md(f"## {stock.selected_key}: every model's record (last {config.CHAMPION_STOCK_WINDOW_DAYS} days)"),
            mo.callout(mo.md(_bottom), kind="info"),
            mo.md("\n".join(_lines)),
            mo.md("Net per trade is in basis points of the stake (100 bps = 1%; on £10 that is 10p). "
                  "Rank is the order among the models in the pool the title is chosen from."),
            mo.md("**Recent changes of model**\n\n" + "\n".join(_hist)) if history else mo.md(""),
        ])
    per_stock
    return


@app.cell
def _(daily_rets, explore, go, hold, mo, np, problem, q, stats):
    # Is the leader's lead bigger than luck? Paired by issue day, resampled in blocks of the hold length.
    if problem or len(stats) < 2:
        luck = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        _top = sorted((m for m in stats if stats[m]["mean"] is not None), key=lambda m: -stats[m]["mean"])[:2]
        _a, _b = daily_rets.get(_top[0], {}), daily_rets.get(_top[1], {})
        _days = sorted(set(_a) & set(_b))
        _entries = []
        for _m in _top:
            _vals = np.array([v for _, v in sorted(daily_rets.get(_m, {}).items())]) * 1e4
            if len(_vals):
                _entries.append((_m, *explore.block_bootstrap_ci(_vals, block=_h)))
        if len(_days) >= 10:
            _diff = (np.array([_a[d] for d in _days]) - np.array([_b[d] for d in _days])) * 1e4
            _entries.append((f"{_top[0]} minus {_top[1]}", *explore.block_bootstrap_ci(_diff, block=_h)))
        _fig = go.Figure(go.Scatter(
            x=[e[1] for e in _entries], y=[e[0] for e in _entries], mode="markers", marker=dict(size=9),
            error_x=dict(type="data", symmetric=False, array=[e[3] - e[1] for e in _entries],
                         arrayminus=[e[1] - e[2] for e in _entries])))
        _fig.add_vline(x=0, line_color="grey")
        _fig.update_layout(xaxis_title="bps of stake per trade, after costs", height=100 + 50 * len(_entries),
                           margin=dict(l=180, r=10, t=10, b=40))
        _real = len(_entries) == 3 and _entries[2][2] > 0
        luck = mo.vstack([
            mo.md("## Is the lead bigger than luck?"),
            mo.md("*Chart: the top two models' average net gain per trade with a 95% block-bootstrap range, and "
                  "the gap between them on the days both traded.*"),
            mo.as_html(_fig),
            mo.callout(mo.md(
                f"**The gap's range is clear of zero:** {_top[0]} has beaten {_top[1]} on this stock by more than luck "
                "would explain, so far." if _real else
                f"**The gap's range includes zero:** {_top[0]} leads {_top[1]} on this stock, but by no more than luck "
                "could produce. The ranking is a best guess, not a finding. That is normal with a few hundred "
                "overlapping trades (see *Stocks: how long until we can tell?*)."), kind="info"),
        ])
    luck
    return


@app.cell
def _(BASELINES, config, hold, mo, problem, q):
    # The pooled winner: all stocks, the dashboard's champion() rule.
    if problem:
        pooled = mo.md("")
    else:
        _board = q.leaderboard(hold.value, config.CHAMPION_WINDOW_DAYS)
        _win = q.champion(hold.value)

        def _why(r):
            if r["model"] in BASELINES:
                return "baseline"
            if r["n_trades"] < config.MIN_SAMPLE:
                return f"too few trades ({r['n_trades']} of {config.MIN_SAMPLE} needed)"
            if r["mean_pnl"] is None or r["mean_pnl"] <= 0:
                return "loses money after costs"
            if r["mean_long"] is not None and r["mean_pnl"] <= r["mean_long"]:
                return "behind always-long"
            if r["mean_naive"] is not None and r["mean_pnl"] <= r["mean_naive"]:
                return "behind naive"
            return "qualifies"

        _lines = ["| Model | Trades | Net per trade | Always-long | Hit rate | Why |", "|---|---|---|---|---|---|"]
        for _r in _board:
            _mp = "n/a" if _r["mean_pnl"] is None else f"{_r['mean_pnl'] * 100:+.1f}p"
            _ml = "n/a" if _r["mean_long"] is None else f"{_r['mean_long'] * 100:+.1f}p"
            _hr = "n/a" if _r["hit_rate"] is None else f"{_r['hit_rate']:.0%}"
            _lines.append(f"| {_r['model']} | {_r['n_trades']} | {_mp} | {_ml} | {_hr} | {_why(_r)} |")
        if _win:
            _bottom = f"**Pooled winner: {_win['model']}**" + (
                f". Narrow lead over {_win['runner_up']} (under {config.CHAMPION_MARGIN:.0%}): it could change soon."
                if _win["narrow"] else ".")
        else:
            _bottom = ("**No pooled winner.** No real model clears every rule over all stocks, so a stock without its "
                       "own model gets no suggestion.")
        pooled = mo.vstack([
            mo.md(f"## The pooled winner, all stocks (last {config.CHAMPION_WINDOW_DAYS} days)"),
            mo.callout(mo.md(_bottom), kind="info"),
            mo.md("\n".join(_lines)) if _board else mo.md("No scored trades in the window."),
            mo.md(f"Money is pence per trade on the £{config.STAKE_GBP:.0f} stake, after costs. Always-long is buying the "
                  "same stocks over the same windows."),
        ])
    pooled
    return


if __name__ == "__main__":
    app.run()
