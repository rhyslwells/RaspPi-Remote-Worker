# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/forecasts/accuracy.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/forecasts/accuracy.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): scored daily forecasts and their evals.
# Writes nothing. The error test and the pinball loss come from forecaster/standing.py, the same functions
# the champion rule uses, so a number here means what it means there.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import pandas as pd
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from stocks.forecaster import headline, standing
    from stocks.forecaster.models import BASELINES

    return BASELINES, config, db, go, headline, mo, np, pd, q, standing


@app.cell
def _(mo):
    mo.md("""
    # Stocks: accurate in which sense?

    A champion has to be the most profitable model **and** the most accurate one. "Most accurate" is not one
    thing: being closest on the size of the move, having an honest band around it, and ranking today's stocks
    in the right order are three different claims, and they do not have to pick the same model. This measures
    all three on the same forecasts and shows where they disagree. Read only.
    """)
    return


@app.cell
def _(config, mo, standing):
    mo.accordion({
        "Why this matters to the champion rule": mo.md(
            f"""
            The rule in `forecaster/standing.py` gates on **return error**: to qualify, a model must be closer
            than the no-change forecast, than a {standing.DRIFT_DAYS}-day constant-drift forecast and than
            seasonal_naive, with a one-sided Diebold-Mariano p of at most {config.CHAMPION_SKILL_P:g}.
            Pinball loss is shown on the dashboard beside it but is not a gate, and ranking quality is not
            measured anywhere.

            OBJECTIVE.md lists that choice as an open question with "return error, as today" as the working
            default. The honest way to answer it is to see whether it changes the answer: if the three senses
            crown the same model, the choice does not matter; if they disagree, the rule is choosing.
            """
        ),
        "The three senses, in one line each": mo.md(
            """
            - **Return error** - how close the median forecast is to the actual return, against carrying
              today's close forward. The thing the champion rule tests. Scored by mean absolute error, and
              the skill number is the share of the no-change error removed.
            - **Pinball loss** - how good the whole q10 / median / q90 forecast is, not just the middle. A
              model with an honest band beats one with a lucky median and a wild band.
            - **Ranking quality** - whether a bigger forecast really means a bigger move: the rank
              correlation between what was predicted and what happened. This is what matters if you are
              choosing which of today's stocks to act on, which is what a suggestion really does.
            """
        ),
    })
    return


@app.cell
def _(config, mo, q):
    problem, holds = None, []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        holds = q.horizons()
        if not holds:
            problem = "No scored daily forecasts yet. Run a backtest first."
    if problem:
        controls = mo.callout(mo.md(problem), kind="warn")
        hold = window = None
    else:
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in holds},
                              value=q.horizon_label(holds[-1]), label="Hold")
        window = mo.ui.dropdown({"all stored history": 0, "the last 250 trading days": 250,
                                 f"the champion window ({config.CHAMPION_WINDOW_DAYS} days)":
                                     config.CHAMPION_WINDOW_DAYS},
                                value="all stored history", label="Scored over")
        controls = mo.hstack([hold, window], justify="start")
    controls
    return hold, problem, window


@app.cell
def _(db, hold, mo, pd, problem, q, window):
    # Every scored daily forecast for this hold, with the numbers all three senses need.
    if problem:
        frame = None
    else:
        _h = q.parse_horizon(hold.value)[1]
        _conn = db.connect_ro()
        try:
            frame = pd.read_sql_query(
                "SELECT f.symbol, f.model, f.issued_at, f.target_ts, f.last_close, f.pred_close, f.q10, f.q90, "
                "e.actual_return, e.pred_return, e.abs_error, e.in_band, e.pnl_gbp / e.stake_gbp AS net "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND f.horizon_bars = ? AND e.status IN ('scored', 'no_trade') "
                "AND e.actual_return IS NOT NULL AND f.q10 IS NOT NULL "
                "ORDER BY f.target_ts, f.issued_at", _conn, params=(_h,))
        finally:
            _conn.close()
        if window.value:
            _days = sorted(frame["target_ts"].unique())[-window.value:]
            frame = frame[frame["target_ts"].isin(_days)]
        frame["day"] = frame["issued_at"].str.slice(0, 10)
    loaded = mo.md("") if problem or frame is None else mo.md(
        f"{len(frame)} scored forecasts: {frame['model'].nunique()} models on "
        f"{frame['symbol'].nunique()} stocks, targets from {min(frame['target_ts'])[:10]} to "
        f"{max(frame['target_ts'])[:10]}.")
    loaded
    return (frame,)


