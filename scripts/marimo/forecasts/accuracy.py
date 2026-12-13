# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/forecasts/accuracy.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/forecasts/accuracy.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): scored daily forecasts and their evals.
# Writes nothing. The error test and the pinball loss come from forecaster/standing.py, the same functions
# the champion rule uses, so a number here means what it means there.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Accurate in which sense?",
    css_file="../_theme.css",
)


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
    from utils import notebook_ui as ui

    return BASELINES, config, db, go, headline, mo, np, pd, q, standing, ui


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
def _(config, q):
    problem, holds = None, []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        holds = q.horizons()
        if not holds:
            problem = "No scored daily forecasts yet. Run a backtest first."
    return holds, problem


@app.cell
def _(config, holds, mo, problem, q):
    # Built here, shown in the controls row below the page's answer.
    if problem:
        hold = window = None
    else:
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in holds},
                              value=q.horizon_label(holds[-1]), label="Hold")
        window = mo.ui.dropdown({"all stored history": 0, "the last 250 trading days": 250,
                                 f"the champion window ({config.CHAMPION_WINDOW_DAYS} days)":
                                     config.CHAMPION_WINDOW_DAYS},
                                value="all stored history", label="Scored over")
    return hold, window


@app.cell
def _(db, hold, pd, problem, q, window):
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
def _(BASELINES, frame, hold, metrics, problem, q):
    # All ten stocks together: the three senses side by side.
    pooled, best = {}, {}
    if not (problem or frame is None or frame.empty):
        pooled = metrics(frame, q.parse_horizon(hold.value)[1])
        best = {k: max((m for m in pooled if m not in BASELINES),
                       key=lambda m: (pooled[m][k] if pooled[m][k] is not None else -9), default=None)
                for k in ("err_skill", "pin_skill", "ic")}
    return best, pooled


@app.cell
def _(best, mo, pooled, problem, ui):
    # The page's own question: is "most accurate" one answer, or three?
    if problem or not pooled:
        answer = mo.md("")
    else:
        _picked = {m for m in best.values() if m}
        _rule = "one model winning all three senses"
        if not _picked:
            answer = ui.answer("unknown", "No real model could be scored on all three senses yet", _rule)
        elif len(_picked) == 1:
            answer = ui.answer("good", f"All three senses of accuracy crown the same model, "
                                      f"{best['err_skill']}, so the rule's choice of measure does not "
                                      f"change the answer", _rule)
        else:
            answer = ui.answer("warn", f"The three senses crown {len(_picked)} different models - closest "
                                      f"{best['err_skill']}, best band {best['pin_skill']}, best at ranking "
                                      f"{best['ic']} - so the rule's choice of measure is doing the picking",
                              _rule)
    answer
    return


@app.cell
def _(config, standing, ui):
    ui.about(
        f"""
        **The question.** OBJECTIVE.md asks for a champion that is "the most accurate forecast". This page
        asks what that sentence actually means, because it has at least three readings that need not agree.

        **The three senses, in one line each**

        - **Return error** - how close the median forecast is to the actual return, against carrying today's
          close forward. The thing the champion rule tests. Scored by mean absolute error, and the skill
          number is the share of the no-change error removed.
        - **Pinball loss** - how good the whole q10 / median / q90 forecast is, not just the middle. A model
          with an honest band beats one with a lucky median and a wild band.
        - **Ranking quality** - whether a bigger forecast really means a bigger move: the rank correlation
          between what was predicted and what happened. This is what matters if you are choosing which of
          today's stocks to act on, which is what a suggestion really does.

        **Why this matters to the champion rule.** The rule in `forecaster/standing.py` gates on **return
        error**: to qualify, a model must be closer than the no-change forecast, than a
        {standing.DRIFT_DAYS}-day constant-drift forecast and than seasonal_naive, with a one-sided
        Diebold-Mariano p of at most {config.CHAMPION_SKILL_P:g}. Pinball loss is shown on the dashboard
        beside it but is not a gate, and ranking quality is not measured anywhere. OBJECTIVE.md lists that
        choice as an open question with "return error, as today" as the working default. The honest way to
        answer it is to see whether it changes the answer: if the three senses crown the same model, the
        choice does not matter; if they disagree, the rule is choosing.

        **What you can decide from this page**

        - *The three senses agreeing, pooled and per stock:* leave the rule alone, the measure is not doing
          the work.
        - *Them disagreeing on most stocks:* the champion is partly an artefact of measuring error rather
          than the band or the ranking, and that open question needs a real answer.
        - *A flat or negative cloud on "closer against making money":* being accurate and being profitable
          are not the same requirement here, which is exactly why the objective asks for both.

        **What it does not tell you**

        - *That the leader on any of the three is real.* These are the same forecasts the models were chosen
          on; only `tools/stocks_placebo.py` says how many of these leaders luck alone would produce.
        - *That a better band means better trades.* Pinball loss rewards honest uncertainty, which mostly
          moves the no-trade line, not the direction.
        - *Anything about a model's calibration over time.* The band figure is one pooled number; the
          vintages notebook follows it by lead time, and the suggestion notebook does it for one model and
          stock.
        - *Profit after the suggestion rule.* Net here is every forecast scored as a trade, ignoring the
          direction threshold and the champion gates. The headline notebook answers the objective.
        """
    )
    return


