# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/ranking.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/ranking.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path). Uses the same functions that
# pick the models (scripts/stocks/forecaster/standing.py and the dashboard's champion()), so a
# number here means what it means there. Writes nothing.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Why this model",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys
    from datetime import datetime, timedelta, timezone

    import marimo as mo
    import numpy as np
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks import explore
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from stocks.forecaster import standing
    from stocks.forecaster.models import BASELINES
    from utils import notebook_ui as ui

    return (BASELINES, config, datetime, db, explore, go, mo, np, q, standing,
            timedelta, timezone, ui)


@app.cell
def _(mo):
    mo.md("""
    # Stocks: why this model

    Every stock is traded by the one model assigned to it, and that assignment is made by a rule rather
    than by picking the best-looking number. This page shows the rule working: every model's record on
    the stock, which test each one passes or fails, whether the sitting model kept its title on the
    stickiness margin, and - the question that matters most - whether the leader's lead is bigger than
    luck. Read only.
    """)
    return


@app.cell
def _(config, q):
    problem, stocks, daily = None, [], []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        try:
            stocks = q.symbols()
            daily = q.horizons()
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
        stock = mo.ui.dropdown({s["ticker"]: s["yahoo"] for s in stocks},
                               value=stocks[0]["ticker"], label="Stock")
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in daily},
                              value=q.horizon_label(daily[0]), label="Hold")
        controls = mo.hstack([stock, hold], justify="start", wrap=True)
    controls
    return hold, stock


@app.cell
def _(config, datetime, db, hold, problem, q, standing, stock, timedelta, timezone):
    # The per-stock numbers exactly as standing.assign() sees them, plus the holder and its history.
    stats, held, history, daily_rets = {}, None, [], {}
    if not problem:
        _h = q.parse_horizon(hold.value)[1]
        _since = (datetime.now(timezone.utc)
                  - timedelta(days=config.CHAMPION_STOCK_WINDOW_DAYS)).strftime(standing.FMT)
        _conn = db.connect_ro()
        try:
            stats = standing.model_stats(_conn, _since).get((stock.value, _h), {})
            try:
                _row = _conn.execute(
                    "SELECT * FROM champions WHERE symbol=? AND bar_size='1d' AND horizon_bars=?",
                    (stock.value, _h)).fetchone()
                held = dict(_row) if _row else None
                history = [dict(r) for r in _conn.execute(
                    "SELECT changed_at, model, previous_model FROM champion_history "
                    "WHERE symbol=? AND bar_size='1d' AND horizon_bars=? "
                    "ORDER BY changed_at DESC LIMIT 10", (stock.value, _h))]
            except Exception:  # database from before the champions tables (schema v4)
                pass
            # Per-day net return per trade for each model, for the luck check below.
            for _r in _conn.execute(
                "SELECT f.model, substr(f.issued_at, 1, 10) AS day, e.pnl_gbp / e.stake_gbp AS ret "
                "FROM forecast_evals e JOIN forecasts f ON f.id = e.forecast_id "
                "WHERE f.symbol=? AND f.bar_size='1d' AND f.horizon_bars=? AND e.status='scored' "
                "AND f.target_ts >= ? ORDER BY f.issued_at", (stock.value, _h, _since)):
                daily_rets.setdefault(_r["model"], {})[_r["day"]] = _r["ret"]
        finally:
            _conn.close()
    return daily_rets, held, history, stats