@app.cell
def _(np, standing):
    def metrics(frame, hold: int) -> dict:
        """The three senses of accuracy for every model in ``frame`` (one hold length, any set of stocks).

        ``err_skill``/``err_p``: the champion rule's own test, through ``standing.error_skill`` on the rows in
        target order, against naive's error on the same (stock, issue day). ``pin_skill``: the same share of
        error removed, but on the average pinball loss of q10, the median and q90 (``standing.pinball``), so
        the band counts. ``ic``: the rank correlation between predicted and actual return over the rows, the
        ranking sense. ``net``: mean P&L as a share of the stake, for comparison only.
        """
        base = frame[frame["model"] == "naive"].set_index(["symbol", "day"])
        out = {}
        for model, g in frame.groupby("model"):
            g = g.sort_values(["target_ts", "issued_at"])
            keyed = g.set_index(["symbol", "day"])
            shared = keyed.index.intersection(base.index)
            if not len(shared):
                continue
            mine = keyed.loc[shared].sort_values(["target_ts", "symbol"])
            theirs = base.loc[mine.index]
            diffs = (theirs["abs_error"] - mine["abs_error"]).tolist()
            skill, p = standing.error_skill(diffs, theirs["abs_error"].tolist(), hold)
            pin_mine = pinball_mean(mine, standing)
            pin_base = pinball_mean(theirs, standing)
            ranked = g[["pred_return", "actual_return"]].dropna()
            ic = (ranked["pred_return"].rank().corr(ranked["actual_return"].rank())
                  if len(ranked) > 2 and ranked["pred_return"].nunique() > 1 else np.nan)
            out[model] = {
                "n": len(mine), "err_skill": skill, "err_p": p,
                "pin_skill": (1 - pin_mine / pin_base) if pin_base else None,
                "pin_loss": pin_mine, "coverage": float(mine["in_band"].mean()),
                "ic": float(ic) if ic == ic else None, "net": float(g["net"].mean()),
            }
        return out

    def pinball_mean(rows, standing_mod) -> float:
        """Mean of the q10, median and q90 quantile losses over ``rows``, as ``standing.band_scores`` does."""
        c = rows["last_close"]
        a = rows["actual_return"]
        loss = 0.0
        for col, tau in (("q10", 0.1), ("pred_close", 0.5), ("q90", 0.9)):
            q = rows[col] / c - 1
            loss += np.mean([standing_mod.pinball(y, qq, tau) for y, qq in zip(a, q)])
        return float(loss / 3)

    return (metrics,)


@app.cell
def _(BASELINES, frame, hold, metrics, mo, problem, q):
    # All ten stocks together: the three senses side by side.
    if problem or frame is None or frame.empty:
        pooled = {}
        pooled_block = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        pooled = metrics(frame, _h)
        _order = sorted(pooled, key=lambda m: -(pooled[m]["err_skill"] or -9))
        _lines = ["| Model | Forecasts | Return error skill | DM p | Pinball skill | Band holds | "
                  "Ranking (IC) | Net per forecast |", "|---|---|---|---|---|---|---|---|"]
        for _m in _order:
            _r = pooled[_m]
            _tag = " *(baseline)*" if _m in BASELINES else ""
            _lines.append(
                f"| {_m}{_tag} | {_r['n']} | "
                + ("-" if _r["err_skill"] is None else f"{100 * _r['err_skill']:+.1f}%") + " | "
                + ("-" if _r["err_p"] is None else f"{_r['err_p']:.3f}") + " | "
                + ("-" if _r["pin_skill"] is None else f"{100 * _r['pin_skill']:+.1f}%") + " | "
                + f"{100 * _r['coverage']:.0f}% | "
                + ("-" if _r["ic"] is None else f"{_r['ic']:+.3f}") + " | "
                + f"{100 * _r['net']:+.3f}% |")
        _best = {k: max((m for m in pooled if m not in BASELINES),
                        key=lambda m: (pooled[m][k] if pooled[m][k] is not None else -9), default=None)
                 for k in ("err_skill", "pin_skill", "ic")}
        _agree = len({m for m in _best.values() if m}) or 0
        pooled_block = mo.vstack([
            mo.md(f"## All stocks together, {q.horizon_label(hold.value)}"),
            mo.md("\n".join(_lines)),
            mo.md("Skill is the share of naive's error removed, so positive beats carrying today's close "
                  "forward and 0 means no better. The DM p is the champion rule's own significance test on "
                  "the error column only. The band claims to hold 80%. IC is the rank correlation between "
                  "forecast and outcome: 0 is noise, and 0.05 is a real signal in daily stock data."),
            mo.callout(mo.md(
                "**No real model could be scored on all three senses here.**" if not _agree else
                "**Pooled, the three senses pick "
                + (f"the same model: {_best['err_skill']}.**" if _agree == 1 else
                   f"{_agree} different models:** closest on return error **{_best['err_skill']}**, best "
                   f"whole-distribution **{_best['pin_skill']}**, best at ranking **{_best['ic']}**.")
                + " Baselines are excluded from that comparison and shown in the table for scale."),
                kind="info" if _agree == 1 else "warn"),
        ])
    pooled_block
    return (pooled,)


