# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/evidence/predictability.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/evidence/predictability.py
#   All of them, as the Pi does:  python tools/dev.py notebooks
#
# Reads daily bars from data/stocks.db read-only (STOCKS_DB overrides the path). The maths is
# in scripts/stocks/explore.py. Nothing is written, nothing is fitted for trading.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Is there any signal?",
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
    # Stocks: is there any signal?

    Before trusting a forecaster, ask whether daily closes carry anything to forecast at all.
    Autocorrelation, variance ratios and "does the last N days predict the next N" on the real bars -
    each one placed next to a shuffled-returns control that shows exactly what pure noise looks like.
    If the real line sits inside the noise, no model can do better than guessing "no change". Read only.
    """)
    return


@app.cell
def _(config, db):
    # Read-only. A missing database or too little history is a normal state on a fresh machine.
    MIN_BARS = 120
    available = []
    problem = None
    if not config.DB_PATH.exists():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            available = [
                (r[0], r[1])
                for r in _conn.execute(
                    "SELECT symbol, COUNT(*) FROM bars_1d GROUP BY symbol "
                    "HAVING COUNT(*) >= ? ORDER BY symbol", (MIN_BARS,),
                )
            ]
        except Exception as exc:
            problem = f"Could not read the daily bars: {exc}"
        finally:
            _conn.close()
        if not available and problem is None:
            problem = f"No stock has {MIN_BARS} daily bars yet (run stocks_collect backfill)."
    return available, problem


@app.cell
def _(available, mo, problem):
    if problem:
        symbol = window = horizon = None
        controls = mo.callout(mo.md(problem), kind="warn")
    else:
        symbol = mo.ui.dropdown(
            options={f"{s} ({n} days)": s for s, n in available},
            value=f"{available[0][0]} ({available[0][1]} days)", label="Stock")
        window = mo.ui.dropdown(
            options={"Last year": 252, "Last 2 years": 504, "Last 4 years": 1008,
                     "All history": 0},
            value="All history", label="History")
        horizon = mo.ui.dropdown(options={f"{h} days": h for h in (1, 2, 5, 10, 21)},
                                 value="5 days", label="Scatter horizon")
        controls = mo.hstack([symbol, window, horizon], justify="start", wrap=True)
    controls
    return horizon, symbol, window


@app.cell
def _(db, explore, np, problem, symbol, window):
    r = np.array([])
    dates = []
    if not problem:
        _conn = db.connect_ro()
        try:
            dates, _closes = explore.load_closes(_conn, symbol.value)
        finally:
            _conn.close()
        if window.value:
            dates, _closes = dates[-(window.value + 1):], _closes[-(window.value + 1):]
        r = explore.log_returns(_closes)
    return dates, r


@app.cell
def _(explore, np, problem, r):
    # Does the last h days predict the next h? Correlation against a shuffled-returns null.
    # Worked out here (no output) so the answer can sit at the top of the page.
    rows = []
    if not problem and len(r) >= 120:
        for _h in (1, 2, 5, 10, 21):
            _corr = explore.past_future_corr(r, _h)
            _null = explore.shuffle_null(r, lambda x, h=_h: explore.past_future_corr(x, h), n=300)
            _lo, _hi = np.quantile(_null, [0.025, 0.975])
            _hit = explore.momentum_hit_stats(r, _h)
            rows.append({"h": _h, "corr": _corr, "lo": float(_lo), "hi": float(_hi),
                         "p": explore.empirical_p(_corr, _null), **_hit})
    return (rows,)


@app.cell
def _(mo, problem, rows, symbol, ui):
    # The page's own question, answered above the charts.
    if problem or not rows:
        answer = mo.md("")
    else:
        _rule = "a correlation outside the shuffled-noise 95% range"
        _hits = [x for x in rows if x["p"] < 0.05]
        if _hits:
            _what = ", ".join(
                f"{x['h']}d ({'moves continue' if x['corr'] > 0 else 'moves reverse'})"
                for x in _hits)
            # Five holds tested, so about one crossing 5% is what luck alone delivers.
            answer = ui.answer(
                "good" if len(_hits) > 1 else "warn",
                f"{symbol.value}: past moves line up with future ones more than noise would at "
                f"{_what}. With 5 hold lengths tested, about one hit is expected by luck, so "
                + ("several hits together is worth following up"
                   if len(_hits) > 1 else "a single hit proves little"), _rule)
        else:
            answer = ui.answer("bad", f"{symbol.value}: no hold length stands out from noise, so "
                                      f"there is nothing here for a forecaster to find", _rule)
    answer
    return


@app.cell
def _(ui):
    ui.about(
        """
        **The question.** Is there any pattern in a stock's past daily moves that a forecaster could
        use? If not, no model can beat simply guessing "no change", and any model the champion rule
        crowns is probably lucky.

        **The decision it informs.** Whether to believe the Suggestions page at all, and whether
        heavier models are worth building. This page comes logically *before* every other stocks page:
        it asks whether the thing they all measure exists.

        **How every chart on this page works.** Each one sits next to what **pure noise** looks like.
        The dashed lines and shaded ranges are built from the same returns shuffled into a random
        order, thousands of times - so they are not a textbook threshold but this stock's own returns
        with the time order destroyed. A result inside them is indistinguishable from nothing.

        **What the three charts ask**

        1. *Autocorrelation* - does yesterday's move predict today's, and at what lag?
        2. *Variance ratio* - over a few days, do moves tend to continue (momentum, above 1) or
           reverse (mean reversion, below 1)?
        3. *Past against future* - does the last h days' return line up with the next h days'?

        **How to decide something repeats.** A signal is worth acting on only if it shows at the
        **same hold length, in the same direction, on most stocks, and in both halves of the
        history**. Change the History box and see whether it survives. A signal on one stock in one
        window is luck, and with five hold lengths tested per stock, about one will cross the 5% line
        by chance alone.

        **The limit to keep in mind.** Overlapping windows make the scatter in chart 3 look like far
        more evidence than it is: neighbouring dots share most of their returns. The cloud is dense
        because the windows overlap, not because the finding is strong.
        """
    )
    return


@app.cell
def _(dates, explore, go, mo, np, problem, r, symbol, ui):
    # 1. Autocorrelation of daily returns with the white-noise band.
    if problem:
        acf_view = mo.md("")
    elif len(r) < 60:
        acf_view = ui.missing("Not enough returns in this range: at least 60 are needed.")
    else:
        lags = list(range(1, 22))
        _acf = explore.autocorr(r, 21)
        _band = 1.96 / np.sqrt(len(r))
        _outside = [k for k, a in zip(lags, _acf) if abs(a) > _band]
        _fig = go.Figure(go.Bar(
            x=lags, y=_acf, name="autocorrelation",
            marker_color=[ui.PALETTE[0] if abs(a) > _band else ui.BASELINE for a in _acf],
            hovertemplate="lag %{x} days<br>correlation %{y:+.3f}<extra></extra>"))
        _fig.add_hline(y=_band, line_dash="dot", line_color=ui.BASELINE)
        _fig.add_hline(y=-_band, line_dash="dot", line_color=ui.BASELINE)
        # Keep the dotted band inside the chart even when every bar is tiny.
        _lim = max(_band * 1.3, float(np.max(np.abs(_acf))) * 1.1)
        _fig.update_layout(xaxis_title="lag (trading days)", yaxis_title="correlation",
                           yaxis_range=[-_lim, _lim])
        acf_view = ui.section(
            "1. Does yesterday's move predict today's?",
            ui.figure(_fig, height=300, legend=False),
            verdict=ui.badge("good" if len(_outside) > 2 else
                             ("warn" if _outside else "bad"),
                             f"{len(_outside)} of 21 lags reach outside the noise band"
                             + (f": {', '.join(map(str, _outside))}" if _outside else "")
                             + "; about 1 in 20 is expected by luck",
                             "outside the 95% band for pure noise"),
            how_to_read=(
                f"One bar per lag: the correlation between a day's return and the return that many "
                f"days earlier. The dotted lines are the 95% band for pure noise, and **bars inside "
                f"it are grey** because they say nothing. Blue bars reach outside it.\n\n"
                f"Expect about one lag in twenty to poke out by chance, so one or two blue bars is "
                f"the *null* result rather than a finding. {symbol.value} here: {len(r)} days, "
                f"{dates[0]} to {dates[-1]}."),
            good=("Several bars outside the band, at low lags, in a consistent direction - and still "
                  "there when you change the History box. Low lags matter most because they are the "
                  "ones a next-day forecast could actually use, and consistency across windows is "
                  "the only thing that separates a pattern from an accident."),
            bad=("Every bar grey and inside the band. Daily returns are then serially uncorrelated, "
                 "which is the textbook efficient-market result and means a forecaster has nothing "
                 "to work with from past returns alone. This is the usual, expected outcome on "
                 "large liquid stocks."),
            unclear=("One or two isolated blue bars at high lags. With 21 lags tested, that is "
                     "exactly what noise delivers; a lag-17 correlation also has no plausible "
                     "mechanism behind it, which is a good reason to distrust it even if it were "
                     "real."),
            numbers=mo.md(f"Lags outside the band: **{', '.join(map(str, _outside)) or 'none'}**. "
                          f"Band is ±{_band:.3f} (1.96/√{len(r)})."),
        )
    acf_view
    return


@app.cell
def _(explore, go, mo, np, problem, r, ui):
    # 2. Variance ratio with a shuffled-returns band.
    if problem or len(r) < 120:
        vr_view = mo.md("")
    else:
        qs = [2, 3, 5, 10, 15, 21]
        _obs = [explore.variance_ratio(r, q) for q in qs]
        _nulls = np.array([explore.shuffle_null(
            r, lambda x, q=q: explore.variance_ratio(x, q), n=200) for q in qs])
        _lo, _hi = np.quantile(_nulls, [0.025, 0.975], axis=1)
        _fig = go.Figure()
        # The noise band as a filled region: it is context, so it should recede, not compete.
        _fig.add_trace(go.Scatter(x=qs, y=_hi, mode="lines", name="what noise does",
                                  line=dict(width=0), hoverinfo="skip", showlegend=False))
        _fig.add_trace(go.Scatter(x=qs, y=_lo, mode="lines", name="what noise does",
                                  line=dict(width=0), fill="tonexty",
                                  fillcolor="rgba(128,128,128,0.22)", hoverinfo="skip"))
        _fig.add_trace(go.Scatter(x=qs, y=_obs, mode="lines+markers", name="this stock",
                                  line=dict(color=ui.PALETTE[0], width=2),
                                  marker=dict(size=9, color=ui.PALETTE[0]),
                                  hovertemplate="%{x} day window<br>variance ratio "
                                                "%{y:.3f}<extra></extra>"))
        _fig.add_hline(y=1, line_color=ui.BASELINE, line_dash="dot",
                       annotation_text="random walk", annotation_position="top left")
        _fig.update_layout(xaxis_title="window (trading days)",
                           yaxis_title="variance ratio (1 = random walk)")
        _out = [q for q, o, lo, hi in zip(qs, _obs, _lo, _hi) if o > hi or o < lo]
        _dir = ("continue" if np.mean(_obs) > 1 else "reverse")
        vr_view = ui.section(
            "2. Do moves continue or reverse over a few days?",
            ui.figure(_fig, height=330),
            verdict=ui.badge("good" if _out else "bad",
                             f"{len(_out)} of {len(qs)} windows fall outside what noise produces"
                             + (f": {', '.join(f'{q} d' for q in _out)}" if _out else "")
                             + f"; the line sits where moves {_dir}",
                             "outside the shuffled-noise 95% band"),
            how_to_read=(
                "The variance ratio compares the variance of q-day returns with q times the "
                "variance of one-day returns. **At exactly 1 the stock is a random walk.** Above 1, "
                "runs tend to continue (momentum); below 1, they tend to reverse (mean reversion).\n\n"
                "The grey band is what the *same returns shuffled* produce, so the question is not "
                "whether the blue line is above or below 1 - it will wander - but whether it leaves "
                "the band. Inside the band, the deviation from 1 is an artefact of this particular "
                "sample."),
            good=("The blue line clearly outside the grey band across several windows, and in the "
                  "same direction on other stocks. That would name both a hold length and a "
                  "strategy: above the band says ride the trend, below says trade the reversal."),
            bad=("The blue line inside the grey band at every window. The stock is then "
                 "indistinguishable from a random walk at these horizons, and neither a momentum "
                 "nor a reversal rule has anything to exploit."),
            unclear=("The line leaving the band only at the longest window. The longest windows have "
                     "the fewest non-overlapping observations behind them, so they are where the "
                     "estimate is weakest and where a spurious excursion is most likely."),
        )
    vr_view
    return


@app.cell
def _(go, mo, rows, ui):
    # 3. Conversion: the six-column table becomes a dot plot of the correlation against the
    # noise band, with the momentum hit rate against always-long in the numbers.
    if not rows:
        corr_view = mo.md("")
    else:
        _labels = [f"{x['h']} d" for x in rows]
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(
            x=[x["corr"] for x in rows], y=_labels, mode="markers", name="this stock",
            marker=dict(size=13,
                        color=[ui.PALETTE[0] if x["p"] < 0.05 else ui.BASELINE for x in rows]),
            error_x=dict(type="data", symmetric=False,
                         array=[x["hi"] - x["corr"] for x in rows],
                         arrayminus=[x["corr"] - x["lo"] for x in rows],
                         color="rgba(128,128,128,0.55)", thickness=10, width=0),
            customdata=[(x["p"], x["momentum_hit"] * 100, x["up_share"] * 100) for x in rows],
            hovertemplate="<b>%{y} hold</b><br>correlation %{x:+.3f}, p %{customdata[0]:.2f}"
                          "<br>momentum sign right %{customdata[1]:.0f}%"
                          "<br>window went up %{customdata[2]:.0f}%<extra></extra>"))
        _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
        _fig.update_layout(xaxis_title="correlation between the past h days and the next h days")
        _hits = [x for x in rows if x["p"] < 0.05]
        _beats = [x for x in rows if x["momentum_hit"] > x["up_share"]]
        _hit_names = ", ".join(f"{x['h']} d" for x in _hits)
        _lines = ["| Hold | Corr(past h, next h) | Noise 95% range | p | Momentum sign right "
                  "| Window went up |", "|---|---|---|---|---|---|"]
        for _x in rows:
            _flag = " **<-**" if _x["p"] < 0.05 else ""
            _lines.append(f"| {_x['h']}d | {_x['corr']:+.3f}{_flag} | {_x['lo']:+.3f} to "
                          f"{_x['hi']:+.3f} | {_x['p']:.2f} | {_x['momentum_hit']:.0%} | "
                          f"{_x['up_share']:.0%} |")
        corr_view = ui.section(
            "3. Does the last h days predict the next h?",
            ui.figure(_fig, height=120 + 46 * len(rows), legend=False),
            verdict=ui.badge("good" if len(_hits) > 1 else ("warn" if _hits else "bad"),
                             f"{len(_hits)} of {len(rows)} hold lengths beat the noise band"
                             + (f" ({_hit_names})" if _hits else "")
                             + f"; momentum's sign beats always-long at {len(_beats)} of "
                               f"{len(rows)}",
                             "outside the shuffled-noise 95% range"),
            how_to_read=(
                "One row per hold length. The dot is the correlation between the past h days' "
                "return and the next h days'; **the thick grey bar behind it is what noise "
                "produces**, not an uncertainty interval. A dot inside its own grey bar says "
                "nothing; a blue dot has reached outside.\n\n"
                "This is what the old `momentum_20` rule bet on. It is no longer issued - the ridge "
                "models use recent returns as three of their seven inputs instead. In the numbers "
                "below, *momentum sign right* is how often the sign of the past h days matched the "
                "next h, and *window went up* is what always-long would have scored over the same "
                "windows. A forecaster is only interesting if the first beats the second by more "
                "than noise, and on a rising market always-long is a high bar."),
            good=("Two or more blue dots at the same hold length when you change the History box, "
                  "with momentum's hit rate above always-long's at those holds. Both conditions "
                  "together would name a hold length worth trusting and a direction to trade it in."),
            bad=("Every dot grey and inside its bar, with momentum's sign below always-long. Past "
                 "returns carry nothing about future ones at any of these horizons, and simply "
                 "buying would have done better than acting on the sign."),
            unclear=("Exactly one blue dot. Five holds are tested here, so about one crossing the "
                     "5% line is what luck delivers - this is the single most common way to fool "
                     "yourself on this page. Check the other stocks before believing it."),
            numbers=mo.md("\n".join(_lines)),
        )
    corr_view
    return


@app.cell
def _(explore, go, horizon, mo, np, problem, r, ui):
    if problem or len(r) < 120:
        scatter_view = mo.md("")
    else:
        _past, _future = explore.past_future(r, horizon.value)
        _slope, _icpt = np.polyfit(_past, _future, 1)
        _xs = np.array([_past.min(), _past.max()])
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=_past * 100, y=_future * 100, mode="markers", name="days",
                                  marker=dict(size=5, opacity=0.4, color=ui.PALETTE[0]),
                                  hovertemplate="past %{x:+.2f}%<br>next %{y:+.2f}%<extra></extra>"))
        _fig.add_trace(go.Scatter(x=_xs * 100, y=(_slope * _xs + _icpt) * 100, mode="lines",
                                  name="fit", line=dict(color=ui.PALETTE[1], width=2),
                                  hoverinfo="skip"))
        _fig.add_hline(y=0, line_color=ui.BASELINE, line_dash="dot")
        _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
        _fig.update_layout(xaxis_title=f"past {horizon.value}d return (%)",
                           yaxis_title=f"next {horizon.value}d return (%)")
        scatter_view = ui.section(
            f"The same question as a cloud, at the {horizon.value} day hold",
            ui.figure(_fig, height=340, legend=False),
            verdict=ui.badge("unknown",
                             f"Fitted slope {_slope:+.3f}: a past 1% move goes with a next move of "
                             f"{_slope:+.2f}% on average",
                             "no threshold: chart 3 is the test, this is the picture"),
            how_to_read=(
                f"Each dot is one day: the previous {horizon.value} days' return across, the next "
                f"{horizon.value} days' up. The orange line is the least-squares fit, and its slope "
                f"is the same quantity chart 3 tested - shown here so you can see the data behind "
                f"the number.\n\n"
                f"**This chart deliberately carries no verdict.** Neighbouring dots share most of "
                f"their returns, because the windows overlap by {horizon.value - 1} days, so the "
                f"cloud looks like far more independent evidence than it is. Chart 3 is where the "
                f"claim is tested against shuffled noise; this is where you check whether a handful "
                f"of extreme days is doing the work."),
            good=("A visible tilt that is not obviously driven by a few far-out dots, with the bulk "
                  "of the cloud following the line. Then the slope in chart 3 is describing the "
                  "typical day rather than a handful of crashes."),
            bad=("A round, shapeless blob with a line fitted through it, or - worse - a flat cloud "
                 "with two or three extreme dots pulling the line into a slope. The second case is "
                 "how a correlation appears from nothing, and it is invisible in chart 3's number."),
            unclear=("A dense cloud at a long hold. At 21 days, neighbouring windows share 20 of "
                     "their 21 days, so the apparent sample size is roughly twenty times the real "
                     "one, and the picture is at its most misleading."),
        )
    scatter_view
    return


@app.cell
def _(ui):
    ui.foot(
        """
        `data/stocks.db`, read-only: daily closes only (`bars_1d`), for one stock at a time, needing
        at least 120 bars. Nothing is written and nothing is fitted for trading - the least-squares
        line in the last chart is drawn for the picture, not used anywhere.

        The maths is `scripts/stocks/explore.py`: `autocorr`, `variance_ratio`, `past_future_corr`
        and `momentum_hit_stats`. Every noise band is a shuffle control - the same returns in random
        order, 200 resamples for the variance ratio and 300 for the correlations - so the comparison
        is against this stock's own return distribution rather than a textbook assumption.
        """,
        terms=("block bootstrap", "independent trades", "hit rate", "skill"),
        see_also=("evidence/sample_size", "evidence/backtest", "models/hourly_features"),
    )
    return


if __name__ == "__main__":
    app.run()
