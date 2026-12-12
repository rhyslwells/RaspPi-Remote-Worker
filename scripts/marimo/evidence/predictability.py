# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/evidence/predictability.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/evidence/predictability.py
#   All of them, as the Pi does:  python tools/dev.py notebooks
#
# Reads daily bars from data/stocks.db read-only (STOCKS_DB overrides the path). The maths is
# in scripts/stocks/explore.py. Nothing is written, nothing is fitted for trading.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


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

    return config, db, explore, go, mo, np


@app.cell
def _(mo):
    mo.md("""
    # Stocks: is there any signal?

    Before training a forecaster, ask whether daily closes carry anything to forecast. Autocorrelation,
    variance ratios and "does the last N days predict the next N" on the real bars, each next to a
    shuffled-returns control that shows what pure noise looks like. Read only.
    """)
    return


@app.cell
def _(mo):
    # Hideable help: closed by default so the page opens on the answer, not on the explanation.
    mo.accordion(
        {
            "About this page: what it tells you and what you can decide": mo.md(
                """
                **The question.** Is there any pattern in a stock's past daily moves that a forecaster could
                use? If not, no model can beat simply guessing "no change", and any model the dashboard calls
                the winner is probably lucky.

                **How to read it.** Every chart sits next to what *pure noise* looks like: the dashed lines
                and ranges are made from the same returns shuffled into a random order. A result inside
                them is indistinguishable from nothing.

                **What you can decide from it**

                - *No signal anywhere:* treat the Suggestions page as unproven, and don't spend effort on
                  heavier models yet.
                - *A signal that repeats* (same hold length, same direction, on most stocks and in both halves
                  of the history): that hold length is the one worth trusting, and the direction tells you
                  whether to expect moves to continue (momentum) or reverse.
                - *A signal on one stock only:* very likely luck. Check the others.

                **Is it interactive?** Yes. The stock, history and horizon boxes change every chart, and you can
                tap the charts to read values. The code is hidden and nothing is written to the database.
                """
            )
        }
    )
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
                    "SELECT symbol, COUNT(*) FROM bars_1d GROUP BY symbol HAVING COUNT(*) >= ? ORDER BY symbol",
                    (MIN_BARS,),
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
            options={f"{s} ({n} days)": s for s, n in available}, value=f"{available[0][0]} ({available[0][1]} days)", label="Stock"
        )
        window = mo.ui.dropdown(
            options={"Last year": 252, "Last 2 years": 504, "Last 4 years": 1008, "All history": 0},
            value="All history",
            label="History",
        )
        horizon = mo.ui.dropdown(options={f"{h} days": h for h in (1, 2, 5, 10, 21)}, value="5 days", label="Scatter horizon")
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
            dates, _closes = dates[-(window.value + 1) :], _closes[-(window.value + 1) :]
        r = explore.log_returns(_closes)
    return dates, r


@app.cell
def _(mo, problem, rows, symbol):
    # The bottom line, placed above the charts. Plain words first, then what to do about it.
    if problem or not rows:
        verdict = mo.md("")
    else:
        _hits = [x for x in rows if x["p"] < 0.05]
        if _hits:
            _what = ", ".join(
                f"{x['h']}d ({'moves continue' if x['corr'] > 0 else 'moves reverse'})" for x in _hits
            )
            _text = (
                f"**{symbol.value}: something to check.** Past moves line up with future ones more than noise "
                f"would at: {_what}.\n\n"
                "**What to do:** look at the same hold length on the other stocks and in a different History "
                "range. If it repeats in the same direction, that hold length is the one to trust on "
                "Suggestions. If it does not, treat it as luck."
            )
        else:
            _text = (
                f"**{symbol.value}: no signal found.** No hold length stands out from noise.\n\n"
                "**What to do:** don't read much into model suggestions for this stock, and treat any "
                "'winner' on the dashboard as unproven. Heavier models are not worth building on this evidence."
            )
        verdict = mo.callout(
            mo.md(
                _text + "\n\nWith 5 hold lengths checked per stock, about one will cross the 5% line by luck, "
                "so a single hit proves little."
            ),
            kind="info",
        )
    verdict
    return


@app.cell
def _(dates, go, mo, np, explore, problem, r, symbol):
    # 1. Autocorrelation of daily returns with the white-noise band.
    if problem or len(r) < 60:
        acf_view = mo.callout(mo.md("Not enough returns in this range."), kind="warn") if not problem else mo.md("")
    else:
        lags = list(range(1, 22))
        _acf = explore.autocorr(r, 21)
        _band = 1.96 / np.sqrt(len(r))
        _fig = go.Figure(go.Bar(x=lags, y=_acf, name="autocorrelation"))
        _fig.add_hline(y=_band, line_dash="dash", line_color="grey")
        _fig.add_hline(y=-_band, line_dash="dash", line_color="grey")
        _lim = max(_band * 1.3, float(np.max(np.abs(_acf))) * 1.1)  # keep the dashed band inside the chart
        _fig.update_layout(
            xaxis_title="lag (trading days)",
            yaxis_title="correlation",
            yaxis_range=[-_lim, _lim],
            height=280,
            showlegend=False,
            margin=dict(l=40, r=10, t=10, b=40),
        )
        _outside = [k for k, a in zip(lags, _acf) if abs(a) > _band]
        acf_view = mo.vstack(
            [
                mo.md(
                    "## 1. Does yesterday's move predict today's?\n\n"
                    "Bars inside the dashed band (95% for pure noise) are indistinguishable from nothing. "
                    "Expect about 1 lag in 20 to poke out by chance alone.\n\n"
                    f"*{symbol.value}: {len(r)} days, {dates[0]} to {dates[-1]}.*"
                ),
                mo.as_html(_fig),
                mo.md(f"Lags outside the band: **{', '.join(map(str, _outside)) or 'none'}**."),
            ]
        )
    acf_view
    return