@app.cell
def _(frame, hold, mo, problem, ui, window):
    if problem:
        head = ui.missing(problem)
    else:
        _counted = "" if frame is None or frame.empty else (
            f"{len(frame)} scored forecasts: {frame['model'].nunique()} models on "
            f"{frame['symbol'].nunique()} stocks, targets from {min(frame['target_ts'])[:10]} to "
            f"{max(frame['target_ts'])[:10]}.")
        head = mo.vstack([mo.hstack([hold, window], justify="start", gap=1), mo.md(_counted)], gap=0.4)
    head
    return


@app.cell
def _(BASELINES, best, go, mo, pooled, problem, q, hold, ui):
    # Conversion (c): the eight-column table became a scatter of the two skill senses against each other,
    # which is the notebook's actual question - do they crown the same model?
    if problem or not pooled:
        pooled_block = mo.md("")
    else:
        _real = [m for m in pooled if m not in BASELINES
                 and pooled[m]["err_skill"] is not None and pooled[m]["pin_skill"] is not None]
        _guard = ui.scatter_guard(len(_real), "models")
        if _guard is not None:
            _chart = _guard
        else:
            _x = [100 * pooled[m]["err_skill"] for m in _real]
            _y = [100 * pooled[m]["pin_skill"] for m in _real]
            _fig = go.Figure()
            _fig.add_hline(y=0, line_dash="dot", line_color=ui.AXIS)
            _fig.add_vline(x=0, line_dash="dot", line_color=ui.AXIS)
            # One series, labelled directly: a colour per model would exceed the three-slot all-pairs cap.
            _fig.add_trace(go.Scatter(
                x=_x, y=_y, mode="markers+text", showlegend=False, text=_real, textposition="top center",
                marker={"size": 12, "color": ui.PALETTE[0]},
                customdata=[(pooled[m]["ic"] if pooled[m]["ic"] is not None else float("nan"),
                             pooled[m]["n"]) for m in _real],
                hovertemplate="%{text}: error %{x:+.1f}%, band %{y:+.1f}%, "
                              "IC %{customdata[0]:+.3f}, %{customdata[1]} forecasts<extra></extra>"))
            _fig.update_layout(xaxis_title="return error skill against naive, %",
                               yaxis_title="pinball (whole band) skill against naive, %")
            _chart = ui.figure(_fig, height=420, legend=False)

        _lines = ["| Model | Forecasts | Return error skill | DM p | Pinball skill | Band holds | "
                  "Ranking (IC) | Net per forecast |", "|---|---|---|---|---|---|---|---|"]
        for _m in sorted(pooled, key=lambda m: -(pooled[m]["err_skill"] or -9)):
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

        _picked = {m for m in best.values() if m}
        pooled_block = ui.section(
            f"All stocks together, {q.horizon_label(hold.value)}",
            _chart,
            verdict=ui.badge("good" if len(_picked) == 1 else "warn" if _picked else "unknown",
                             (f"Closest on error: {best['err_skill']}. Best band: {best['pin_skill']}. "
                              f"Best at ranking: {best['ic']}.") if _picked
                             else "No real model could be scored on all three senses",
                             "the same model winning all three"),
            how_to_read=(
                "Each point is one model, placed by the two skill senses: how much of naive's **return "
                "error** it removes across the bottom, how much of naive's **pinball loss** - the whole q10 "
                "to q90 band, not just the middle - it removes up the side. Its ranking IC is on hover, "
                "since three axes will not fit. Baselines are left out of the chart and kept in the numbers "
                "for scale.\n\n"
                "Zero on either axis means no better than carrying today's close forward. Positive is "
                "better. The top-right quadrant is the only one where a model is more accurate in both "
                "senses at once."),
            good=("Models strung along a line from bottom-left to top-right, with the same model furthest "
                  "out on both axes. That means the two senses agree and the rule's choice of measure is "
                  "not deciding anything."),
            bad=("A model far right but low, and another high but left: one has a good median with a bad "
                 "band, the other the reverse. Then 'most accurate' is whichever axis the rule happens to "
                 "measure, and today it measures only the horizontal one."),
            unclear=("Everything clustered near the origin, which is the normal case. Skills of a percent or "
                     "two against naive are inside the noise of this much data, so the ordering can reverse "
                     "on another window - try the window control and watch whether the leader survives."),
            numbers=mo.md("\n".join(_lines)),
        )
    pooled_block
    return


