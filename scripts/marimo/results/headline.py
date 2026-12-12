# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/results/headline.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/results/headline.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): the stored suggestions (schema v8) and the
# forecasts and scores they point at. Writes nothing. The maths is forecaster/headline.py, the same module
# the dashboard's Ledger page and `forecast.py headline` use, so the numbers match them.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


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

    return config, db, go, headline, mo, np, q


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
def _(mo):
    mo.accordion({
        "Why cash is the thing to beat, and buy-and-hold is not": mo.md(
            """
            The default stance is cash: you cannot assume you already own the stock, so a hold makes exactly
            £0 and loses nothing. That makes cash the floor every hold length has to clear.

            Buy-and-hold is shown but not judged. The rule is in the market on a minority of days, so in a
            rising market owning the stock all the time wins whatever the timing is like. Beating it is not
            what the suggestions are for; it is the opportunity cost of sitting in cash, worth seeing and not
            worth failing against.
            """
        ),
        "Why a random timer in the market as often is the yardstick": mo.md(
            """
            A buy earns exactly what owning the stock over that window earns, less the cost. So in a rising
            market a rule can look good simply by being long sometimes, with no timing skill at all. The
            yardstick removes that: it is in the market on the same share of days as the rule, in the same
            long and short mix, but knows nothing about **when**. It earns the drift in proportion to the
            time spent in the market and pays the same costs.

            The difference, **edge**, is what is left when drift and cost are taken out: timing skill. It is
            zero in expectation for a rule with no skill, however bullish its mix, which is exactly what the
            placebo run's skill-free models should show up as.
            """
        ),
    })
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
    _labels = {"replay (the walk-forward replay of the champion rule)": "replay",
               "live (the nightly run's own suggestions)": "live"}
    if problem:
        source = None
        pick_source = mo.callout(mo.md(problem), kind="warn")
    else:
        _have = {k: v for k, v in _labels.items() if v in sources}
        source = mo.ui.dropdown(_have, value=list(_have)[0], label="Suggestions from")
        pick_source = source
    pick_source
    return (source,)