@app.cell
def _(config, daily, held, hold, mo, problem, q, standing, stats, stock, stocks, ui):
    # The page's own question: does this stock have a model, and is the field covered at all?
    if problem:
        answer = mo.md("")
    else:
        _rule = (f"a model that beats naive on error with p at most {config.CHAMPION_SKILL_P:g} "
                 f"and clears the profit gate")
        # Assigned at THIS hold, out of every stock tracked - not out of the rows that happen to
        # exist, which would read "2 of 2" and say nothing.
        _here = [sym for sym, row in q.stock_champions(hold.value).items()
                 if row and row.get("model")]
        _ranked = standing.qualifying(stats) if stats else []
        _mine = standing.choose(_ranked, held["model"] if held else None) if _ranked else None
        if _here:
            _cover = (f"Across the field {len(_here)} of {len(stocks)} stocks have a model of their "
                      f"own at this hold")
        else:
            # An empty hold is not an empty system: say where the assignments actually are.
            _other = sum(1 for _k in daily if _k != hold.value
                         for _s, _r in q.stock_champions(_k).items() if _r and _r.get("model"))
            _cover = ("No stock has a model of its own at this hold"
                      + (f", though {_other} assignment(s) stand at other hold lengths"
                         if _other else " and none at any other hold either"))
        if not stats:
            answer = ui.answer("unknown", f"Nothing is scored for {stock.selected_key} at this hold "
                                          f"yet, so no model can be judged. {_cover}", _rule)
        elif _mine is None:
            answer = ui.answer("bad", f"No model qualifies for {stock.selected_key}: every one either "
                                      f"fails the error test or loses money after costs, so the "
                                      f"suggestion falls back to naive. {_cover}", _rule)
        else:
            answer = ui.answer("good", f"{stock.selected_key} is traded by {_mine[0]}, which beat naive "
                                       f"on error and cleared the profit gate against "
                                       f"{len(_ranked) - 1} other qualifying model(s). {_cover}", _rule)
    answer
    return


@app.cell
def _(config, ui):
    ui.about(
        f"""
        **The question.** Each stock is traded by one model, and this page is the audit of that choice:
        not "which model looks best" but "which model the rule picked, and why the others were refused".

        **The decision it informs.** Whether to believe today's suggestion for this stock. A model that
        holds its title on a lead no bigger than luck is a coin-flip wearing a crown, and the chart
        below is the only place that shows it.

        **The rules, in full.** Per stock, refreshed after every forecaster run, from scored trades
        whose target day fell in the last {config.CHAMPION_STOCK_WINDOW_DAYS} days:

        1. Baselines (naive, seasonal_naive) never hold the title. They are the bar to beat.
        2. **Error test:** its forecasts land closer to the real return than naive's (skill above 0),
           and a Diebold-Mariano test says that is real (p at most {config.CHAMPION_SKILL_P:g}).
           Models are ranked by skill = 1 - model error / naive error.
        3. **Profit gate:** at least {config.CHAMPION_STOCK_MIN_SAMPLE} scored trades on that stock, a
           positive average after costs ({config.COST_BPS:.0f} bps a trade), and ahead of always-long
           (simply buying) and of naive on the same stock. If no model clears it, naive is suggested -
           a labelled fallback, never the least bad model.
        4. **Stickiness:** the sitting model keeps the title unless a challenger beats its skill by
           {config.CHAMPION_MARGIN:.0%}. Ranking runs nightly, so this stops the title flipping on noise.

        **The pooled winner** is the fallback for a stock with no model of its own: all stocks together,
        last {config.CHAMPION_WINDOW_DAYS} days, at least {config.MIN_SAMPLE} trades, positive and ahead
        of always-long and naive. There is no relaxed second chance.

        **The limit to keep in mind.** Every number here is measured on overlapping trades from one
        stock over a few months. That is a small sample for a question this noisy, which is exactly why
        the luck check matters more than the ranking.
        """
    )
    return