@app.cell
def _(BASELINES, frame, go, hold, metrics, mo, problem, q, ui):
    # Per stock, because that is how a champion is assigned: would the title move with the metric?
    if problem or frame is None or frame.empty:
        stock_block = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        _per = {s: metrics(g, _h) for s, g in frame.groupby("symbol")}
        _champs = q.stock_champions(hold.value)
        _senses = ("err_skill", "pin_skill", "ic")
        _names = ["Return error", "Pinball (band)", "Ranking (IC)"]
        _stocks, _cells, _agree_flags = [], [], []
        _lines = ["| Stock | Best on return error | Best on pinball | Best at ranking | Agree? | "
                  "Assigned champion |", "|---|---|---|---|---|---|"]
        for _s in sorted(_per):
            _m = _per[_s]
            _real = [k for k in _m if k not in BASELINES]
            if not _real:
                continue

            def _top(key, models_=_real, got=_m):
                _ok = [k for k in models_ if got[k][key] is not None]
                return max(_ok, key=lambda k: got[k][key]) if _ok else None

            _picks = [_top(_k) for _k in _senses]
            _agree = len({p for p in _picks if p}) == 1
            _stocks.append(_s)
            _cells.append(_picks)
            _agree_flags.append(_agree)
            _champ = _champs.get(_s)
            _lines.append(f"| {_s} | {_picks[0] or '-'} | {_picks[1] or '-'} | {_picks[2] or '-'} | "
                          f"{'yes' if _agree else 'no'} | {_champ['model'] if _champ else 'none'} |")

        _same = sum(_agree_flags)
        _counted = len(_agree_flags)
        if not _counted:
            _grid = ui.missing("No stock has a real model scored on these senses yet.")
        else:
            # A grid of which model wins each sense, coloured by whether the row agrees with itself.
            _z = [[1.0 if _agree_flags[_i] else 0.0] * len(_senses) for _i in range(_counted)]
            _text = [[p or "-" for p in _cells[_i]] for _i in range(_counted)]
            _fig = go.Figure(go.Heatmap(
                z=_z, x=_names, y=_stocks, text=_text, texttemplate="%{text}",
                colorscale=[[0.0, "rgba(141,141,141,0.25)"], [1.0, "rgba(10,172,35,0.35)"]],
                showscale=False, xgap=2, ygap=2,
                hovertemplate="%{y}, %{x}: %{text}<extra></extra>"))
            _fig.update_layout(yaxis={"autorange": "reversed"})
            _grid = ui.figure(_fig, height=120 + 34 * _counted, legend=False)

        stock_block = ui.section(
            "Per stock: would the title move with the metric?",
            _grid,
            verdict=ui.badge("good" if _counted and _same == _counted else
                             "warn" if _counted else "unknown",
                             f"The three senses agree on {_same} of {_counted} stocks" if _counted
                             else "Nothing scored per stock yet",
                             "all three senses agreeing on every stock"),
            how_to_read=(
                "One row per stock, one column per sense of accuracy, and the cell names the model that wins "
                "that sense on that stock. A green row means all three picked the same model; a grey row "
                "means they did not.\n\n"
                "This is the per-stock version of the question, and it is the one that matters, because a "
                "champion is assigned per stock and hold - not pooled. The assigned champion is in the "
                "numbers below: it is often `none` even where a column here has a leader, because a champion "
                "also has to clear the significance, drift and seasonal gates and beat every model on "
                "profit."),
            good=("Green rows. Where the senses agree, 'the most accurate model' is a fact about the data "
                  "rather than about the rule, and the champion for that stock does not depend on an open "
                  "question."),
            bad=("Grey rows with a different model in every column. There 'most accurate' is whichever one "
                 "the rule happens to measure, and the champion is an artefact of that choice as much as of "
                 "the data."),
            unclear=("A row whose cells name models that are all within a hair of each other - the grid "
                     "shows the winner, not the margin. Open the numbers and check the pooled skills first: "
                     "a 'disagreement' between models separated by 0.1% is not a disagreement."),
            numbers=mo.md("\n".join(_lines)),
        )
    stock_block
    return


