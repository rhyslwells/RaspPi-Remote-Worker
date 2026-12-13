# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/evidence/sample_size.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/evidence/sample_size.py
#   All of them, as the Pi does:  python tools/dev.py notebooks
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path). The maths is in
# scripts/stocks/explore.py. Part 1 needs no forecasts, part 2 needs scored forecasts.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="How long until we can tell?",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import plotly.graph_objects as go

    # The notebooks live in scripts/marimo/<folder>/; shared code (utils/, stocks/) is two levels up.
    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks import explore
    from stocks.collector import config, db
    from utils import notebook_ui as ui

    return config, db, explore, go, mo, np, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: how long until we can tell?

    Consecutive daily forecasts overlap, so 100 scored trades are nowhere near 100 independent
    samples. This page works out how many independent trades - and so how many months - it takes to
    tell a real edge from luck, then puts honest error bars on the models scored so far. It is the
    page that decides whether any other page is ready to be believed. Read only.
    """)
    return


@app.cell
def _(config, db, explore, np):
    # Typical single-day volatility of the stocks we hold, to seed the slider. Falls back to 1.5%.
    default_vol = 1.5
    have_db = config.DB_PATH.exists()
    if have_db:
        _conn = db.connect_ro()
        try:
            _syms = [r[0] for r in _conn.execute(
                "SELECT symbol FROM bars_1d GROUP BY symbol HAVING COUNT(*) >= 120")]
            _vols = [float(np.std(explore.log_returns(explore.load_closes(_conn, s)[1]), ddof=1))
                     for s in _syms]
            if _vols:
                default_vol = round(float(np.median(_vols)) * 100, 1)
        except Exception:
            pass
        finally:
            _conn.close()
    return default_vol, have_db


@app.cell
def _(config, db, have_db):
    # Part 2 data: every scored daily trade, plus the always-long result for the same windows.
    # Both come from forecast_evals, so nothing here is recomputed or invented.
    scored = []
    problem2 = None
    if not have_db:
        problem2 = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            scored = [
                dict(r)
                for r in _conn.execute(
                    "SELECT f.symbol, f.model, f.horizon_bars AS h, "
                    "substr(f.issued_at, 1, 10) AS day, e.pnl_gbp, "
                    "e.baseline_long_pnl_gbp AS long_pnl, e.stake_gbp, e.status "
                    "FROM forecast_evals e JOIN forecasts f ON f.id = e.forecast_id "
                    "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade') "
                    "ORDER BY f.issued_at"
                )
            ]
        except Exception as exc:
            problem2 = f"Could not read the scored forecasts: {exc}"
        finally:
            _conn.close()
        if not scored and problem2 is None:
            problem2 = "No scored daily forecasts yet (run stocks_forecast backtest or run)."
    return problem2, scored


@app.cell
def _(default_vol, mo, problem2, scored):
    # Every control in one row, so there is a single place to change what the page assumes.
    vol = mo.ui.slider(0.5, 4.0, step=0.1, value=min(max(default_vol, 0.5), 4.0),
                       label="Daily volatility (%)")
    stocks_n = mo.ui.slider(1, 10, step=1, value=3, label="Roughly independent stocks")
    if problem2:
        hold = None
        controls = mo.vstack([mo.hstack([vol, stocks_n], justify="start", wrap=True),
                              mo.callout(mo.md(problem2), kind="warn")])
    else:
        _hs = sorted({x["h"] for x in scored})
        hold = mo.ui.dropdown(options={f"{h} days": h for h in _hs},
                              value=f"{_hs[0]} days", label="Scored hold")
        controls = mo.hstack([vol, stocks_n, hold], justify="start", wrap=True)
    controls
    return hold, stocks_n, vol


@app.cell
def _(config, explore, mo, np, stocks_n, ui, vol):
    # The page's own question, answered at the top: how long is the wait?
    _edge = 20
    horizons = list(config.DAILY_HORIZONS)
    needed = {h: explore.required_trades(_edge, vol.value * 100 * np.sqrt(h)) for h in horizons}
    months = {h: needed[h] / (stocks_n.value * 21 / h) for h in horizons}
    _fast = min(horizons, key=lambda h: months[h])
    _slow = max(horizons, key=lambda h: months[h])
    def _span(m):
        """Months, with years alongside once the figure stops being imaginable."""
        return f"{m:,.0f} months" if m < 36 else f"{m / 12:,.0f} years"

    answer = ui.answer(
        "good" if months[_fast] <= 12 else ("warn" if months[_fast] <= 36 else "bad"),
        f"Proving a real {_edge} bps edge takes about {_span(months[_fast])} at the "
        f"{_fast} day hold, rising to {_span(months[_slow])} at the {_slow} day hold, with "
        f"{stocks_n.value} independent stock(s) at {vol.value}% daily volatility",
        "95% confidence and 80% power, at a 20 bps edge")
    answer
    return horizons, months, needed


@app.cell
def _(config, ui):
    ui.about(
        f"""
        **The question.** The champion rule picks a winner from its scored trades. How many trades -
        and so how many months - does it take before that winner means something rather than luck?

        **The decision it informs.** How long to wait before trusting a winner or acting on
        Suggestions, and whether a model has earned trust yet. Until the wait in the answer above has
        passed, a champion is a candidate rather than a result.

        **Part 1 needs no forecasts at all.** It is arithmetic about noise: set the two sliders to
        match the stocks you hold and it gives the months of data needed to see a given real edge, at
        each hold length. Use it to decide what is even worth measuring.

        **Part 2 uses the forecasts scored so far** and puts an honest range on each model's average
        gain per trade. A range entirely above zero *and* above always-long is evidence. A range that
        straddles zero means **too early to tell**, which is not the same as *no edge* - this is the
        single most important distinction on the page.

        **Why overlapping trades are the whole problem.** With daily forecasts held for h days,
        neighbouring forecasts share h-1 days of the same price movement. So one stock's
        {config.MIN_SAMPLE} trades - the champion rule's minimum - are worth about
        **{config.MIN_SAMPLE}/h independent ones**: roughly {config.MIN_SAMPLE // 2} at 2 days,
        {config.MIN_SAMPLE // 5} at 5 days, and {config.MIN_SAMPLE // 21} at 21 days. That last
        figure is the uncomfortable one: at a 21 day hold the minimum sample is a handful of real
        observations.

        **Why more stocks help less than you would hope.** Stocks fall on the same days. Ten stocks
        are nowhere near ten independent sources, which is why the slider asks for *roughly
        independent* stocks rather than a count - and why setting it above three or four is
        optimistic for a watchlist of large US and UK names.

        **Costs are already inside the edge.** The figures are net gain per trade, after the
        {config.COST_BPS:.0f} bps the system assumes. A 20 bps edge means 20 bps *after* costs.

        **The limit to keep in mind.** Part 1 assumes returns are independent between
        non-overlapping windows and roughly normal. Real returns have fat tails, so if anything these
        waits are optimistic.
        """
    )
    return


@app.cell
def _(config, explore, go, horizons, mo, months, np, stocks_n, ui, vol):
    # Part 1. Months needed to detect a net edge, per hold length (a trade over h days takes h
    # days). sigma of one h-day trade, in bps: daily vol * sqrt(h). Trades per month per stock:
    # 21 / h non-overlapping. Several stocks help, but they move together, so the slider counts
    # only roughly independent ones.
    _edges = np.arange(5, 101, 5)
    _fig = go.Figure()
    for _i, _h in enumerate(horizons):
        _sigma = vol.value * 100 * np.sqrt(_h)
        _per_month = stocks_n.value * 21 / _h
        _fig.add_trace(go.Scatter(
            x=_edges, y=[explore.required_trades(e, _sigma) / _per_month for e in _edges],
            mode="lines", name=f"{_h} day hold",
            line=dict(color=ui.colour_for(_i), width=2),
            hovertemplate=f"{_h} day hold<br>%{{x:.0f}} bps edge<br>%{{y:,.1f}} "
                          f"months<extra></extra>"))
    _fig.add_hline(y=12, line_dash="dot", line_color=ui.BASELINE, annotation_text="1 year")
    _fig.update_layout(xaxis_title="true net edge per trade (bps of stake, after costs)",
                       yaxis_title="months needed (log scale)", yaxis_type="log")
    _fast = min(horizons, key=lambda h: months[h])
    wait = ui.section(
        "1. How much data does an edge need?",
        ui.figure(_fig, height=380),
        verdict=ui.badge("good" if months[_fast] <= 12 else
                         ("warn" if months[_fast] <= 36 else "bad"),
                         f"At a 20 bps edge the quickest answer comes from the {_fast} day hold, in "
                         f"about {months[_fast]:,.0f} months; the slowest needs "
                         f"{max(months.values()) / 12:,.0f} years",
                         "12 months or less to a provable edge"),
        how_to_read=(
            "One line per hold length: how many months of forecasts it takes to prove an edge of a "
            "given size, at 95% confidence and 80% power. The dotted line is one year. **The axis "
            "is logarithmic**, so a line that looks gently sloped is in fact falling very steeply - "
            "halving the edge roughly quadruples the wait.\n\n"
            "Read it right to left. A large edge, far right, is provable quickly by anyone. The "
            "interesting region is the left-hand end, where the edges plausible for daily stock "
            "forecasting live, and where the wait becomes years. Longer holds sit higher because "
            "they suffer twice: bigger swings per trade *and* fewer trades per month."),
        good=("The lines crossing the one-year mark somewhere in the right half of the chart. That "
              "would mean an edge of a size worth having could be confirmed within a year of "
              "collecting, which makes the whole exercise measurable on a human timescale."),
        bad=("Every line still above the dotted year line at the far right of the chart. The "
             "implication is uncomfortable but worth facing: even a large edge could not be proven "
             "within a year with this volatility and this few independent stocks, so no amount of "
             "staring at the other pages will settle the question."),
        unclear=("Nothing here is uncertain - it is arithmetic, not an estimate. What *is* uncertain "
                 "is the two slider values you fed it. The independent-stocks slider is the one to "
                 "distrust: stocks move together, so a number above three or four is optimistic."),
    )
    wait
    return


@app.cell
def _(config, go, horizons, mo, months, needed, stocks_n, ui, vol):
    # Conversion: the three-column "trades needed" table becomes a bar by hold, because the
    # question is a comparison between holds and the ratios are large.
    _labels = [f"{h} d" for h in horizons]
    _fig = go.Figure(go.Bar(
        x=_labels, y=[needed[h] for h in horizons], marker_color=ui.PALETTE[0],
        customdata=[months[h] for h in horizons],
        hovertemplate="%{x} hold<br>%{y:,.0f} independent trades"
                      "<br>%{customdata:,.1f} months<extra></extra>"))
    _fig.add_hline(y=config.MIN_SAMPLE, line_color=ui.BASELINE, line_dash="dot",
                   annotation_text=f"the rule's minimum of {config.MIN_SAMPLE}",
                   annotation_position="top left")
    _fig.update_layout(xaxis_title="hold length",
                       yaxis_title="independent trades needed (log scale)", yaxis_type="log")
    _over = [h for h in horizons if needed[h] > config.MIN_SAMPLE]
    _lines = ["| Hold | Independent trades needed | Months (at this many stocks) |", "|---|---|---|"]
    for _h in horizons:
        _lines.append(f"| {_h}d | {needed[_h]:,.0f} | {months[_h]:,.1f} |")
    trades = ui.section(
        "1b. How that compares with the rule's own minimum",
        ui.figure(_fig, height=320, legend=False),
        verdict=ui.badge("bad" if len(_over) == len(horizons) else
                         ("warn" if _over else "good"),
                         f"At a 20 bps edge, {len(_over)} of {len(horizons)} holds need more "
                         f"independent trades than the rule's minimum of {config.MIN_SAMPLE}",
                         f"the champion rule's minimum of {config.MIN_SAMPLE} trades"),
        how_to_read=(
            f"The same calculation as above, fixed at a 20 bps edge, against the "
            f"{config.MIN_SAMPLE} scored trades the champion rule actually demands (the dotted "
            f"line). The scale is logarithmic because the longest hold needs orders of magnitude "
            f"more than the shortest.\n\n"
            f"The comparison is the point. The rule counts **scored** trades, which overlap; this "
            f"chart counts **independent** ones. A bar above the dotted line is a hold where "
            f"clearing the rule's minimum is not nearly the same as having proved anything - and "
            f"the gap is the margin by which the rule is permissive."),
        good=("Bars at or below the dotted line. The champion rule's minimum would then be a "
              "genuine statistical bar rather than a convention, and a model that clears it would "
              "have earned the title on evidence."),
        bad=(f"Every bar far above the dotted line, the longest hold worst. That says the rule's "
             f"{config.MIN_SAMPLE} trades are a practical floor rather than proof, and it is why "
             f"*why this model* carries its own luck check: clearing the minimum and beating luck "
             f"are different tests, and only the second one settles anything."),
        unclear=("The bars move with both sliders, so read them as an order of magnitude rather "
                 "than a target. What does not move is the ranking: the shortest hold always needs "
                 "the fewest independent trades, because it produces the most of them per month."),
        numbers=mo.md(f"At a **20 bps** net edge per trade, {vol.value}% daily volatility and "
                      f"{stocks_n.value} roughly independent stock(s):\n\n" + "\n".join(_lines)),
    )
    trades
    return


@app.cell
def _(explore, go, hold, mo, np, problem2, scored, ui):
    if problem2:
        part2 = mo.md("")
    else:
        _h = hold.value
        _rows = [x for x in scored if x["h"] == _h]

        def _by_day(sel, key):
            """Mean net return per trade, in bps of stake, for each issue day (time order)."""
            _days = {}
            for x in sel:
                _days.setdefault(x["day"], []).append(x[key] / x["stake_gbp"] * 1e4)
            return np.array([np.mean(v) for _, v in sorted(_days.items())])

        _models = sorted({x["model"] for x in _rows})
        _entries = []
        for _m in _models:
            _trades = [x for x in _rows if x["model"] == _m and x["status"] == "scored"]
            if not _trades:
                continue
            _series = _by_day(_trades, "pnl_gbp")
            _mean, _lo, _hi = explore.block_bootstrap_ci(_series, block=_h)
            _entries.append((_m, len(_trades), len(_series), _mean, _lo, _hi))
        # Always-long over the same windows: one value per stock per day, whichever model carried it.
        _long = {}
        for _x in _rows:
            _long[(_x["symbol"], _x["day"])] = _x
        _series = _by_day(list(_long.values()), "long_pnl")
        if len(_series):
            _mean, _lo, _hi = explore.block_bootstrap_ci(_series, block=_h)
            _entries.append(("always-long", len(_long), len(_series), _mean, _lo, _hi))

        if not _entries:
            part2 = ui.missing("No model has made a scored trade at this hold length yet.")
        else:
            _entries.sort(key=lambda e: e[3])
            _is_base = [e[0] == "always-long" for e in _entries]
            _fig = go.Figure(go.Scatter(
                x=[e[3] for e in _entries], y=[e[0] for e in _entries], mode="markers",
                showlegend=False,
                marker=dict(size=12,
                            color=[ui.BASELINE if b else ui.PALETTE[0] for b in _is_base]),
                error_x=dict(type="data", symmetric=False,
                             array=[e[5] - e[3] for e in _entries],
                             arrayminus=[e[3] - e[4] for e in _entries],
                             color=ui.AXIS, thickness=2),
                customdata=[(e[1], e[2]) for e in _entries],
                hovertemplate="<b>%{y}</b><br>%{x:+.1f} bps a trade"
                              "<br>%{customdata[0]} scored trades on %{customdata[1]} "
                              "days<extra></extra>"))
            _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
            _fig.update_layout(xaxis_title="net per trade, bps of stake after costs")
            _lines = ["| Model | Scored trades | Days with trades | Mean (bps) | 95% range (bps) "
                      "| Clear of zero? |", "|---|---|---|---|---|---|"]
            for _m, _n, _d, _mean, _lo, _hi in sorted(_entries, key=lambda e: -e[3]):
                _clear = "yes" if _lo > 0 else ("clearly negative" if _hi < 0 else "no")
                _lines.append(f"| {_m} | {_n} | {_d} | {_mean:+.1f} | {_lo:+.1f} to {_hi:+.1f} "
                              f"| {_clear} |")
            _clear_models = [e[0] for e in _entries if e[0] != "always-long" and e[4] > 0]
            _widest = max(_entries, key=lambda e: e[5] - e[4])
            part2 = ui.section(
                f"2. What the scored forecasts say so far, {_h} day hold",
                ui.figure(_fig, height=120 + 46 * len(_entries), legend=False),
                verdict=ui.badge("good" if _clear_models else "warn",
                                 f"{', '.join(_clear_models)} clear of zero on the full range"
                                 if _clear_models else
                                 f"No model's range is clear of zero; the widest spans "
                                 f"{_widest[5] - _widest[4]:,.0f} bps",
                                 "a 95% range above zero"),
                how_to_read=(
                    "Per-day average net gain per trade, resampled in blocks of the hold length so "
                    "that overlapping trades and stocks moving together are not counted as "
                    "independent evidence. The **grey row is always-long**: simply buying the same "
                    "stocks over the same windows.\n\n"
                    "A model is interesting only if its bar sits clear of zero **and** clear of "
                    "always-long's bar. Compare the *width* of these bars with the chart in part 1 "
                    "to see how much longer the wait would be - that comparison is the reason both "
                    "parts live on one page."),
                good=("A blue bar entirely right of the dotted zero line and right of the grey "
                      "always-long bar. That is evidence rather than a ranking, and the only "
                      "configuration on this page that justifies staking more - though it is worth "
                      "checking again on newer forecasts before doing so."),
                bad=("The grey always-long bar further right than every blue one. The models are "
                     "then being beaten by simply buying and holding, and the costs and the "
                     "machinery have bought nothing. A blue bar entirely left of zero is cleaner "
                     "news in a sense: a model that reliably loses is at least measurable."),
                unclear=("Every bar straddling the dotted line, which is the current state. This "
                         "means **too early to tell**, not *no edge* - the single most important "
                         "distinction on this page. Part 1 says how much longer; the honest "
                         "response is to keep collecting rather than to pick the top row."),
                numbers=mo.md("\n".join(_lines)),
            )
    part2
    return


@app.cell
def _(config, ui):
    ui.foot(
        f"""
        Part 1 reads nothing but the volatility seed: the median daily return standard deviation
        across stocks with at least 120 daily bars in `data/stocks.db`. The sample-size maths is
        `explore.required_trades`, a two-sided test at 95% confidence and 80% power.

        Part 2 reads `data/stocks.db` read-only: every daily forecast with a scored or no-trade eval.
        Both the model figures and always-long come from `forecast_evals`
        (`baseline_long_pnl_gbp`), so nothing on this page is recomputed or invented. Ranges are
        moving-block bootstraps at 95% over per-day averages, blocks the length of the hold.

        Costs {config.COST_BPS:.0f} bps a trade, already inside every figure. The champion rule's
        own minimum is {config.MIN_SAMPLE} scored trades.
        """,
        terms=("edge", "bps", "block bootstrap", "independent trades", "no-trade", "champion"),
        see_also=("evidence/predictability", "results/headline", "models/ranking"),
    )
    return


if __name__ == "__main__":
    app.run()