@app.cell
def _(BASELINES, config, go, held, mo, problem, standing, stats, stock, ui):
    # Conversion: the eight-column model table becomes a dot plot of net per trade, with the
    # error test's verdict in the marker, so "did the leader actually pass" is visible at a glance.
    if problem:
        field = mo.md("")
    elif not stats:
        field = ui.missing(f"No scored trades for {stock.selected_key} at this hold in the "
                           f"{config.CHAMPION_STOCK_WINDOW_DAYS} day window yet.")
    else:
        _ranked = standing.qualifying(stats)
        _order = {m: i + 1 for i, (m, _) in enumerate(_ranked)}
        _naive = stats.get("naive")

        def _why(name, s):
            if name in BASELINES:
                return "baseline: never holds the title"
            if s["n"] < config.CHAMPION_STOCK_MIN_SAMPLE:
                return f"too few trades ({s['n']} of {config.CHAMPION_STOCK_MIN_SAMPLE} needed)"
            if s.get("skill") is None or s["skill"] <= 0:
                return "no closer to the truth than naive"
            if s["p"] is None:
                return "no error record"
            if s["p"] > config.CHAMPION_SKILL_P:
                return f"closer than naive, but not significant (p={s['p']:.2f})"
            if s["mean"] is None or s["mean"] <= 0:
                return "loses money after costs"
            if s["long"] is not None and s["mean"] <= s["long"]:
                return "behind always-long"
            if _naive and _naive["mean"] is not None and s["mean"] <= _naive["mean"]:
                return "behind naive"
            return "passes every rule"

        _rows = sorted(stats.items(), key=lambda kv: (kv[1]["mean"] is None, kv[1]["mean"] or 0))
        _names = [m for m, _ in _rows]
        _net = [None if s["mean"] is None else s["mean"] * 1e4 for _, s in _rows]
        _why_txt = [_why(m, s) for m, s in _rows]
        # Three kinds of row, three marks: the one wearing the title, the ones that qualify, and
        # everything else. The baselines are the yardstick, so they take the yardstick colour.
        _mark, _edge = [], []
        for _m, _s in _rows:
            if held and _m == held["model"]:
                _mark.append(ui.PALETTE[0])
                _edge.append(ui.PALETTE[0])
            elif _m in _order:
                _mark.append("rgba(0,0,0,0)")
                _edge.append(ui.PALETTE[0])
            else:
                _mark.append(ui.BASELINE if _m in BASELINES else "rgba(0,0,0,0)")
                _edge.append(ui.BASELINE)
        _fig = go.Figure(go.Scatter(
            x=_net, y=_names, mode="markers", showlegend=False,
            marker=dict(size=13, color=_mark, line=dict(color=_edge, width=2)),
            customdata=list(zip(_why_txt, [s["n"] for _, s in _rows],
                                ["n/a" if s.get("skill") is None else f"{s['skill']:+.1%}"
                                 for _, s in _rows],
                                ["n/a" if s.get("p") is None else f"{s['p']:.3f}"
                                 for _, s in _rows])),
            hovertemplate=("<b>%{y}</b><br>net %{x:+.1f} bps a trade over %{customdata[1]} trades"
                           "<br>skill vs naive %{customdata[2]}, p %{customdata[3]}"
                           "<br>%{customdata[0]}<extra></extra>")))
        _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
        if _naive and _naive["mean"] is not None:
            _fig.add_vline(x=_naive["mean"] * 1e4, line_color=ui.BASELINE,
                           annotation_text="naive", annotation_position="top")
        _fig.update_layout(xaxis_title="net per trade, bps of stake after costs")

        _lines = ["| Model | Trades | Net per trade | Always-long, same trades | Skill vs naive | p "
                  "| Rank | Why |", "|---|---|---|---|---|---|---|---|"]
        for _m, _s in sorted(stats.items(),
                             key=lambda x: -(x[1].get("skill") if x[1].get("skill") is not None
                                             else -9)):
            _long = "n/a" if _s["long"] is None else f"{_s['long'] * 1e4:+.1f} bps"
            _skill = "n/a" if _s.get("skill") is None else f"{_s['skill']:+.1%}"
            _pval = "n/a" if _s.get("p") is None else f"{_s['p']:.3f}"
            _lines.append(f"| {_m} | {_s['n']} | {_s['mean'] * 1e4:+.1f} bps | {_long} | {_skill} | "
                          f"{_pval} | {_order.get(_m, '-')} | {_why(_m, _s)} |")

        _pick = standing.choose(_ranked, held["model"] if held else None)
        if _pick is None:
            _verdict = ui.badge("bad", f"No model qualifies, so {stock.selected_key} is traded on "
                                       f"naive as a labelled fallback", "passing every rule")
        elif held and _pick[0] == held["model"] and _ranked[0][0] != held["model"]:
            _top = _ranked[0]
            _verdict = ui.badge("warn", f"{held['model']} keeps the title though {_top[0]} is closer "
                                        f"to the truth ({_top[1]['skill']:+.1%} against "
                                        f"{_pick[1]['skill']:+.1%}): the gap is under the margin, so "
                                        f"the title does not move on what may be noise",
                                f"a challenger must beat the holder's skill by "
                                f"{config.CHAMPION_MARGIN:.0%}")
        else:
            _since = (f", held since {held['since'][:10]}"
                      if held and held["model"] == _pick[0] else "")
            _verdict = ui.badge("good", f"{_pick[0]} is the assigned model{_since}: the closest to "
                                        f"the truth among {len(_ranked)} qualifying model(s)",
                                "the best skill among the models that pass every rule")
        field = ui.section(
            f"{stock.selected_key}: every model's record",
            ui.figure(_fig, height=120 + 34 * len(_rows), legend=False),
            verdict=_verdict,
            how_to_read=(
                "One row per model, furthest right is most profitable. The dotted line is break-even "
                "and the solid line is naive, the yardstick every model has to clear.\n\n"
                "The marker says what the rule decided, and money alone does not decide it: a "
                "**filled blue** dot is the model wearing the title, a **hollow blue** ring is a "
                "model that passes every rule but was not chosen, a **hollow grey** ring failed at "
                "least one rule, and a **filled grey** dot is a baseline, which never holds a title. "
                "So a hollow grey ring on the far right is the important sight: profitable in this "
                "window, but it failed a test. Hover any marker for which test, its trade count, its "
                "skill against naive and the p value."),
            good=("The filled blue dot is at or near the right-hand end, with hollow blue rings "
                  "behind it. That is the rule and the money agreeing: the model that was picked for "
                  "being accurate is also among the most profitable, and it had real competition, "
                  "which means the field is being measured rather than one model running unopposed."),
            bad=("A hollow grey ring well to the right of the filled blue dot. Something more "
                 "profitable was refused, and the hover says why - usually too few trades or a lead "
                 "that failed the significance test. That is the rule working as designed rather "
                 "than a bug, but it is the case to watch: if the same model is refused month after "
                 "month, the gate may be set too tight for this stock."),
            unclear=("Every marker bunched within a few bps of naive, or trade counts in single "
                     "figures on the hover. Nothing here separates the models, and the ranking is "
                     "then an ordering of noise. The luck check below is the test that says so."),
            numbers=mo.md("\n".join(_lines)),
        )
    field
    return