@app.cell
def _(BASELINES, frame, go, hold, metrics, mo, np, problem, q, ui):
    # Error against profit: the two halves of "most profitable and most accurate" only agree if this
    # cloud slopes upward.
    if problem or frame is None or frame.empty:
        scatter = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        _x, _y, _txt = [], [], []
        for _s, _g in frame.groupby("symbol"):
            for _m, _r in metrics(_g, _h).items():
                if _m in BASELINES or _r["err_skill"] is None:
                    continue
                _x.append(100 * _r["err_skill"])
                _y.append(100 * _r["net"])
                _txt.append(f"{_s} / {_m}")
        _guard = ui.scatter_guard(len(_x), "stock and model pairs")
        if _guard is not None:
            scatter = _guard
        else:
            _fig = go.Figure(go.Scatter(
                x=_x, y=_y, mode="markers", text=_txt, showlegend=False,
                marker={"size": 9, "color": ui.PALETTE[0], "opacity": 0.75},
                hovertemplate="%{text}<br>error skill %{x:.1f}%<br>net %{y:.3f}%<extra></extra>"))
            _fig.add_hline(y=0, line_dash="dot", line_color=ui.AXIS)
            _fig.add_vline(x=0, line_dash="dot", line_color=ui.AXIS)
            _fig.update_layout(xaxis_title="return error skill against naive, %",
                               yaxis_title="net P&L per forecast, % of stake")
            _r = float(np.corrcoef(_x, _y)[0, 1]) if len(_x) > 2 else float("nan")
            _both = sum(1 for a, b in zip(_x, _y) if a > 0 and b > 0)
            scatter = ui.section(
                "Being closer against making money",
                ui.figure(_fig, height=420, legend=False),
                verdict=ui.badge("good" if _r > 0.2 else "warn" if _r == _r else "unknown",
                                 f"Correlation {_r:+.2f} between being closer and making money; "
                                 f"{_both} of {len(_x)} pairs are positive on both",
                                 "a positive slope, if accuracy implied profit"),
                how_to_read=(
                    "One point per stock and model pair. Across the bottom: how much closer than naive the "
                    "forecast was. Up the side: what it made per forecast as a share of the stake. A "
                    "champion has to be top-right on both axes at once, which is the whole difficulty - "
                    "error is about the *size* of the move, profit is about its *sign*, and the two come "
                    "apart easily.\n\n"
                    "The quadrants matter more than the cloud: bottom-right is a model that forecasts the "
                    "magnitude well and still loses money, top-left is one that makes money while being no "
                    "closer than naive."),
                good=("A cloud that slopes up from bottom-left to top-right, with a decent crowd in the "
                      "top-right quadrant. That is accuracy and profit being the same requirement, which is "
                      "the case where the objective's 'and' is cheap to satisfy."),
                bad=("A flat or downward cloud. Then being more accurate is not how money is made here, and "
                     "a rule that gates on error alone is selecting on something other than profit."),
                unclear=("A cloud with no shape and points in all four quadrants, which is what a few "
                         "hundred forecasts across ten stocks usually looks like. The correlation figure is "
                         "one number over a very noisy scatter: read the sign, not the size."),
            )
    scatter
    return