@app.cell
def _(explore, go, mo, np, problem, r):
    # 2. Variance ratio with a shuffled-returns band.
    if problem or len(r) < 120:
        vr_view = mo.md("")
    else:
        qs = [2, 3, 5, 10, 15, 21]
        _obs = [explore.variance_ratio(r, q) for q in qs]
        _nulls = np.array([explore.shuffle_null(r, lambda x, q=q: explore.variance_ratio(x, q), n=200) for q in qs])
        _lo, _hi = np.quantile(_nulls, [0.025, 0.975], axis=1)
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=qs, y=_hi, mode="lines", line=dict(dash="dash", color="grey"), name="noise 97.5%"))
        _fig.add_trace(go.Scatter(x=qs, y=_lo, mode="lines", line=dict(dash="dash", color="grey"), name="noise 2.5%"))
        _fig.add_trace(go.Scatter(x=qs, y=_obs, mode="lines+markers", name="observed"))
        _fig.add_hline(y=1, line_color="lightgrey")
        _fig.update_layout(
            xaxis_title="window (trading days)",
            yaxis_title="variance ratio (1 = random walk)",
            height=300,
            legend=dict(orientation="h", y=-0.3),
            margin=dict(l=40, r=10, t=10, b=40),
        )
        vr_view = mo.vstack(
            [
                mo.md(
                    "## 2. Do moves continue or reverse over a few days?\n\n"
                    "Above 1: runs tend to continue (momentum). Below 1: they tend to reverse. "
                    "Outside the dashed band is unusual for a random walk with these exact returns."
                ),
                mo.as_html(_fig),
            ]
        )
    vr_view
    return


@app.cell
def _(explore, np, problem, r):
    # Does the last h days predict the next h? Correlation against a shuffled-returns null.
    # Worked out here (no output) so the bottom line can sit at the top of the page.
    rows = []
    if not problem and len(r) >= 120:
        for _h in (1, 2, 5, 10, 21):
            _corr = explore.past_future_corr(r, _h)
            _null = explore.shuffle_null(r, lambda x, h=_h: explore.past_future_corr(x, h), n=300)
            _lo, _hi = np.quantile(_null, [0.025, 0.975])
            _hit = explore.momentum_hit_stats(r, _h)
            rows.append(
                {
                    "h": _h,
                    "corr": _corr,
                    "lo": float(_lo),
                    "hi": float(_hi),
                    "p": explore.empirical_p(_corr, _null),
                    **_hit,
                }
            )
    return (rows,)


@app.cell
def _(mo, rows):
    # 3. The table behind the bottom line.
    if rows:
        _lines = [
            "| Hold | Corr(past h, next h) | Noise 95% range | p | Momentum sign right | Window went up |",
            "|---|---|---|---|---|---|",
        ]
        for _x in rows:
            _flag = " **<-**" if _x["p"] < 0.05 else ""
            _lines.append(
                f"| {_x['h']}d | {_x['corr']:+.3f}{_flag} | {_x['lo']:+.3f} to {_x['hi']:+.3f} | {_x['p']:.2f} "
                f"| {_x['momentum_hit']:.0%} | {_x['up_share']:.0%} |"
            )
        table_view = mo.vstack(
            [
                mo.md(
                    "## 3. Does the last h days predict the next h?\n\n"
                    "This is what the old `momentum_20` rule bet on (it is no longer issued; the ridge models use recent returns as three of their seven inputs). **Momentum sign right** is how often the sign of the past "
                    "h days matched the next h; **window went up** is what always-long would score. "
                    "A forecaster is only interesting if the first beats the second by more than noise.\n\n"
                    + "\n".join(_lines)
                ),
            ]
        )
    else:
        table_view = mo.md("")
    table_view
    return


@app.cell
def _(explore, go, horizon, mo, np, problem, r, symbol):
    if problem or len(r) < 120:
        scatter_view = mo.md("")
    else:
        _past, _future = explore.past_future(r, horizon.value)
        _slope, _icpt = np.polyfit(_past, _future, 1)
        _xs = np.array([_past.min(), _past.max()])
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=_past * 100, y=_future * 100, mode="markers", marker=dict(size=4, opacity=0.4), name="days"))
        _fig.add_trace(go.Scatter(x=_xs * 100, y=(_slope * _xs + _icpt) * 100, mode="lines", name="fit"))
        _fig.update_layout(
            xaxis_title=f"past {horizon.value}d return (%)",
            yaxis_title=f"next {horizon.value}d return (%)",
            height=320,
            showlegend=False,
            margin=dict(l=40, r=10, t=10, b=40),
        )
        scatter_view = mo.vstack(
            [
                mo.as_html(_fig),
                mo.md(
                    f"Fitted slope **{_slope:+.3f}**: a past {horizon.value}-day move of 1% goes with a next-"
                    f"{horizon.value}-day move of {_slope:+.2f}% on average. Each dot is one day, and neighbouring "
                    "dots share most of their returns, so the cloud looks like far more evidence than it is."
                ),
            ]
        )
    scatter_view
    return


if __name__ == "__main__":
    app.run()