@app.cell
def _(daily_rets, explore, go, hold, mo, np, problem, q, stats, ui):
    # Is the leader's lead bigger than luck? Paired by issue day, resampled in blocks of the hold
    # length so overlapping trades are not counted as independent evidence.
    if problem:
        luck = mo.md("")
    elif len(stats) < 2:
        luck = ui.scatter_guard(len(stats), "models on this stock")
    else:
        _h = q.parse_horizon(hold.value)[1]
        _top = sorted((m for m in stats if stats[m]["mean"] is not None),
                      key=lambda m: -stats[m]["mean"])[:2]
        _a, _b = daily_rets.get(_top[0], {}), daily_rets.get(_top[1], {})
        _days = sorted(set(_a) & set(_b))
        _entries = []
        for _m in _top:
            _vals = np.array([v for _, v in sorted(daily_rets.get(_m, {}).items())]) * 1e4
            if len(_vals):
                _entries.append((_m, *explore.block_bootstrap_ci(_vals, block=_h)))
        _paired = len(_days) >= 10
        if _paired:
            _diff = (np.array([_a[d] for d in _days]) - np.array([_b[d] for d in _days])) * 1e4
            _entries.append((f"{_top[0]} minus {_top[1]}",
                             *explore.block_bootstrap_ci(_diff, block=_h)))
        if not _entries:
            luck = ui.missing("Neither of the top two models has a scored day in the window.")
        else:
            # The gap is the row that answers the question, so it is the only coloured one.
            _is_gap = [i == len(_entries) - 1 and _paired for i in range(len(_entries))]
            _fig = go.Figure(go.Scatter(
                x=[e[1] for e in _entries], y=[e[0] for e in _entries], mode="markers",
                showlegend=False,
                marker=dict(size=12, color=[ui.PALETTE[0] if g else ui.BASELINE for g in _is_gap]),
                error_x=dict(type="data", symmetric=False,
                             array=[e[3] - e[1] for e in _entries],
                             arrayminus=[e[1] - e[2] for e in _entries],
                             color=ui.AXIS, thickness=2),
                hovertemplate="<b>%{y}</b><br>%{x:+.1f} bps a trade<extra></extra>"))
            _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
            _fig.update_layout(xaxis_title="net per trade, bps of stake after costs")
            if not _paired:
                _verdict = ui.badge("unknown", f"Only {len(_days)} day(s) have both models trading, "
                                               f"too few to compare them on the same days",
                                    "at least 10 shared days")
            elif _entries[-1][2] > 0:
                _verdict = ui.badge("good", f"{_top[0]} has beaten {_top[1]} by more than luck would "
                                            f"explain: the gap's range is clear of zero "
                                            f"({_entries[-1][2]:+.1f} to {_entries[-1][3]:+.1f} bps)",
                                    "a 95% range above zero")
            else:
                _verdict = ui.badge("warn", f"{_top[0]} leads {_top[1]} but by no more than luck could "
                                            f"produce: the gap's range is {_entries[-1][2]:+.1f} to "
                                            f"{_entries[-1][3]:+.1f} bps, which includes zero",
                                    "a 95% range above zero")
            luck = ui.section(
                "Is the lead bigger than luck?",
                ui.figure(_fig, height=120 + 52 * len(_entries), legend=False),
                verdict=_verdict,
                how_to_read=(
                    "The top two models by money, each with its average net per trade and a 95% "
                    "block-bootstrap range, and then - the row that matters - the **gap between "
                    "them** on the days both traded.\n\n"
                    "Only the gap row answers the question. The first two rows can both have ranges "
                    "that overlap zero while the gap between them is still real, because the two "
                    "models traded the same days and the comparison is paired: a day the market "
                    "simply rose helps both and cancels out of the difference. Resampling happens "
                    "in blocks the length of the hold, so a 5 day hold's overlapping trades are not "
                    "counted as five separate pieces of evidence."),
                good=("The gap row's bar sits entirely to the right of the dotted zero line. The "
                      "leader's lead survived resampling, so the ranking is a finding rather than an "
                      "ordering of noise, and the assignment is standing on evidence."),
                bad=("The gap row's bar straddles zero while the title changes hands often (the "
                     "history in the numbers block below). That combination means the page is "
                     "re-crowning a model on differences it cannot measure, and the stickiness "
                     "margin is the only thing holding it steady."),
                unclear=("A gap bar wider than the two model bars put together, or a hover showing "
                         "barely more than the 10 shared days needed. The test ran but had almost "
                         "nothing to work with. This is the normal state after a few hundred "
                         "overlapping trades - see *how long until we can tell?*"),
            )
    luck
    return