@app.cell
def _(config, headline, mo, problem, source, stored):
    # The headline as stored: every hold length at the cost assumption the rows were scored with.
    if problem:
        overview = mo.md("")
    else:
        _all = [headline.summarise(stored[source.value][h], h) for h in sorted(stored[source.value])]

        def _pc(v, digits=2):
            return "-" if v is None else f"{100 * v:+.{digits}f}"

        _lines = ["| Hold | In market | Followed | Buy & hold | Same-exposure timer | Edge | 80% interval | "
                  "Followed (£) | Independent trades | Verdict |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for _r in _all:
            _iv = "-" if _r["edge_lo"] is None else f"{_pc(_r['edge_lo'])} to {_pc(_r['edge_hi'])}"
            _lines.append(
                f"| {_r['hold']} day{'s' if _r['hold'] != 1 else ''} | {_r['exposure']:.0%} | "
                f"{_pc(_r['followed'])} | {_pc(_r['buy_hold'])} | {_pc(_r['matched'])} | **{_pc(_r['edge'])}** | "
                f"{_iv} | {_r['followed_gbp']:+.2f} | {_r['independent']} | "
                f"{'**meets the four tests**' if _r['verdict'] else 'no'} |")
        overview = mo.vstack([
            mo.md(f"## Every hold length, as stored ({source.value})"),
            mo.md("\n".join(_lines)),
            mo.md(f"Shares are % of the £{config.STAKE_GBP:g} stake **per suggestion**, net of the "
                  f"{config.COST_BPS:g} bps cost the rows were scored with. A hold earns 0, which is cash. "
                  "Buy-and-hold owns the stock over the same windows and pays no repeat cost. The edge is "
                  "followed minus the same-exposure timer, and its interval allows for overlapping windows."),
            mo.md("The fifth test of OBJECTIVE.md's \"Done when\" (luck alone crowns about one lucky pair in "
                  "50) is a property of the champion rule, not of a hold length: `tools/stocks_placebo.py` "
                  "checks it, and no notebook can, because a placebo run has to re-issue the forecasts."),
        ])
    overview
    return


@app.cell
def _(mo, problem, source, stored):
    if problem:
        hold = None
        pick_hold = mo.md("")
    else:
        _holds = sorted(stored[source.value])
        hold = mo.ui.dropdown({f"{h} day{'s' if h != 1 else ''}": h for h in _holds},
                              value=f"{_holds[-1]} day{'s' if _holds[-1] != 1 else ''}", label="Take apart")
        pick_hold = mo.md("## One hold length, taken apart")
    mo.vstack([pick_hold, hold]) if hold is not None else pick_hold
    return (hold,)


@app.cell
def _(config, mo):
    cost = mo.ui.radio({"0 bps (free)": 0.0, f"{config.COST_BPS:g} bps (the stored assumption)": config.COST_BPS,
                        "30 bps": 30.0}, value=f"{config.COST_BPS:g} bps (the stored assumption)",
                       label="Cost per trade", inline=True)
    drop_sells = mo.ui.checkbox(label="Treat every sell as a hold (buys only)")
    mo.hstack([cost, drop_sells], justify="start", gap=2)
    return cost, drop_sells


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
    # The chosen hold length at the chosen cost. At the stored cost with sells kept this reproduces the row
    # in the table above exactly, which is the check that the rebuild is faithful.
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
def _(check, config, cost, drop_sells, go, mo, problem, shown):
    if problem:
        levels = mo.md("")
    else:
        _names = ["cash (a hold)", "followed", "same-exposure timer", "always-long", "buy & hold"]
        _vals = [0.0, shown["followed"], shown["matched"], shown["long"], shown["buy_hold"]]
        _fig = go.Figure(go.Bar(x=_names, y=[100 * (v or 0) for v in _vals],
                                text=[f"{100 * (v or 0):+.2f}%" for v in _vals], textposition="outside"))
        _fig.update_layout(height=340, margin={"t": 20}, yaxis_title="% of the stake per suggestion")
        _edge = go.Figure(go.Bar(
            x=["edge (followed - same-exposure timer)"], y=[100 * (shown["edge"] or 0)],
            error_y={"type": "data", "symmetric": False,
                     "array": [100 * ((shown["edge_hi"] or 0) - (shown["edge"] or 0))],
                     "arrayminus": [100 * ((shown["edge"] or 0) - (shown["edge_lo"] or 0))]}, width=[0.35]))
        _edge.add_hline(y=0, line_dash="dot")
        _edge.update_layout(height=300, margin={"t": 20}, yaxis_title="% of the stake per suggestion, 80% interval")
        _mix = (f"{shown['buys']} buys and {shown['sells']} sells out of {shown['n']} suggestions on "
                f"{shown['days']} issue days: in the market on **{shown['exposure']:.0%}** of them.")
        _note = (f"At {cost.value:g} bps a trade" + (", sells treated as holds" if drop_sells.value else "")
                 + f", £{config.STAKE_GBP:g} a suggestion. Rebuilt from the stored window returns: at the "
                 + f"stored {config.COST_BPS:g} bps it reproduces the table above to "
                 + f"{100 * check:.4f}% of the stake.")
        levels = mo.vstack([
            mo.md(f"### What each stance earned, {shown['hold']} day hold\n\n{_note}"), _fig,
            mo.md(_mix + " The timer bar is that same exposure applied to the window returns with no timing: "
                  "it is what the market handed over, and the gap above it is all that is left to call skill."),
            _edge,
        ])
    levels
    return


@app.cell
def _(config, headline, mo, np, problem, shown):
    # The four tests of OBJECTIVE.md's "Done when", with the number behind each.
    if problem:
        tests = mo.md("")
    else:
        _ok, _fails = headline.verdict(shown)
        _f = " ".join(_fails)
        _rows = [
            ("above cash", f"followed {100 * (shown['followed'] or 0):+.2f}% a suggestion",
             (shown["followed"] or 0) > 0),
            ("above a random timer in the market as often, clear of zero",
             f"edge {100 * (shown['edge'] or 0):+.2f}%, 80% interval "
             + ("-" if shown["edge_lo"] is None else
                f"{100 * shown['edge_lo']:+.2f} to {100 * shown['edge_hi']:+.2f}"),
             (shown["edge"] or 0) > 0 and (shown["edge_lo"] or 0) > 0),
            (f"at least {config.HEADLINE_MIN_TRADES} independent trades",
             f"{shown['independent']} that could be taken one after another, "
             f"from {shown['buys'] + shown['sells']} calls", shown["independent"] >= config.HEADLINE_MIN_TRADES),
            ("the sells earn on their own",
             "no sells to prove" if not shown["sells"] else
             f"{100 * shown['sell_mean']:+.2f}% each over {shown['sells']} sells",
             not shown["sells"] or shown["sell_mean"] > 0),
        ]
        _lines = ["| Test | What it comes to | |", "|---|---|---|"]
        for _name, _detail, _pass in _rows:
            _lines.append(f"| {_name} | {_detail} | {'**pass**' if _pass else 'fail'} |")
        _verdict = ("**This hold length meets the four tests.**" if _ok else
                    "**Not met:** " + "; ".join(_fails) + ".")
        tests = mo.vstack([
            mo.md("### The four tests"), mo.md("\n".join(_lines)),
            mo.callout(mo.md(_verdict + " A verdict here is about this cost assumption and these stored "
                             "suggestions only; the fifth test needs the placebo run."),
                       kind="success" if _ok else "warn"),
            mo.md(f"Independent trades matter because a suggestion is issued every day: at a "
                  f"{shown['hold']} day hold, neighbouring calls on the same stock share up to "
                  f"{shown['hold'] - 1} day(s) of the same price move, so counting all "
                  f"{shown['buys'] + shown['sells']} of them as evidence would be counting the same days "
                  f"{max(1, int(np.ceil((shown['buys'] + shown['sells']) / max(shown['independent'], 1))))} "
                  f"times over."),
        ])
    tests
    return


@app.cell
def _(cost, drop_sells, go, headline, hold, mo, np, picked, problem, recost, shown):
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
                                    name="cumulative edge", line={"color": "#444"}))
        _fig.add_hline(y=0, line_dash="dot")
        _fig.update_layout(height=340, margin={"t": 20},
                           yaxis_title="cumulative edge, % of stake (sum of daily averages)")
        _ratio = _se_nw / _se_iid if _se_iid and not np.isnan(_se_iid) else float("nan")
        interval = mo.vstack([
            mo.md("### Why the interval is that wide"),
            mo.md(f"Each issue day's suggestions are averaged across the stocks into one number, the day's "
                  f"edge, and the {len(_series)} of them are the only independent-ish sample there is. Their "
                  f"running total is the line: a steady climb is an edge, a single step is one lucky week."),
            _fig,
            mo.md(f"| Standard error of the mean daily edge | % of stake | Implied 80% interval |\n|---|---|---|\n"
                  f"| treating days as independent (too narrow) | {100 * _se_iid:.3f} | "
                  f"{100 * (np.mean(_series) - headline.Z80 * _se_iid):+.2f} to "
                  f"{100 * (np.mean(_series) + headline.Z80 * _se_iid):+.2f} |\n"
                  f"| Newey-West over {_h} day(s), which is what is used | {100 * _se_nw:.3f} | "
                  f"{100 * (np.mean(_series) - headline.Z80 * _se_nw):+.2f} to "
                  f"{100 * (np.mean(_series) + headline.Z80 * _se_nw):+.2f} |"),
            mo.md(f"The honest error is **{_ratio:.2f}x** the naive one here, so the interval is that much "
                  f"wider. Overlapping windows and stocks that move together make neighbouring days tell the "
                  f"same story, and an interval that ignores them finds an edge far too easily."),
            mo.md(f"The average daily edge is {100 * float(np.mean(_series)):+.3f}% against the "
                  f"{100 * (shown['edge'] or 0):+.3f}% in the chart above: the first weights every issue day "
                  f"the same, the second every suggestion, and they differ only where a stock had no bar to "
                  f"score on some day."),
        ])
    interval
    return


