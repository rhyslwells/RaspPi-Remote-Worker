# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/forecasts/price_forecasts.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/forecasts/price_forecasts.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path) through the dashboard's own
# queries, so the forecasts match the Decide page.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="The price and what every model expects",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config
    from stocks.dashboard import queries as q
    from utils import notebook_ui as ui

    return config, go, mo, q, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: the price and what every model expects

    One stock's recent daily price, then each model's latest forecast drawn from the last close to its
    target day, with the q10 to q90 band as a bar. Where the markers cluster the models agree. Where
    they scatter, or the bars are wide, the answer is uncertain. Read only.
    """)
    return


@app.cell
def _(config, q):
    problem = None
    syms, hs = [], []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _with = q.latest_forecast_dates()  # only stocks that have forecasts
        syms = [s["yahoo"] for s in q.symbols() if s["yahoo"] in _with]
        hs = q.horizons()
        if not syms or not hs:
            problem = "No daily forecasts yet. Run a backtest or a live run first."
    return hs, problem, syms


@app.cell
def _(hs, mo, problem, q, syms):
    # Built here, shown in the controls row below the page's answer.
    if problem:
        stock = hold = span = None
    else:
        stock = mo.ui.dropdown(syms, value=syms[0], label="Stock")
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in hs}, value=q.horizon_label(hs[0]), label="Hold")
        span = mo.ui.dropdown({"3 months": 90, "6 months": 180, "1 year": 365}, value="3 months",
                              label="History")
    return hold, span, stock


@app.cell
def _(hold, problem, q, span, stock):
    # One read, shared by the answer above the controls and the chart below them.
    bars, fcs = None, []
    if not problem:
        bars = q.bars_1d(stock.value, span.value)
        for _m in q.models():
            _f = q.latest_forecast(stock.value, _m, hold.value)
            if _f:
                fcs.append((_m, _f))
    return bars, fcs


@app.cell
def _(fcs, hold, mo, problem, q, stock, ui):
    # The page's own question: what are the models collectively saying about this stock?
    if problem or not fcs:
        answer = mo.md("")
    else:
        _up = sum(1 for _, f in fcs if f["pred_close"] > f["last_close"])
        _calls = {f["direction"] for _, f in fcs}
        _rule = "every model agreeing on direction"
        _what = (f"{_up} of {len(fcs)} models expect {stock.value} to rise over "
                 f"{q.horizon_label(hold.value)}")
        if len(_calls) == 1:
            answer = ui.answer("good", f"{_what}, and every model makes the same call "
                                      f"({next(iter(_calls))})", _rule)
        elif _up in (0, len(fcs)):
            answer = ui.answer("warn", f"{_what} - they agree on the direction but not on whether it is "
                                      f"worth trading", _rule)
        else:
            answer = ui.answer("warn", f"{_what}: the models disagree, so this stock is not a case where "
                                      f"the evidence points one way", _rule)
    answer
    return


@app.cell
def _(ui):
    ui.about(
        """
        **The question.** Before acting on one suggestion, it is worth seeing what *every* model says about
        the same stock. Agreement is not proof - the models share inputs and most share a band - but
        disagreement is a useful warning that the suggestion rests on one model's quirk.

        **What is drawn.** The line is the stock's own closing price over the chosen history. Each marker is
        one model's latest forecast, placed at the day it is for, with its q10 to q90 band as a whisker. All
        the markers share one colour on purpose: with up to eight models a colour each would be
        indistinguishable on a phone and would break the palette's three-series limit, so identity comes from
        hovering a marker, or from the table under *The numbers*.

        **What you can decide from this page**

        - *Markers clustered tightly above the last close:* the models agree on direction and size, which is
          the strongest version of a suggestion.
        - *Markers scattered either side of the last close:* the suggestion you were shown is one opinion
          among several, and the champion rule picked it on past accuracy rather than present consensus.
        - *Bands much taller than the spread of the markers:* the models disagree less than they are
          individually unsure, so the disagreement is not the thing to worry about.

        **What it does not tell you**

        - *Which model to believe.* Agreement is not accuracy; the *why this model* and *accurate in which
          sense* notebooks are where that is settled.
        - *That the models are independent.* The rule and statistical models share one band formula, so their
          whiskers are near-identical by construction, not by agreement.
        - *Prices in pounds.* The axis is the stock's own quote currency - pence for a `.L` ticker. The
          dashboard converts; this page does not.
        """
    )
    return


@app.cell
def _(hold, mo, problem, span, stock, ui):
    ui.missing(problem) if problem else mo.hstack([stock, hold, span], justify="start", wrap=True)
    return


@app.cell
def _(bars, fcs, go, hold, mo, problem, q, stock, ui):
    if problem:
        chart = mo.md("")
    elif bars is None or bars.empty:
        chart = ui.missing("No daily bars for this stock.")
    elif not fcs:
        chart = ui.missing("No forecasts for this stock and hold yet.")
    else:
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=bars["date"], y=bars["close"], mode="lines", name="close",
                                  line={"color": ui.PALETTE[0], "width": 2}))
        _last = bars["close"].iloc[-1]
        _fig.add_hline(y=float(_last), line_dash="dot", line_color=ui.AXIS,
                       annotation_text="last close", annotation_position="top left")
        # One colour for every forecast: identity is in the hover and the numbers, not in eight hues.
        _fig.add_trace(go.Scatter(
            x=[f["target_ts"][:10] for _, f in fcs], y=[f["pred_close"] for _, f in fcs],
            mode="markers", name="model forecasts", text=[m for m, _ in fcs],
            marker={"size": 10, "color": ui.PALETTE[1]},
            error_y={"type": "data", "symmetric": False,
                     "array": [f["q90"] - f["pred_close"] for _, f in fcs],
                     "arrayminus": [f["pred_close"] - f["q10"] for _, f in fcs],
                     "color": ui.PALETTE[1], "thickness": 1.5, "width": 5},
            customdata=[(f["q10"], f["q90"], f["direction"]) for _, f in fcs],
            hovertemplate="%{text}: median %{y:.2f}, band %{customdata[0]:.2f} to %{customdata[1]:.2f}, "
                          "call %{customdata[2]}<extra></extra>"))
        _fig.update_layout(yaxis_title="price (quote currency)")

        # Eight columns, so a real table rather than markdown: it stays readable on a phone.
        _rows = [
            {
                "Model": _m,
                "Issued": _f["issued_at"][:10],
                "Target day": _f["target_ts"][:10],
                "Last close": f"{_f['last_close']:.2f}",
                "Median": f"{_f['pred_close']:.2f}",
                "Band (q10 to q90)": f"{_f['q10']:.2f} to {_f['q90']:.2f}",
                "Chance up": "n/a" if _f["p_up"] is None else f"{_f['p_up']:.0%}",
                "Call": _f["direction"],
            }
            for _m, _f in fcs
        ]

        _up = sum(1 for _, f in fcs if f["pred_close"] > f["last_close"])
        _tdays = sorted({f["issued_at"][:10] for _, f in fcs})
        _spread = max(f["pred_close"] for _, f in fcs) - min(f["pred_close"] for _, f in fcs)
        _band = sum(f["q90"] - f["q10"] for _, f in fcs) / len(fcs)
        _note = (f"Forecasts were issued on different days ({', '.join(_tdays)}), so they are not all from "
                 "the same close. " if len(_tdays) > 1 else "")
        chart = ui.section(
            f"{stock.value}: {len(fcs)} models, {_up} expect a rise over {q.horizon_label(hold.value)}",
            mo.vstack([ui.figure(_fig, height=440),
                       mo.md(f"Last close in the chart: {_last:.2f}. Prices are in the stock's own currency "
                             f"(pence for `.L`); the dashboard shows pounds. {_note}")], gap=0.4),
            verdict=ui.badge("good" if _spread < _band / 2 else "warn",
                             f"The models' medians span {_spread:.2f}, against an average band width of "
                             f"{_band:.2f}",
                             "a spread smaller than half the typical band"),
            how_to_read=(
                "Follow the line to the dotted last close, then look at where the markers sit relative to "
                "it: above means a rise is expected, below a fall. The whisker on each marker is that "
                "model's own 80% band.\n\n"
                "The badge compares two different kinds of uncertainty: how far apart the models are "
                "(the spread of the markers) against how unsure each one is individually (the average band "
                "width). When the spread is small next to the bands, the models broadly agree and are simply "
                "cautious. Hover any marker for its model, band and call."),
            good=("Markers clustered within a small part of their own band width, clearly on one side of "
                  "the last close. Models built on different ideas landing in the same place is the nearest "
                  "thing to corroboration available here."),
            bad=("Markers spread wider than the bands themselves, on both sides of the last close. The "
                 "models are then contradicting each other rather than merely being unsure, and whichever "
                 "one was picked is carrying the suggestion alone."),
            unclear=("Bands so wide that every marker's whisker covers every other marker. Agreement and "
                     "disagreement both become unreadable, which is the honest state for a volatile stock "
                     "at a long hold."),
            numbers=mo.ui.table(_rows, selection=None, pagination=False),
        )
    chart
    return


@app.cell
def _(ui):
    ui.foot(
        """
        Read from `data/stocks.db`, read-only, through the dashboard's own
        `scripts/stocks/dashboard/queries.py` (`bars_1d`, `latest_forecast`, `latest_forecast_dates`,
        `models`), so the forecasts match the Decide page. Nothing is written.

        Each marker is the **latest stored forecast** for that model, stock and hold - not a re-computation -
        so models that were not run on the most recent close show an older issue date, which the note under
        the chart names when it happens. Nothing on this page is scored: it is what the models say now, not
        how well they have done, which is what every other forecasts notebook is about.
        """,
        terms=("q10 to q90", "no-trade", "champion"),
        see_also=("forecasts/suggestion", "models/agreement", "forecasts/accuracy"),
    )
    return


if __name__ == "__main__":
    app.run()