@app.cell
def _(history, mo, problem):
    if problem or not history:
        changes = mo.md("")
    else:
        _lines = ["| When | New model | Previous |", "|---|---|---|"] + [
            f"| {r['changed_at'][:10]} | {r['model'] or '(none)'} | {r['previous_model'] or '(none)'} |"
            for r in history]
        changes = mo.accordion({f"Recent changes of model ({len(history)})":
                                mo.md("\n".join(_lines))})
    changes
    return


@app.cell
def _(BASELINES, config, go, hold, mo, problem, q, ui):
    # The pooled winner: all stocks, the dashboard's champion() rule, same conversion as above.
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

        if not _board:
            pooled = ui.missing("No scored trades across the stocks in the pooled window yet.")
        else:
            _rows = sorted(_board, key=lambda r: (r["mean_pnl"] is None, r["mean_pnl"] or 0))
            _why_txt = [_why(r) for r in _rows]
            # Same three marks as the per-stock chart: filled blue wins, hollow blue qualifies,
            # hollow grey failed a rule, filled grey is a baseline.
            _mark, _edge = [], []
            for _r in _rows:
                if _win and _r["model"] == _win["model"]:
                    _mark.append(ui.PALETTE[0])
                    _edge.append(ui.PALETTE[0])
                elif _why(_r) == "qualifies":
                    _mark.append("rgba(0,0,0,0)")
                    _edge.append(ui.PALETTE[0])
                elif _r["model"] in BASELINES:
                    _mark.append(ui.BASELINE)
                    _edge.append(ui.BASELINE)
                else:
                    _mark.append("rgba(0,0,0,0)")
                    _edge.append(ui.BASELINE)
            _fig = go.Figure(go.Scatter(
                x=[None if r["mean_pnl"] is None else r["mean_pnl"] * 100 for r in _rows],
                y=[r["model"] for r in _rows], mode="markers", showlegend=False,
                marker=dict(size=13, color=_mark, line=dict(color=_edge, width=2)),
                customdata=list(zip(_why_txt, [r["n_trades"] for r in _rows],
                                    ["n/a" if r["hit_rate"] is None else f"{r['hit_rate']:.0%}"
                                     for r in _rows])),
                hovertemplate=("<b>%{y}</b><br>%{x:+.1f}p a trade over %{customdata[1]} trades"
                               "<br>hit rate %{customdata[2]}<br>%{customdata[0]}<extra></extra>")))
            _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
            _fig.update_layout(xaxis_title=f"pence per trade on the £{config.STAKE_GBP:.0f} stake, "
                                           f"after costs")
            _lines = ["| Model | Trades | Net per trade | Always-long | Hit rate | Why |",
                      "|---|---|---|---|---|---|"]
            for _r in _board:
                _mp = "n/a" if _r["mean_pnl"] is None else f"{_r['mean_pnl'] * 100:+.1f}p"
                _ml = "n/a" if _r["mean_long"] is None else f"{_r['mean_long'] * 100:+.1f}p"
                _hr = "n/a" if _r["hit_rate"] is None else f"{_r['hit_rate']:.0%}"
                _lines.append(f"| {_r['model']} | {_r['n_trades']} | {_mp} | {_ml} | {_hr} | "
                              f"{_why(_r)} |")
            if _win and _win["narrow"]:
                _verdict = ui.badge("warn", f"{_win['model']} is the pooled winner but leads "
                                            f"{_win['runner_up']} by under "
                                            f"{config.CHAMPION_MARGIN:.0%}, so it could change soon",
                                    f"a lead of at least {config.CHAMPION_MARGIN:.0%}")
            elif _win:
                _verdict = ui.badge("good", f"{_win['model']} is the pooled winner, clear of the "
                                            f"runner-up", "clearing every rule across all stocks")
            else:
                _verdict = ui.badge("bad", "No model clears every rule across all the stocks, so a "
                                           "stock without a model of its own gets no suggestion",
                                    "clearing every rule across all stocks")
            pooled = ui.section(
                "The pooled winner, all stocks together",
                ui.figure(_fig, height=120 + 34 * len(_rows), legend=False),
                verdict=_verdict,
                how_to_read=(
                    "The same chart as above, but pooled over every stock, and in pence per trade "
                    "rather than bps. This is the fallback: a stock with no model of its own is "
                    "traded by this one, so it matters even when the stock on screen has a model.\n\n"
                    "Marks mean what they meant above: **filled blue** is the pooled winner, "
                    "**hollow blue** qualifies but was not chosen, **hollow grey** failed a rule, "
                    "**filled grey** is a baseline."),
                good=("The filled blue dot clear of the pack and well right of the dotted zero line, "
                      "with the baselines behind it. Pooling across stocks is where sample sizes are "
                      "largest, so this is the most reliable comparison on the page - a winner that "
                      "is clear here is the one worth falling back to."),
                bad=("A baseline's grey dot at the right-hand end. Pooled over every stock, nothing "
                     "cleverer than carrying the last price forward made more money, and the "
                     "fallback for an unassigned stock is then no suggestion at all."),
                unclear=("The top few models within a pence of each other, or the verdict reporting "
                         "a narrow lead. Pooling hides that different stocks may want different "
                         "models, so a close pooled race says little about any one stock - the "
                         "per-stock chart above is the one to trust."),
            )
    pooled
    return


@app.cell
def _(config, ui):
    ui.foot(
        f"""
        `data/stocks.db`, read-only: scored daily forecasts and their evals. The per-stock numbers come
        from `standing.model_stats`, `standing.qualifying` and `standing.choose` - the same functions
        the nightly forecaster run uses to assign models, so this page cannot disagree with the
        assignment it is auditing. The pooled table is the dashboard's `leaderboard` and `champion`.

        Window: {config.CHAMPION_STOCK_WINDOW_DAYS} days per stock, {config.CHAMPION_WINDOW_DAYS} days
        pooled. Costs {config.COST_BPS:.0f} bps a trade, stake £{config.STAKE_GBP:.0f}. The luck check
        resamples in blocks of the hold length, 2000 times, at 95%.
        """,
        terms=("champion", "skill", "bps", "block bootstrap", "hit rate", "independent trades"),
        see_also=("models/leaderboard", "forecasts/accuracy", "evidence/sample_size"),
    )
    return


if __name__ == "__main__":
    app.run()