@app.cell
def _(BASELINES, frame, hold, metrics, mo, problem, q):
    # Per stock, because that is how a champion is assigned: would the title move with the metric?
    if problem or frame is None or frame.empty:
        per_stock = {}
        stock_block = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        per_stock = {s: metrics(g, _h) for s, g in frame.groupby("symbol")}
        _lines = ["| Stock | Best on return error | Best on pinball | Best at ranking | Agree? | "
                  "Assigned champion |", "|---|---|---|---|---|---|"]
        _champs = q.stock_champions(hold.value)
        _same, _counted = 0, 0
        for _s in sorted(per_stock):
            _m = per_stock[_s]
            _real = [k for k in _m if k not in BASELINES]
            if not _real:
                continue

            def _top(key, models_=_real, got=_m):
                _ok = [k for k in models_ if got[k][key] is not None]
                return max(_ok, key=lambda k: got[k][key]) if _ok else None

            _picks = [_top("err_skill"), _top("pin_skill"), _top("ic")]
            _counted += 1
            _agree = len({p for p in _picks if p}) == 1
            _same += 1 if _agree else 0
            _champ = _champs.get(_s)
            _lines.append(f"| {_s} | {_picks[0] or '-'} | {_picks[1] or '-'} | {_picks[2] or '-'} | "
                          f"{'yes' if _agree else 'no'} | "
                          f"{_champ['model'] if _champ else 'none'} |")
        stock_block = mo.vstack([
            mo.md("## Per stock: would the title move with the metric?"),
            mo.md("\n".join(_lines)),
            mo.callout(mo.md(
                f"**The three senses agree on {_same} of {_counted} stocks** at this hold length. Where they "
                f"disagree, \"the most accurate model\" is whichever one the rule happens to measure, and the "
                f"champion is an artefact of that choice as much as of the data."), kind="warn"),
            mo.md("The assigned column is the champion actually in the `champions` table, which also has to "
                  "clear the significance, drift and seasonal gates and beat every model on profit, so it is "
                  "often `none` even where a column here has a leader."),
        ])
    stock_block
    return (per_stock,)


@app.cell
def _(BASELINES, go, mo, np, per_stock, problem):
    # Error against profit, one point per stock and model: the two halves of "most profitable and most
    # accurate" only agree if this cloud slopes upward.
    if problem or not per_stock:
        scatter = mo.md("")
    else:
        _x, _y, _txt = [], [], []
        for _s, _models in per_stock.items():
            for _m, _r in _models.items():
                if _m in BASELINES or _r["err_skill"] is None:
                    continue
                _x.append(100 * _r["err_skill"])
                _y.append(100 * _r["net"])
                _txt.append(f"{_s} / {_m}")
        if len(_x) < 3:
            scatter = mo.md("")
        else:
            _fig = go.Figure(go.Scatter(x=_x, y=_y, mode="markers", text=_txt,
                                        hovertemplate="%{text}<br>error skill %{x:.1f}%<br>net %{y:.3f}%"))
            _fig.add_hline(y=0, line_dash="dot")
            _fig.add_vline(x=0, line_dash="dot")
            _fig.update_layout(height=420, margin={"t": 20},
                               xaxis_title="return error skill against naive, %",
                               yaxis_title="net P&L per forecast, % of stake")
            _r = float(np.corrcoef(_x, _y)[0, 1])
            _both = sum(1 for a, b in zip(_x, _y) if a > 0 and b > 0)
            scatter = mo.vstack([
                mo.md("## Being closer against making money"), _fig,
                mo.md(f"One point per stock and model ({len(_x)} of them). The correlation between the two is "
                      f"**{_r:+.2f}**, and {_both} of {len(_x)} pairs are positive on both. A champion has to "
                      f"be top-right on both axes at once, which is why "
                      f"{'few' if _both < len(_x) / 3 else 'some'} pairs qualify: error is about the size of "
                      f"the move, profit is about its sign, and the two come apart easily."),
            ])
    scatter
    return