@app.cell
def _(cost, drop_sells, headline, hold, mo, picked, problem, recost, shown):
    # Buys against sells: a buy can only earn what owning the stock earns, so the sells and the holds are
    # where a timing edge has to come from.
    if problem:
        sides = mo.md("")
    else:
        _rows = recost(picked, cost.value, drop_sells.value)
        _lines = ["| Call | Count | Mean per call | Total (£) |", "|---|---|---|---|"]
        for _a in ("buy", "sell", "hold"):
            _got = [r for r in _rows if r["action"] == _a]
            if not _got:
                continue
            _mean = sum(r["followed"] for r in _got) / len(_got)
            _lines.append(f"| {_a} | {len(_got)} | {100 * _mean:+.2f}% | "
                          f"{sum(r['followed_gbp'] for r in _got):+.2f} |")
        _no_sells = headline.summarise(recost(picked, cost.value, True), hold.value)
        _delta = (_no_sells["edge"] or 0) - (shown["edge"] or 0)
        sides = mo.vstack([
            mo.md("### Where the money came from"), mo.md("\n".join(_lines)),
            mo.md(f"A buy earns the window's own return less the cost, the same as always-long, so the buys "
                  f"cannot by themselves beat a timer with the same exposure: only well-timed sells, and "
                  f"holds that dodge a fall, can. Dropping every sell moves the edge by "
                  f"**{100 * _delta:+.2f}%** of the stake a suggestion"
                  + (" (already dropped above)." if drop_sells.value else ".")),
        ])
    sides
    return


@app.cell
def _(mo):
    mo.md("""
    ## What this measure does and does not tell you

    **It tells you**

    - What following the suggestions would have earned, at a stake and a cost you can change here, against
      the only fair yardstick: the same exposure with no timing.
    - How much of that is evidence rather than noise, with overlap paid for honestly.
    - Which of the four tests a hold length fails, and by how much, so a change can be aimed at the right one.

    **It does not tell you**

    - *That a champion is real.* The replay picks the model by looking at the same history it is scored on.
      Only the live ledger, and the placebo run for the rule itself, settle that.
    - *A portfolio return.* Suggestions overlap in time and the stocks move together, so the pounds column is
      a sum of separate £10 bets, not what an account would have done.
    - *That costs are right.* 10 bps is an assumption; the toggle shows how much the answer leans on it. One
      checked Trading 212 round trip would settle it for the 1 and 2 day holds, where it decides the answer.
    - *Anything about stocks outside the watchlist,* which was picked by hand after the fact, or about days
      the collector missed.
    - *What slippage, gaps and currency do.* Every trade opens at the issue day's close and shuts at the
      target close, in pounds, with no spread beyond the flat cost.
    """)
    return


if __name__ == "__main__":
    app.run()
