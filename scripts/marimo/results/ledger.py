# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/results/ledger.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/results/ledger.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): the paper_trades ledger
# (schema v6) and the forecasts it points at.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Ledger: the live record",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks import explore
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from utils import notebook_ui as ui

    return config, db, explore, go, mo, np, q, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: what the ledger tells you

    The ledger is the live record: every forecast a nightly run made, written down the moment it
    was made, and marked when it was the suggestion. This shows what it holds so far, how its live
    numbers compare with the backtest, and what it can and cannot tell you yet. Read only.
    """)
    return


@app.cell
def _(config, db, q):
    problem = None
    daily, live, back = [], [], []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            daily = q.horizons()
            # Every scored daily forecast, split into live (in the ledger) and backtest (not in it).
            _rows = [dict(r) for r in _conn.execute(
                "SELECT f.model, f.horizon_bars AS h, substr(f.issued_at, 1, 10) AS day, e.status, "
                "e.pnl_gbp / e.stake_gbp AS ret, e.baseline_long_pnl_gbp / e.stake_gbp AS long_ret, "
                "p.forecast_id IS NOT NULL AS live, coalesce(p.assigned, 0) AS assigned, p.recorded_at "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "LEFT JOIN paper_trades p ON p.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade')")]
            live = [r for r in _rows if r["live"]]
            back = [r for r in _rows if not r["live"]]
        except Exception as exc:
            problem = ("No ledger in this database yet (it arrives with schema v6 on the first nightly run)."
                       if "paper_trades" in str(exc) else f"Could not read the database: {exc}")
        finally:
            _conn.close()
        if problem is None and not daily:
            problem = "No daily forecasts yet."
    return back, daily, live, problem


@app.cell
def _(daily, mo, problem, q):
    # Built here, shown in the controls row below the page's answer.
    hold = None if problem else mo.ui.dropdown({q.horizon_label(k): k for k in daily},
                                              value=q.horizon_label(daily[0]), label="Hold")
    return (hold,)


@app.cell
def _(config, hold, live, mo, problem, q, ui):
    # The page's own question: is there enough live evidence to believe anything yet?
    if problem:
        answer = mo.md("")
    else:
        _h = q.parse_horizon(hold.value)[1]
        _assigned = [r for r in live if r["h"] == _h and r["assigned"] and r["status"] == "scored"]
        _days = len({r["day"] for r in _assigned})
        _independent = _days // max(_h, 1)
        _need = config.HEADLINE_MIN_TRADES
        _rule = f"{_need} independent trades, from OBJECTIVE.md"
        if not _assigned:
            answer = ui.answer("unknown", "No suggestion has been scored live yet: everything on the dashboard "
                                          "is still a backtest", _rule)
        elif _independent >= _need:
            answer = ui.answer("good", f"{len(_assigned)} scored suggestions over {_days} issue days, about "
                                       f"{_independent} independent - enough to start believing", _rule)
        else:
            answer = ui.answer("warn", f"Only {len(_assigned)} scored suggestions over {_days} issue days, about "
                                       f"{_independent} independent - far too few to conclude anything", _rule)
    answer
    return


@app.cell
def _(ui):
    ui.about(
        """
        **The question.** The dashboard's numbers mostly come from a backtest. This page asks the harder
        question: of the forecasts that were written down *before* anyone knew the answer, how have they done?

        **Why a ledger at all.** A backtest re-issues forecasts for past days. Even with no look-ahead, it is
        re-run whenever a model changes, and the model that "won" was chosen by looking at those same backtest
        numbers. The ledger cannot be re-run: a row exists only because a live run recorded it before the
        outcome was known. A rebuild (`forecast.py backtest --rebuild`) deletes backtest rows but keeps every
        forecast in the ledger. That makes the ledger the only fully out-of-sample test of the suggestions,
        and the one to believe when it disagrees with the backtest.

        **What you can decide from this page**

        - *Live figures near the backtest figures:* the backtest is not badly flattered, and its ranking can
          be trusted a little further.
        - *Live well below backtest, on the model that was picked:* the backtest was flattered by the picking
          itself, and the champion rule needs to be harder, not the models better.
        - *Too few scored trades to tell:* the only honest answer for a while. Nothing here is evidence until
          the independent count climbs.

        **What it does not tell you**

        - *That a model has an edge*, until there are hundreds of scored trades. A good first month is mostly
          luck.
        - *What a real trade would have made.* Every trade opens exactly at the close the forecast was made
          from and closes exactly at the target close. Real orders fill later, at a spread, and the £10 stake
          and 10 bps cost are assumptions. Overnight gaps, missed fills and currency moves (the stake is in
          pounds, the stock is not) are not modelled.
        - *How the strategy does overall.* Trades overlap in time and stocks move together, so the P&L column
          is not a portfolio return and cannot be summed into one.
        - *Anything about stocks outside the watchlist,* which was itself picked by hand, after the fact.
        - *Days the Pi was off.* A catch-up run fills in the missed nights' forecasts, but only the forecasts
          from the newest close go in the ledger: the filled-in ones were made after the fact, so they count
          as backtest rows.
        """
    )
    return


@app.cell
def _(hold, mo, problem, ui):
    ui.missing(problem) if problem else mo.hstack([hold], justify="start")
    return


@app.cell
def _(config, go, hold, mo, problem, q, ui):
    # What is in the ledger for this hold length. The per-model table is one measure across a category,
    # so it is drawn; the suggestions themselves are individual records, so they stay a table.
    if problem:
        summary = mo.md("")
    else:
        _by = q.ledger_by_model(hold.value)
        _sugg = q.ledger_suggestions(hold.value, limit=20)
        if not _by:
            summary = ui.missing(
                "**The ledger is empty for this hold.** It fills from the first nightly run after the ledger "
                "was installed (version 0.22). Until then every number on the dashboard is a backtest.")
        else:
            _first = min(r["first_at"] for r in _by)
            _rows = [r for r in _by if r["mean_ret"] is not None]
            if _rows:
                _rows = sorted(_rows, key=lambda r: r["mean_ret"])
                _fig = go.Figure(go.Scatter(
                    x=[r["mean_ret"] * 1e4 for r in _rows], y=[r["model"] for r in _rows],
                    mode="markers", showlegend=False,
                    marker={"size": 12, "color": ui.PALETTE[0]},
                    customdata=[(r["trades"] or 0, r["scored"] or 0) for r in _rows],
                    hovertemplate="%{y}: %{x:+.1f} bps a trade, %{customdata[0]} trades"
                                  "<extra></extra>"))
                _fig.add_vline(x=0, line_dash="dot", line_color=ui.AXIS)
                _fig.update_layout(xaxis_title="live net per trade (bps), after costs")
                _chart = ui.figure(_fig, height=90 + 38 * len(_rows), legend=False)
            else:
                _chart = ui.missing("Nothing in the ledger has been scored yet for this hold, so there is "
                                    "nothing to draw: the trades are still open.")

            _lines = ["| Model | Recorded | Trades | Scored | Hit rate | Net per trade | Total (£) | "
                      "Always-long (£) |", "|---|---|---|---|---|---|---|---|"]
            for _r in _by:
                _hit = "n/a" if _r["hit"] is None else f"{_r['hit']:.0%}"
                _ret = "n/a" if _r["mean_ret"] is None else ui.bps(_r["mean_ret"] * 1e4)
                _lines.append(f"| {_r['model']} | {_r['recorded']} | {_r['trades'] or 0} | {_r['scored'] or 0} | "
                              f"{_hit} | {_ret} | {ui.gbp(_r['total_pnl'])} | {ui.gbp(_r['long_pnl'])} |")

            _table = mo.ui.table(
                [{"Recorded": _r["recorded_at"][:10], "Stock": _r["symbol"], "Model": _r["model"],
                  "Call": _r["direction"],
                  "Outcome": ("pending" if _r["status"] is None else
                              f"{_r['actual_return']:+.2%}" if _r["actual_return"] is not None else _r["status"]),
                  "P&L (£)": "" if _r["pnl_gbp"] is None else f"{_r['pnl_gbp']:+.2f}"} for _r in _sugg],
                selection=None, pagination=True, page_size=10,
            ) if _sugg else mo.md("No suggestions recorded yet (no stock had an assigned model).")

            summary = ui.section(
                f"In the ledger: {q.horizon_label(hold.value)}, since {_first[:10]}",
                mo.vstack([_chart,
                           mo.md("**The suggestions themselves** (the assigned model's trades, newest first)"),
                           _table], gap=0.4),
                how_to_read=(
                    f"One row per model: what it has actually earned per trade on live, out-of-sample days, "
                    f"after the {config.COST_BPS:g} bps cost, at the £{config.STAKE_GBP:.0f} stake. Every "
                    f"model's forecast is recorded, not just the suggestion, so they can be compared on the "
                    f"same live days rather than on whichever days each one happened to trade.\n\n"
                    "The dotted line is zero: to its right the model made money live, to its left it lost. "
                    "The table below it lists the suggestions themselves - the assigned model's own calls - "
                    "and is sortable, because those are individual records rather than a measure."),
                good=("The models clustered to the right of zero, and the assigned model among the better "
                      "ones. What matters more than the size is that the ordering roughly matches the "
                      "backtest's: that is what the next section checks."),
                bad=("The assigned model to the left of zero while others sit to the right. That is the "
                     "champion rule picking badly on live days, which is a rule problem rather than a model "
                     "problem."),
                unclear=("Any ordering at all, this early. With a few dozen trades the gaps between models "
                         "are far inside the noise, and a model's position here can flip on one bad week. "
                         "Read it as 'nothing is obviously broken', not as a ranking."),
                numbers=mo.md("\n".join(_lines)),
            )
    summary
    return


@app.cell
def _(back, explore, go, hold, live, mo, np, problem, q, ui):
    # Conversion (d): live against backtest, per model, as a scatter with a 45 degree line. The gap from
    # that line is the honest measure of how much the backtest flatters.
    if problem:
        gap = mo.md("")
    elif not live:
        gap = ui.missing("**No live forecast has been scored yet.** The first ones mature a hold length after "
                         "the first nightly run; until then there is nothing to compare with the backtest.")
    else:
        _h = q.parse_horizon(hold.value)[1]

        def _ci(rows):
            _days = {}
            for r in rows:
                _days.setdefault(r["day"], []).append(r["ret"] * 1e4)
            _series = np.array([np.mean(v) for _, v in sorted(_days.items())])
            return explore.block_bootstrap_ci(_series, block=_h) if len(_series) >= 5 else None

        _points, _lines = [], [
            "| Model | Backtest trades | Backtest net (bps) | Live trades | Live net (bps), 95% range |",
            "|---|---|---|---|---|"]
        for _m in sorted({r["model"] for r in live if r["h"] == _h}):
            _b = [r for r in back if r["model"] == _m and r["h"] == _h and r["status"] == "scored"]
            _l = [r for r in live if r["model"] == _m and r["h"] == _h and r["status"] == "scored"]
            _bm = float(np.mean([r["ret"] for r in _b]) * 1e4) if _b else None
            _lm = float(np.mean([r["ret"] for r in _l]) * 1e4) if _l else None
            _ci_l = _ci(_l)
            if _bm is not None and _lm is not None:
                _points.append((_m, _bm, _lm, _ci_l))
            _lines.append(f"| {_m} | {len(_b)} | {ui.bps(_bm)} | {len(_l)} | "
                          + ("n/a" if _lm is None else ui.bps(_lm) if _ci_l is None
                             else f"{_ci_l[0]:+.1f} ({_ci_l[1]:+.1f} to {_ci_l[2]:+.1f})") + " |")

        _guard = ui.scatter_guard(len(_points), "models")
        if _guard is not None:
            _chart = _guard
        else:
            _xs = [p[1] for p in _points]
            _ys = [p[2] for p in _points]
            _lo = min(_xs + _ys + [0.0])
            _hi = max(_xs + _ys + [0.0])
            _pad = 0.1 * (_hi - _lo) if _hi > _lo else 1.0
            _fig = go.Figure()
            # One series, labelled directly: a colour per model would exceed the three-slot all-pairs cap.
            _fig.add_trace(go.Scatter(
                x=[_lo - _pad, _hi + _pad], y=[_lo - _pad, _hi + _pad], mode="lines", showlegend=False,
                line={"color": ui.AXIS, "dash": "dot", "width": 1},
                hovertemplate="live matches backtest<extra></extra>"))
            _fig.add_trace(go.Scatter(
                x=_xs, y=_ys, mode="markers+text", showlegend=False,
                text=[p[0] for p in _points], textposition="top center",
                marker={"size": 12, "color": ui.PALETTE[0]},
                error_y=None if any(p[3] is None for p in _points) else {
                    "type": "data", "symmetric": False,
                    "array": [p[3][2] - p[2] for p in _points],
                    "arrayminus": [p[2] - p[3][1] for p in _points],
                    "color": ui.PALETTE[0], "thickness": 1, "width": 4},
                hovertemplate="%{text}: backtest %{x:+.1f}, live %{y:+.1f} bps<extra></extra>"))
            _fig.update_layout(xaxis_title="backtest net per trade (bps)",
                               yaxis_title="live net per trade (bps)")
            _chart = ui.figure(_fig, height=400, legend=False)

        _assigned = [r for r in live if r["h"] == _h and r["assigned"] and r["status"] == "scored"]
        _days = len({r["day"] for r in _assigned})
        _below = [p[0] for p in _points if p[2] < p[1]]
        gap = ui.section(
            "Live against backtest",
            _chart,
            verdict=ui.badge(
                "unknown" if not _points else "warn" if len(_below) > len(_points) / 2 else "good",
                f"{len(_below)} of {len(_points)} models did worse live than in the backtest"
                if _points else "Nothing scored both live and in the backtest yet",
                "the 45 degree line, where live matches backtest"),
            how_to_read=(
                "One point per model: where the backtest said it would land across the bottom, where it "
                "actually landed live up the side. The dotted diagonal is the two agreeing. A point **below** "
                "the line did worse live than the backtest promised; **above** it, better. The whiskers are a "
                "95% block bootstrap on the live figure, in blocks of the hold length.\n\n"
                f"Scored suggestions so far: **{len(_assigned)}**, on {_days} issue day(s). At {_h}-day holds, "
                f"neighbouring trades share {_h - 1} day(s) of price, so that is roughly "
                f"{max(_days // max(_h, 1), 0)} independent outcomes per stock."),
            good=("Points scattered close to the diagonal, with no systematic lean below it. That means the "
                  "backtest is a fair guide to live behaviour and its ranking can be trusted a bit further."),
            bad=("Every point sitting well below the line, the assigned model worst of all. That is the "
                 "signature of a backtest flattered by the choice of model: the picking, not the models, is "
                 "what needs tightening."),
            unclear=("Wide whiskers, which is the normal state for months. A few weeks of live trades pins "
                     "down almost nothing, so a point far off the line is more likely a small sample than a "
                     "real gap. Watch the whiskers shrink before reading the positions."),
            numbers=mo.md("\n".join(_lines)),
        )
    gap
    return


@app.cell
def _(ui):
    ui.foot(
        """
        Read from `data/stocks.db`, read-only: the `paper_trades` ledger (schema v6), the `forecasts` it
        points at and their `forecast_evals` scores. Nothing is written.

        The per-model and per-suggestion figures come from the dashboard's own
        `scripts/stocks/dashboard/queries.py` (`ledger_by_model`, `ledger_suggestions`), so this page cannot
        disagree with the Ledger page. The live confidence range is
        `scripts/stocks/explore.py:block_bootstrap_ci`, in blocks of the hold length, which is what stops
        overlapping trades being counted as independent evidence.

        A forecast counts as **live** only if a row in `paper_trades` points at it, which a nightly run
        writes before the outcome is known. Everything else is a backtest row, including the forecasts a
        catch-up run fills in for nights the Pi was off.
        """,
        terms=("bps", "block bootstrap", "independent trades", "hit rate", "no-trade", "champion"),
        see_also=("results/headline", "results/what_if", "models/leaderboard"),
    )
    return


if __name__ == "__main__":
    app.run()