@app.cell
def _(BASELINES, config, mo, per_stock, problem):
    # How many pairs would clear a gate built on each sense, at the same significance.
    if problem or not per_stock:
        gates = mo.md("")
    else:
        _rows = [(s, m, r) for s, ms in per_stock.items() for m, r in ms.items() if m not in BASELINES]
        _err = [1 for _s, _m, _r in _rows
                if _r["err_skill"] is not None and _r["err_skill"] > 0
                and _r["err_p"] is not None and _r["err_p"] <= config.CHAMPION_SKILL_P]
        _err_loose = [1 for _s, _m, _r in _rows if _r["err_skill"] is not None and _r["err_skill"] > 0]
        _pin = [1 for _s, _m, _r in _rows if _r["pin_skill"] is not None and _r["pin_skill"] > 0]
        _ic = [1 for _s, _m, _r in _rows if _r["ic"] is not None and _r["ic"] > 0]
        gates = mo.vstack([
            mo.md("## What each gate would let through"),
            mo.md(f"| Gate on | Stock and model pairs passing (of {len(_rows)}) |\n|---|---|\n"
                  f"| return error better than naive | {len(_err_loose)} |\n"
                  f"| return error better than naive, DM p at most {config.CHAMPION_SKILL_P:g} "
                  f"(today's rule) | {len(_err)} |\n"
                  f"| pinball loss better than naive | {len(_pin)} |\n"
                  f"| positive ranking correlation | {len(_ic)} |"),
            mo.md("A gate that lets most pairs through is not a gate: with this many stocks and models, the "
                  "looser rows are close to what luck alone would pass, which is what "
                  "`tools/stocks_placebo.py` measures directly. The significance row is the only one here "
                  "that asks for evidence rather than a sign."),
        ])
    gates
    return


@app.cell
def _(frame, headline, hold, mo, np, problem, q):
    # The ranking sense done properly: across the stocks on each day, which is the choice a suggestion makes.
    if problem or frame is None or frame.empty:
        cross = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        _lines = ["| Model | Days | Mean daily IC | 80% interval (overlap aware) | Days positive |",
                  "|---|---|---|---|---|"]
        for _m, _g in frame.groupby("model"):
            _ics = []
            for _d, _day in _g.groupby("day"):
                _r = _day[["pred_return", "actual_return"]].dropna()
                if len(_r) >= 4 and _r["pred_return"].nunique() > 1 and _r["actual_return"].nunique() > 1:
                    _c = _r["pred_return"].rank().corr(_r["actual_return"].rank())
                    if _c == _c:
                        _ics.append(_c)
            if len(_ics) < 10:
                continue
            _arr = np.array(_ics)
            _se = headline.newey_west_se(_arr, _h)
            _lo = _arr.mean() - headline.Z80 * _se
            _hi = _arr.mean() + headline.Z80 * _se
            _lines.append(f"| {_m} | {len(_arr)} | {_arr.mean():+.3f} | {_lo:+.3f} to {_hi:+.3f} | "
                          f"{(_arr > 0).mean():.0%} |")
        cross = mo.vstack([
            mo.md("## Ranking the stocks on the day"),
            mo.md("\n".join(_lines)) if len(_lines) > 2 else
            mo.md("Not enough stocks forecast on the same day to rank them."),
            mo.md("Each day the stocks are ranked by forecast and by what happened, and the two rankings are "
                  "correlated; the table averages those daily numbers. This is the sense that matches what a "
                  "suggestion does, because every evening the question is which of the ten is worth acting "
                  "on. The interval is Newey-West over the hold length, as the headline measure uses, because "
                  "neighbouring days overlap."),
        ])
    cross
    return


@app.cell
def _(mo):
    mo.md("""
    ## What to take from this

    **It tells you**

    - Whether "most accurate" is one answer or three at this hold length, per stock as well as pooled.
    - How much a champion depends on which sense the rule measures, which is an open question in OBJECTIVE.md
      and answerable with the agreement count above rather than with an opinion.
    - Whether closer forecasts are the same thing as more profitable ones here (the scatter), and how many
      stock and model pairs each candidate gate would let through.

    **It does not tell you**

    - *That the leader on any of the three is real.* These are the same forecasts the models were chosen on;
      only `tools/stocks_placebo.py` says how many of these leaders luck alone would produce.
    - *That a better band means better trades.* Pinball loss rewards honest uncertainty, which mostly moves
      the no-trade line, not the direction.
    - *Anything about a model's calibration over time.* The band column is one pooled number; the vintages
      notebook follows it by lead time, and the suggestion notebook does it for one model and stock.
    - *Profit after the suggestion rule.* Net here is every forecast scored as a trade, ignoring the direction
      threshold and the champion gates. The headline notebook is the one that answers the objective.
    """)
    return


if __name__ == "__main__":
    app.run()
