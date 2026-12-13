# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/results/headline.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/results/headline.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): the stored suggestions (schema v8) and the
# forecasts and scores they point at. Writes nothing. The maths is forecaster/headline.py, the same module
# the dashboard's Ledger page and `forecast.py headline` use, so the numbers match them.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Headline: what the suggestions earned",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from stocks.forecaster import headline
    from utils import notebook_ui as ui

    return config, db, go, headline, mo, np, q, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: the headline measure

    What following every suggestion earned, against cash and against a random timer that is in the market as
    often. This is the number every change to the champion rule is judged by, taken apart: where the money
    comes from, why its interval is as wide as it is, what a different cost assumption does to it, and which
    of the four tests each hold length fails. Read only.
    """)
    return


@app.cell
def _(config, db, headline, q):
    # Every stored suggestion that has been scored, by source and hold length. One read; the cells below
    # re-measure these rows under different cost assumptions without touching the database again.
    problem, sources, stored = None, {}, {}
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            for _src in headline.SOURCES:
                _holds = headline.holds(_conn, _src)
                _rows = {h: headline.rows(_conn, _src, h) for h in _holds}
                _rows = {h: v for h, v in _rows.items() if v}
                if _rows:
                    sources[_src] = sorted(_rows)
                    stored[_src] = _rows
        except Exception as exc:
            problem = ("No suggestions stored yet (the table arrives with schema v8)."
                       if "suggestions" in str(exc) else f"Could not read the database: {exc}")
        finally:
            _conn.close()
        if problem is None and not sources:
            problem = ("No scored suggestions yet. Build them with `python scripts/stocks/forecast.py replay` "
                       "(the walk-forward replay), or wait for the nightly run to record live ones.")
    return problem, sources, stored


@app.cell
def _(mo, problem, sources):
    # Built here but shown in the controls row further down, so the page's answer can sit above them.
    _labels = {"replay (the walk-forward replay of the champion rule)": "replay",
               "live (the nightly run's own suggestions)": "live"}
    _have = [k for k, v in _labels.items() if v in sources]
    source = None if problem else mo.ui.dropdown({k: _labels[k] for k in _have}, value=_have[0],
                                                 label="Suggestions from")
    return (source,)


@app.cell
def _(config, mo, problem, source, stored):
    if problem:
        hold = cost = drop_sells = None
    else:
        _holds = sorted(stored[source.value])
        hold = mo.ui.dropdown({f"{h} day{'s' if h != 1 else ''}": h for h in _holds},
                              value=f"{_holds[-1]} day{'s' if _holds[-1] != 1 else ''}", label="Take apart")
        cost = mo.ui.radio({"0 bps (free)": 0.0, f"{config.COST_BPS:g} bps (the stored assumption)": config.COST_BPS,
                            "30 bps": 30.0}, value=f"{config.COST_BPS:g} bps (the stored assumption)",
                           label="Cost per trade", inline=True)
        drop_sells = mo.ui.checkbox(label="Treat every sell as a hold (buys only)")
    return cost, drop_sells, hold


@app.cell
def _(headline, problem, source, stored):
    # Every hold length of the chosen source, summarised at the cost the rows were scored with.
    all_summaries = [] if problem else [headline.summarise(stored[source.value][h], h)
                                        for h in sorted(stored[source.value])]
    return (all_summaries,)


@app.cell
def _(all_summaries, config, mo, problem, ui):
    # The page's own question, answered before anything else on it.
    mo.md("") if problem else ui.answer(*ui.headline_answer(all_summaries, config.HEADLINE_MIN_TRADES))
    return


@app.cell
def _(ui):
    ui.about(
        """
        **The question.** If you had followed every suggestion, would you have made money - and is that
        number evidence of anything, or noise? This is the measure the whole objective is judged by, so the
        page exists to show its working rather than only its result.

        **Why cash is the thing to beat, and buy-and-hold is not.** The default stance is cash: you cannot
        assume you already own the stock, so a hold makes exactly £0 and loses nothing. That makes cash the
        floor every hold length has to clear. Buy-and-hold is shown but not judged. The rule is in the market
        on a minority of days, so in a rising market owning the stock all the time wins whatever the timing
        is like. Beating it is not what the suggestions are for; it is the opportunity cost of sitting in
        cash, worth seeing and not worth failing against.

        **Why a random timer in the market as often is the yardstick.** A buy earns exactly what owning the
        stock over that window earns, less the cost. So in a rising market a rule can look good simply by
        being long sometimes, with no timing skill at all. The yardstick removes that: it is in the market on
        the same share of days as the rule, in the same long and short mix, but knows nothing about **when**.
        It earns the drift in proportion to the time spent in the market and pays the same costs. The
        difference, **edge**, is what is left when drift and cost are taken out: timing skill. It is zero in
        expectation for a rule with no skill, however bullish its mix, which is exactly what the placebo
        run's skill-free models should show up as.

        **What you can decide from this page**

        - *An edge clear of zero on a hold length, with enough independent trades behind it:* that hold
          length is worth following, and worth protecting from changes that would weaken it.
        - *An edge that moves sharply when you change the cost assumption:* the answer is leaning on a number
          nobody has checked. One real Trading 212 round trip would settle it.
        - *Nothing clear of zero anywhere:* the honest answer is all cash, and the work is to show that
          rather than to force a champion.

        **What it does not tell you**

        - *That a champion is real.* The replay picks the model by looking at the same history it is scored
          on. Only the live ledger, and the placebo run for the rule itself, settle that.
        - *A portfolio return.* Suggestions overlap in time and the stocks move together, so the pounds
          figure is a sum of separate £10 bets, not what an account would have done.
        - *That costs are right.* 10 bps is an assumption; the toggle on this page shows how much the answer
          leans on it.
        - *Anything about stocks outside the watchlist,* which was picked by hand after the fact, or about
          days the collector missed.
        - *What slippage, gaps and currency do.* Every trade opens at the issue day's close and shuts at the
          target close, in pounds, with no spread beyond the flat cost.
        """
    )
    return


@app.cell
def _(cost, drop_sells, hold, mo, problem, source, ui):
    ui.missing(problem) if problem else mo.vstack([
        mo.hstack([source, hold], justify="start", gap=1),
        mo.hstack([cost, drop_sells], justify="start", gap=2),
    ], gap=0.4)
    return


@app.cell
def _(config):
    def recost(rows, cost_bps: float, drop_sells: bool = False, stake: float = None):
        """The same suggestions re-scored at another cost, as ``headline.summarise`` takes them.

        Nothing about the forecasts changes: a buy earns the window's own return less one cost, a sell earns
        minus that return less one cost, a hold earns 0, and buy-and-hold pays nothing. ``hold_`` on a stored
        row is already the cost-free return of the window, so the whole row can be rebuilt from it.
        """
        stake = config.STAKE_GBP if stake is None else stake
        c = cost_bps / 10_000
        out = []
        for r in rows:
            window = r["hold_"]  # buy-and-hold over this suggestion's window, cost free
            action = "hold" if drop_sells and r["action"] == "sell" else r["action"]
            sign = {"buy": 1, "sell": -1}.get(action, 0)
            followed = 0.0 if sign == 0 else sign * window - c
            out.append({"symbol": r["symbol"], "day": r["day"], "target_ts": r["target_ts"], "action": action,
                        "followed": followed, "long_": window - c, "hold_": window,
                        "followed_gbp": stake * followed, "hold_gbp": stake * window})
        return out

    return (recost,)


@app.cell
def _(config, cost, drop_sells, headline, hold, problem, recost, source, stored):
    # The chosen hold length at the chosen cost. At the stored cost with sells kept this reproduces the
    # stored row exactly, which is the check that the rebuild is faithful.
    if problem:
        picked, shown, check = None, None, None
    else:
        picked = stored[source.value][hold.value]
        shown = headline.summarise(recost(picked, cost.value, drop_sells.value), hold.value)
        _stored = headline.summarise(picked, hold.value)
        _rebuilt = headline.summarise(recost(picked, config.COST_BPS), hold.value)
        check = abs((_rebuilt["followed"] or 0) - (_stored["followed"] or 0))
    return check, picked, shown


@app.cell
def _(all_summaries, config, go, mo, problem, ui):
    # Conversion (a): the ten-column table became a dot plot of the edge per hold with its 80% interval.
    # The table itself is kept, collapsed, under "The numbers".
    if problem:
        every_hold = mo.md("")
    else:
        def _state(r):
            if r["edge_lo"] is None:
                return "unknown"
            if r["verdict"]:
                return "good"
            return "warn" if r["edge_lo"] > 0 else "bad"

        def _why(r, state):
            if state == "good":
                return "meets the four tests"
            if state == "unknown":
                return "no interval yet, too few issue days"
            if r["edge_lo"] > 0:
                return f"edge clear of zero but only {r['independent']} independent trades"
            return "the 80% interval still includes zero"

        _states = [_state(r) for r in all_summaries]
        _labels = [f"{r['hold']} day{'s' if r['hold'] != 1 else ''}" for r in all_summaries]
        _fig = go.Figure()
        for _r, _s, _label in zip(all_summaries, _states, _labels):
            _edge = 100 * (_r["edge"] or 0)
            _lo = None if _r["edge_lo"] is None else 100 * _r["edge_lo"]
            _hi = None if _r["edge_hi"] is None else 100 * _r["edge_hi"]
            _fig.add_trace(go.Scatter(
                x=[_edge], y=[_label], mode="markers", showlegend=False, name=_label,
                marker={"size": 13, "color": ui.STATUS[_s]},
                error_x=None if _lo is None else {"type": "data", "symmetric": False, "array": [_hi - _edge],
                                                  "arrayminus": [_edge - _lo], "color": ui.STATUS[_s],
                                                  "thickness": 2, "width": 6},
                hovertemplate=f"{_label}: edge %{{x:+.2f}}% of stake<extra></extra>"))
        _fig.add_vline(x=0, line_dash="dot", line_color=ui.AXIS)
        _fig.update_layout(xaxis_title="edge: followed minus the same-exposure timer, % of stake")
        _chart = ui.figure(_fig, height=100 + 46 * max(len(all_summaries), 1), legend=False)

        _badges = [ui.badge(_s, f"{_label}: {_why(_r, _s)}",
                            f"{config.HEADLINE_MIN_TRADES} trades, interval above 0")
                   for _r, _s, _label in zip(all_summaries, _states, _labels)]

        def _pc(v, digits=2):
            return "-" if v is None else f"{100 * v:+.{digits}f}"

        _lines = ["| Hold | In market | Followed | Buy & hold | Same-exposure timer | Edge | 80% interval | "
                  "Followed (£) | Independent trades | Verdict |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for _r in all_summaries:
            _iv = "-" if _r["edge_lo"] is None else f"{_pc(_r['edge_lo'])} to {_pc(_r['edge_hi'])}"
            _lines.append(
                f"| {_r['hold']} day{'s' if _r['hold'] != 1 else ''} | {_r['exposure']:.0%} | "
                f"{_pc(_r['followed'])} | {_pc(_r['buy_hold'])} | {_pc(_r['matched'])} | **{_pc(_r['edge'])}** | "
                f"{_iv} | {_r['followed_gbp']:+.2f} | {_r['independent']} | "
                f"{'**meets the four tests**' if _r['verdict'] else 'no'} |")

        every_hold = ui.section(
            "Every hold length, as stored",
            mo.vstack([_chart, *_badges], gap=0.3),
            how_to_read=(
                f"One row per hold length. The dot is the **edge** - what following the suggestions earned "
                f"minus what a random timer in the market as often would have earned - as a percentage of the "
                f"£{config.STAKE_GBP:g} stake on each suggestion. The bar through it is the 80% interval, "
                f"widened for overlapping windows, and the dotted line is zero, which is no skill at all.\n\n"
                f"Shares are net of the {config.COST_BPS:g} bps cost the rows were scored with. A hold earns "
                f"0, which is cash. Buy-and-hold owns the stock over the same windows and pays no repeat "
                f"cost; it is in the numbers below but is not what any hold length is judged against.\n\n"
                f"The fifth test of OBJECTIVE.md's \"Done when\" - that luck alone crowns about one lucky "
                f"pair in 50 - is a property of the champion rule, not of a hold length. "
                f"`tools/stocks_placebo.py` checks it, and no notebook can, because a placebo run has to "
                f"re-issue the forecasts."),
            good=("A dot clear to the right of zero with its whole interval on that side, on a hold length "
                  f"backed by at least {config.HEADLINE_MIN_TRADES} independent trades. Better still if the "
                  "neighbouring hold lengths lean the same way: one hold passing alone is more easily luck "
                  "than a run of them agreeing."),
            bad=("A dot to the left of zero with its interval clear of zero on that side: the timing is "
                 "actively costing money against a coin flip with the same exposure. Also bad, and more "
                 "common: a wide interval straddling zero while the dot sits well to the right, which is a "
                 "profit you cannot yet distinguish from a lucky run."),
            unclear=("Almost everything, early on. An interval that includes zero, or no interval at all, "
                     "means this hold length has not yet been asked enough independent questions - not that "
                     "it failed. Expect to wait: the Sample size notebook puts numbers on how long."),
            numbers=mo.md("\n".join(_lines)),
        )
    every_hold
    return


@app.cell
def _(check, config, cost, drop_sells, go, mo, problem, shown, ui):
    if problem:
        levels = mo.md("")
    else:
        _names = ["cash (a hold)", "followed", "same-exposure timer", "always-long", "buy & hold"]
        _vals = [0.0, shown["followed"], shown["matched"], shown["long"], shown["buy_hold"]]
        # Blue is the rule itself; every yardstick is grey, so a yardstick is never mistaken for a pick.
        _colours = [ui.BASELINE, ui.PALETTE[0], ui.BASELINE, ui.BASELINE, ui.BASELINE]
        _fig = go.Figure(go.Bar(x=_names, y=[100 * (v or 0) for v in _vals], marker_color=_colours,
                                text=[f"{100 * (v or 0):+.2f}%" for v in _vals], textposition="outside"))
        _fig.update_layout(yaxis_title="% of the stake per suggestion")
        _bars = ui.figure(_fig, height=330, legend=False)

        _edge_fig = go.Figure(go.Bar(
            x=["edge (followed - same-exposure timer)"], y=[100 * (shown["edge"] or 0)],
            marker_color=ui.PALETTE[0],
            error_y={"type": "data", "symmetric": False,
                     "array": [100 * ((shown["edge_hi"] or 0) - (shown["edge"] or 0))],
                     "arrayminus": [100 * ((shown["edge"] or 0) - (shown["edge_lo"] or 0))]}, width=[0.35]))
        _edge_fig.add_hline(y=0, line_dash="dot", line_color=ui.AXIS)
        _edge_fig.update_layout(yaxis_title="% of stake per suggestion, 80% interval")
        _edge = ui.figure(_edge_fig, height=300, legend=False)

        _mix = (f"{shown['buys']} buys and {shown['sells']} sells out of {shown['n']} suggestions on "
                f"{shown['days']} issue days: in the market on **{shown['exposure']:.0%}** of them.")
        _note = (f"At {cost.value:g} bps a trade" + (", sells treated as holds" if drop_sells.value else "")
                 + f", £{config.STAKE_GBP:g} a suggestion. Rebuilt from the stored window returns: at the "
                 + f"stored {config.COST_BPS:g} bps it reproduces the stored figure to "
                 + f"{100 * check:.4f}% of the stake.")
        levels = ui.section(
            f"What each stance earned, {shown['hold']} day hold",
            mo.vstack([mo.md(_note), _bars, mo.md(_mix), _edge], gap=0.4),
            verdict=ui.badge("good" if (shown["edge"] or 0) > 0 else "bad",
                             f"Edge {ui.pct(shown['edge'])} of the stake a suggestion",
                             "zero, which is no skill"),
            how_to_read=(
                "Five stances on the same days. **Cash** is doing nothing and is exactly £0. **Followed** is "
                "taking every suggestion. The **same-exposure timer** is in the market on the same share of "
                "days, in the same buy and sell mix, but picks its days at random - it is what the market "
                "handed over without any timing at all. **Always-long** and **buy & hold** own the stock "
                "throughout, and are the opportunity cost of sitting in cash rather than a bar to clear.\n\n"
                "Only the gap between *followed* and the *timer* can be called skill, and the second chart "
                "isolates exactly that gap with its 80% interval. Everything is a percentage of the stake on "
                "one suggestion, after the cost chosen in the controls."),
            good=("The followed bar above the timer bar, and the edge bar's whole interval above the dotted "
                  "zero line. The size matters less than the interval: a small edge that is clearly positive "
                  "is worth more than a large one that straddles zero."),
            bad=("The followed bar below the timer bar. It means the days the rule chose were worse than days "
                 "chosen at random with the same exposure, which is the one result that says the timing "
                 "itself is harmful rather than merely unproven."),
            unclear=("An edge bar whose interval crosses zero - the usual case until there are enough "
                     "independent trades. Changing the cost control and watching the edge swing is the "
                     "quickest way to see how much of the answer rests on an unchecked assumption."),
        )
    levels
    return


@app.cell
def _(config, headline, mo, np, problem, shown, ui):
    # The four tests of OBJECTIVE.md's "Done when", each as a badge with the number behind it.
    if problem:
        tests = mo.md("")
    else:
        _ok, _fails = headline.verdict(shown)
        _rows = [
            ("above cash", f"followed {ui.pct(shown['followed'])} a suggestion",
             (shown["followed"] or 0) > 0, "£0, the cash stance"),
            ("above a random timer in the market as often, clear of zero",
             f"edge {ui.pct(shown['edge'])}, 80% interval "
             + ("-" if shown["edge_lo"] is None else
                f"{ui.pct(shown['edge_lo'])} to {ui.pct(shown['edge_hi'])}"),
             (shown["edge"] or 0) > 0 and (shown["edge_lo"] or 0) > 0,
             "the interval's lower end above 0"),
            (f"at least {config.HEADLINE_MIN_TRADES} independent trades",
             f"{shown['independent']} that could be taken one after another, "
             f"from {shown['buys'] + shown['sells']} calls",
             shown["independent"] >= config.HEADLINE_MIN_TRADES,
             f"{config.HEADLINE_MIN_TRADES} independent trades"),
            ("the sells earn on their own",
             "no sells to prove" if not shown["sells"] else
             f"{ui.pct(shown['sell_mean'])} each over {shown['sells']} sells",
             not shown["sells"] or shown["sell_mean"] > 0, "above 0 on the sells alone"),
        ]
        _badges = [ui.badge("good" if _pass else "bad", f"{_name} - {_detail}", _rule)
                   for _name, _detail, _pass, _rule in _rows]
        _lines = ["| Test | What it comes to | |", "|---|---|---|"]
        for _name, _detail, _pass, _rule in _rows:
            _lines.append(f"| {_name} | {_detail} | {'**pass**' if _pass else 'fail'} |")
        _times = max(1, int(np.ceil((shown["buys"] + shown["sells"]) / max(shown["independent"], 1))))
        tests = ui.section(
            "The four tests",
            mo.vstack(_badges, gap=0.2),
            verdict=ui.answer("good" if _ok else "warn",
                              "This hold length meets the four tests" if _ok
                              else "Not met: " + "; ".join(_fails),
                              "OBJECTIVE.md's \"Done when\""),
            how_to_read=(
                "These are the four conditions OBJECTIVE.md sets for a hold length, applied to the hold and "
                "cost chosen in the controls. They are not scored here: `forecaster/headline.verdict` "
                "decides them, the same function the dashboard and the command line use, so this page cannot "
                "disagree with them.\n\n"
                f"**Independent trades** matter because a suggestion is issued every day: at a "
                f"{shown['hold']} day hold, neighbouring calls on the same stock share up to "
                f"{shown['hold'] - 1} day(s) of the same price move, so counting all "
                f"{shown['buys'] + shown['sells']} of them as evidence would be counting the same days about "
                f"{_times} times over.\n\n"
                "A verdict here is about this cost assumption and these stored suggestions only. The fifth "
                "test - that the champion rule does not crown lucky pairs - needs the placebo run."),
            good=("All four green. That is the bar the objective actually sets, and it is deliberately hard: "
                  "it asks for profit, evidence that the profit is not luck, enough independent trades to "
                  "support that, and a sell side that pays its own way."),
            bad=("The second test failing with the edge *negative* and its interval clear of zero. The others "
                 "failing is a shortage of evidence; that one failing is evidence against."),
            unclear=("Test three failing on its own is the normal early state - there simply have not been "
                     "enough non-overlapping trades yet. Treat the other three as provisional while it "
                     "fails, because they are being measured on a sample too small to settle them."),
            numbers=mo.md("\n".join(_lines)),
        )
    tests
    return


@app.cell
def _(cost, drop_sells, go, headline, hold, mo, np, picked, problem, recost, shown, ui):
    # Why the interval is as wide as it is: the daily edge series, and the two errors you could put on it.
    if problem:
        interval = mo.md("")
    else:
        _rows = recost(picked, cost.value, drop_sells.value)
        _n = len(_rows)
        _e_buy = sum(1 for r in _rows if r["action"] == "buy") / _n
        _e_sell = sum(1 for r in _rows if r["action"] == "sell") / _n
        _diffs = {}
        for _r in _rows:
            _matched = _e_buy * _r["long_"] + _e_sell * (_r["long_"] - 2 * _r["hold_"])
            _diffs.setdefault(_r["day"], []).append(_r["followed"] - _matched)
        _days = sorted(_diffs)
        _series = np.array([float(np.mean(_diffs[d])) for d in _days])
        _h = hold.value
        _se_nw = headline.newey_west_se(_series, _h)
        _se_iid = float(np.std(_series, ddof=1) / np.sqrt(len(_series))) if len(_series) > 1 else float("nan")
        _fig = go.Figure(go.Scatter(x=_days, y=100 * np.cumsum(_series), mode="lines",
                                    name="cumulative edge", line={"color": ui.PALETTE[0], "width": 2}))
        _fig.add_hline(y=0, line_dash="dot", line_color=ui.AXIS)
        _fig.update_layout(yaxis_title="cumulative edge, % of stake (sum of daily averages)")
        _ratio = _se_nw / _se_iid if _se_iid and not np.isnan(_se_iid) else float("nan")
        _table = mo.md(
            f"| Standard error of the mean daily edge | % of stake | Implied 80% interval |\n|---|---|---|\n"
            f"| treating days as independent (too narrow) | {100 * _se_iid:.3f} | "
            f"{100 * (np.mean(_series) - headline.Z80 * _se_iid):+.2f} to "
            f"{100 * (np.mean(_series) + headline.Z80 * _se_iid):+.2f} |\n"
            f"| Newey-West over {_h} day(s), which is what is used | {100 * _se_nw:.3f} | "
            f"{100 * (np.mean(_series) - headline.Z80 * _se_nw):+.2f} to "
            f"{100 * (np.mean(_series) + headline.Z80 * _se_nw):+.2f} |")
        interval = ui.section(
            "Why the interval is that wide",
            mo.vstack([ui.figure(_fig, height=330, legend=False),
                       mo.md(f"The average daily edge is {100 * float(np.mean(_series)):+.3f}% against the "
                             f"{100 * (shown['edge'] or 0):+.3f}% in the chart above: the first weights every "
                             f"issue day the same, the second every suggestion, and they differ only where a "
                             f"stock had no bar to score on some day.")], gap=0.4),
            verdict=ui.badge("warn" if _ratio >= 1.5 else "good",
                             f"The honest error is {_ratio:.2f}x the naive one, so the interval is that much "
                             f"wider", "1.00x, if days were independent"),
            how_to_read=(
                f"Each issue day's suggestions are averaged across the stocks into one number, the day's "
                f"edge, and the {len(_series)} of them are the only independent-ish sample there is. Their "
                f"running total is the line: a steady climb is an edge, a single step is one lucky week.\n\n"
                "Overlapping windows and stocks that move together make neighbouring days tell the same "
                "story, and an interval that ignores them finds an edge far too easily. The Newey-West "
                "standard error allows for it; the table under The numbers shows both, and the badge is the "
                "ratio between them."),
            good=("A line that climbs steadily, in many small steps, across the whole period. That shape is "
                  "what an edge spread over many independent days looks like, and it is the shape that makes "
                  "the interval narrow enough to conclude something."),
            bad=("A flat line with one large jump. The total can be strongly positive and still be a single "
                 "lucky week; that is exactly the case the widened interval is built to refuse."),
            unclear=("A short line. With few issue days the ratio itself is poorly measured, so neither error "
                     "is reliable yet and the interval is wide for the ordinary reason: not enough data."),
            numbers=_table,
        )
    interval
    return


@app.cell
def _(cost, drop_sells, go, headline, hold, mo, picked, problem, recost, shown, ui):
    # Buys against sells: a buy can only earn what owning the stock earns, so the sells and the holds are
    # where a timing edge has to come from. One measure across three categories, so it is a plot.
    if problem:
        sides = mo.md("")
    else:
        _rows = recost(picked, cost.value, drop_sells.value)
        _calls, _means, _totals, _counts = [], [], [], []
        for _a in ("buy", "sell", "hold"):
            _got = [r for r in _rows if r["action"] == _a]
            if not _got:
                continue
            _calls.append(_a)
            _counts.append(len(_got))
            _means.append(100 * sum(r["followed"] for r in _got) / len(_got))
            _totals.append(sum(r["followed_gbp"] for r in _got))
        _fig = go.Figure(go.Bar(
            x=_calls, y=_means,
            marker_color=[ui.PALETTE[0] if c != "hold" else ui.BASELINE for c in _calls],
            text=[f"{m:+.2f}%" for m in _means], textposition="outside",
            customdata=list(zip(_counts, _totals)),
            hovertemplate="%{x}: %{y:+.2f}% a call, %{customdata[0]} calls, "
                          "£%{customdata[1]:+.2f}<extra></extra>"))
        _fig.add_hline(y=0, line_dash="dot", line_color=ui.AXIS)
        _fig.update_layout(yaxis_title="% of stake, per call")
        _no_sells = headline.summarise(recost(picked, cost.value, True), hold.value)
        _delta = (_no_sells["edge"] or 0) - (shown["edge"] or 0)
        _lines = ["| Call | Count | Mean per call | Total (£) |", "|---|---|---|---|"]
        for _a, _c, _m, _t in zip(_calls, _counts, _means, _totals):
            _lines.append(f"| {_a} | {_c} | {_m:+.2f}% | {_t:+.2f} |")
        sides = ui.section(
            "Where the money came from",
            ui.figure(_fig, height=320, legend=False),
            verdict=ui.badge("good" if _delta < 0 else "warn",
                             f"Dropping every sell moves the edge by {100 * _delta:+.2f}% of the stake a "
                             f"suggestion", "0.00%, if the sells added nothing"),
            how_to_read=(
                "The three kinds of call, and what each earned on average. A **buy** earns the window's own "
                "return less the cost - exactly what always-long earns - so the buys cannot by themselves "
                "beat a timer with the same exposure, however profitable they look. Only well-timed "
                "**sells**, and **holds** that dodge a fall, can.\n\n"
                "The badge re-runs the whole measure with every sell treated as a hold. If the edge falls "
                "when the sells go, the sells were carrying it; if it rises, they were a drag. Hover a bar "
                "for the call count and the pounds behind it."),
            good=("A positive sell bar. OBJECTIVE.md asks for sells that earn on their own rather than being "
                  "carried by the buys, and this is where that shows. A hold bar at exactly zero is normal, "
                  "not a fault: a hold is £0 by construction."),
            bad=("A clearly negative sell bar alongside a positive buy bar. That is a rule making money only "
                 "by being long in a rising market, which the same-exposure timer already does without any "
                 "skill, and it fails the fourth test."),
            unclear=("Few or no sells. With a handful of sell calls the mean says almost nothing, and the "
                     "fourth test is passed by default rather than earned - the test strip above says so "
                     "explicitly when there are no sells to prove."),
            numbers=mo.md("\n".join(_lines)),
        )
    sides
    return


@app.cell
def _(ui):
    ui.foot(
        """
        Everything on this page is read from `data/stocks.db`, read-only: the `suggestions` table (schema
        v8) and the forecasts and scores it points at. Nothing is written.

        The maths is **`scripts/stocks/forecaster/headline.py`** - `summarise`, `verdict`, `newey_west_se`
        and `Z80` - the same module the dashboard's Ledger page and `python scripts/stocks/forecast.py
        headline` call, so the figures here match both. The only thing this page adds is `recost`, which
        rebuilds each row at a different cost from the stored cost-free window return; at the stored
        assumption it reproduces the stored figure to within a rounding error, printed above the stance
        chart as the check.

        The bar being applied is OBJECTIVE.md's "Done when" for a hold length. The fifth of those tests, the
        placebo run, is not on this page: `tools/stocks_placebo.py` is the only thing that can check it,
        because it has to re-issue the forecasts.
        """,
        terms=("edge", "exposure", "independent trades", "bps", "Newey-West", "no-trade", "walk-forward"),
        see_also=("results/ledger", "results/what_if", "models/ranking"),
    )
    return


if __name__ == "__main__":
    app.run()