@app.cell
def _(BASELINES, config, frame, go, hold, metrics, mo, problem, q, ui):
    # How many pairs would clear a gate built on each sense, at the same significance.
    if problem or frame is None or frame.empty:
        gates = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        _rows = [(s, m, r) for s, g in frame.groupby("symbol")
                 for m, r in metrics(g, _h).items() if m not in BASELINES]
        _counts = [
            ("return error better than naive",
             sum(1 for _s, _m, _r in _rows if _r["err_skill"] is not None and _r["err_skill"] > 0)),
            (f"...and DM p at most {config.CHAMPION_SKILL_P:g} (today's rule)",
             sum(1 for _s, _m, _r in _rows if _r["err_skill"] is not None and _r["err_skill"] > 0
                 and _r["err_p"] is not None and _r["err_p"] <= config.CHAMPION_SKILL_P)),
            ("pinball loss better than naive",
             sum(1 for _s, _m, _r in _rows if _r["pin_skill"] is not None and _r["pin_skill"] > 0)),
            ("positive ranking correlation",
             sum(1 for _s, _m, _r in _rows if _r["ic"] is not None and _r["ic"] > 0)),
        ]
        _total = len(_rows)
        _fig = go.Figure(go.Bar(
            x=[c for _, c in _counts], y=[n for n, _ in _counts], orientation="h", showlegend=False,
            marker_color=[ui.PALETTE[0] if "DM p" in n else ui.BASELINE for n, _ in _counts],
            text=[f"{c} of {_total}" for _, c in _counts], textposition="outside",
            hovertemplate="%{y}: %{x} of " + str(_total) + " pairs<extra></extra>"))
        _fig.update_layout(xaxis_title=f"stock and model pairs passing, of {_total}",
                           yaxis={"autorange": "reversed"})
        _lines = [f"| Gate on | Stock and model pairs passing (of {_total}) |", "|---|---|"]
        _lines += [f"| {n} | {c} |" for n, c in _counts]
        _loose = _counts[0][1]
        gates = ui.section(
            "What each gate would let through",
            ui.figure(_fig, height=260, legend=False),
            verdict=ui.badge("warn" if _total and _loose > _total / 2 else "good" if _total else "unknown",
                             f"A sign-only gate passes {_loose} of {_total} pairs; today's rule, with "
                             f"significance, passes {_counts[1][1]}",
                             "a gate that passes about 1 in 50 by luck"),
            how_to_read=(
                "Each bar is a candidate gate, and its length is how many stock-and-model pairs would clear "
                "it. The blue bar is the rule in force today. The point is not which gate is kindest - it is "
                "which gate asks for evidence.\n\n"
                "A gate that lets most pairs through is not a gate: with this many stocks and models, the "
                "sign-only rows are close to what luck alone would pass, which is what "
                "`tools/stocks_placebo.py` measures directly. Only the significance row asks for evidence "
                "rather than a sign."),
            good=("The significance bar much shorter than the sign-only bars, and short in absolute terms - "
                  "near the one-in-fifty the placebo run says luck would produce. A short gate is a working "
                  "gate."),
            bad=("Every bar about the same length. That means adding significance changed nothing, so the "
                 "gate is passing whatever the data hands it and the champion list is mostly luck."),
            unclear=("Small totals. With few pairs scored, the difference between 3 and 6 passing is one or "
                     "two stocks, and the placebo run - not this chart - is what says how many of those are "
                     "luck."),
            numbers=mo.md("\n".join(_lines)),
        )
    gates
    return


@app.cell
def _(frame, go, headline, hold, mo, np, problem, q, ui):
    # The ranking sense done properly: across the stocks on each day, which is the choice a suggestion makes.
    if problem or frame is None or frame.empty:
        cross = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        _rows = []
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
            _rows.append((_m, len(_arr), float(_arr.mean()),
                          float(_arr.mean() - headline.Z80 * _se), float(_arr.mean() + headline.Z80 * _se),
                          float((_arr > 0).mean())))
        if not _rows:
            cross = ui.missing("Not enough stocks forecast on the same day to rank them.")
        else:
            _rows.sort(key=lambda r: r[2])
            _fig = go.Figure()
            for _m, _n, _mean, _lo, _hi, _pos in _rows:
                _state = "good" if _lo > 0 else "bad" if _hi < 0 else "unknown"
                _fig.add_trace(go.Scatter(
                    x=[_mean], y=[_m], mode="markers", showlegend=False, name=_m,
                    marker={"size": 12, "color": ui.STATUS[_state]},
                    error_x={"type": "data", "symmetric": False, "array": [_hi - _mean],
                             "arrayminus": [_mean - _lo], "color": ui.STATUS[_state],
                             "thickness": 2, "width": 6},
                    hovertemplate=f"{_m}: IC %{{x:+.3f}}, {_n} days, {_pos:.0%} positive<extra></extra>"))
            _fig.add_vline(x=0, line_dash="dot", line_color=ui.AXIS)
            _fig.update_layout(xaxis_title="mean daily rank correlation (IC), 80% interval")
            _lines = ["| Model | Days | Mean daily IC | 80% interval (overlap aware) | Days positive |",
                      "|---|---|---|---|---|"]
            _lines += [f"| {_m} | {_n} | {_mean:+.3f} | {_lo:+.3f} to {_hi:+.3f} | {_pos:.0%} |"
                       for _m, _n, _mean, _lo, _hi, _pos in _rows]
            _clear = [r[0] for r in _rows if r[3] > 0]
            cross = ui.section(
                "Ranking the stocks on the day",
                ui.figure(_fig, height=100 + 40 * len(_rows), legend=False),
                verdict=ui.badge("good" if _clear else "unknown",
                                 f"{len(_clear)} of {len(_rows)} models rank the stocks better than "
                                 f"chance with an interval clear of zero"
                                 + (f": {', '.join(_clear)}" if _clear else ""),
                                 "an 80% interval above zero"),
                how_to_read=(
                    "Each evening the stocks are ranked by forecast and by what actually happened, and the "
                    "two rankings are correlated; the dot is the average of those daily numbers and the bar "
                    "is its 80% interval, Newey-West over the hold length because neighbouring days "
                    "overlap.\n\n"
                    "This is the sense that matches what a suggestion does, because every evening the real "
                    "question is which of the ten is worth acting on. An IC of 0 is noise; 0.05 is a real "
                    "signal in daily stock data, which is why the axis is narrow."),
                good=("A dot clear to the right of zero with its whole interval on that side. Even 0.03 "
                      "earns its keep if the interval holds, because it is applied across ten stocks every "
                      "day."),
                bad=("An interval wholly to the left of zero: the model ranks the stocks worse than chance, "
                     "so acting on its ordering is actively harmful."),
                unclear=("Intervals straddling zero, which is the usual picture. The 'days positive' column "
                         "in the numbers is a useful sanity check - a model near 50% there has no ranking "
                         "signal whatever its mean looks like."),
                numbers=mo.md("\n".join(_lines)),
            )
    cross
    return


@app.cell
def _(ui):
    ui.foot(
        """
        Read from `data/stocks.db`, read-only: scored daily forecasts and their `forecast_evals`. Nothing is
        written.

        The error test is **`scripts/stocks/forecaster/standing.py:error_skill`** and the band score is its
        `pinball`, the same functions the champion rule uses, so a number here means what it means there.
        The overlap-aware interval on the daily ranking correlation is `forecaster/headline.newey_west_se`
        with `Z80`, the same machinery as the headline measure.

        The ranking sense is computed here rather than read from anywhere, because nothing in the pipeline
        measures it: that is itself one of the findings. Pooled figures compare each model against `naive` on
        the same (stock, issue day) pairs, so a model is never credited for the days it happened to cover.
        """,
        terms=("skill", "pinball loss", "q10 to q90", "Newey-West", "champion", "bps", "walk-forward"),
        see_also=("models/ranking", "forecasts/suggestion", "forecasts/vintages"),
    )
    return


if __name__ == "__main__":
    app.run()
