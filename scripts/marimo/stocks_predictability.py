# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/stocks_predictability.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/stocks_predictability.py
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

    # The notebooks live in scripts/marimo/; shared code (utils/, stocks/) is one level up.
    sys.path.insert(0, str(mo.notebook_dir().parent))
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
        controls = mo.hstack([symbol, window, horizon], justify="start")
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
        _fig.update_layout(
            title=f"{symbol.value}: autocorrelation of daily returns ({len(r)} days, {dates[0]} to {dates[-1]})",
            xaxis_title="lag (trading days)",
            yaxis_title="correlation",
            height=280,
            margin=dict(l=40, r=10, t=40, b=40),
        )
        _outside = [k for k, a in zip(lags, _acf) if abs(a) > _band]
        acf_view = mo.vstack(
            [
                mo.md(
                    "## 1. Does yesterday's move predict today's?\n\n"
                    "Bars inside the dashed band (95% for pure noise) are indistinguishable from nothing. "
                    "Expect about 1 lag in 20 to poke out by chance alone."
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
            title="Variance ratio (1 = random walk)",
            xaxis_title="window (trading days)",
            yaxis_title="variance ratio",
            height=300,
            margin=dict(l=40, r=10, t=40, b=40),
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
def _(explore, mo, np, problem, r):
    # 3. Does the last h days predict the next h? Correlation against a shuffled-returns null.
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
                    "This is what `momentum_20` bets on. **Momentum sign right** is how often the sign of the past "
                    "h days matched the next h; **window went up** is what always-long would score. "
                    "A forecaster is only interesting if the first beats the second by more than noise.\n\n"
                    + "\n".join(_lines)
                ),
            ]
        )
    else:
        table_view = mo.md("")
    table_view
    return (rows,)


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
            title=f"{symbol.value}: past {horizon.value}d return vs next {horizon.value}d return",
            xaxis_title="past return (%)",
            yaxis_title="next return (%)",
            height=320,
            margin=dict(l=40, r=10, t=40, b=40),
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


@app.cell
def _(mo, problem, rows):
    if problem or not rows:
        verdict = mo.md("")
    else:
        _hits = [f"{x['h']}d" for x in rows if x["p"] < 0.05]
        _text = (
            f"Horizons outside the noise range at the 5% level: **{', '.join(_hits)}**."
            if _hits
            else "No horizon stands out from noise for this stock and range."
        )
        verdict = mo.callout(
            mo.md(
                f"{_text}\n\n"
                "Treat a single hit with suspicion: 5 horizons on each of 3 or more stocks means a few "
                "will cross 5% by luck. A signal worth modelling shows up on most stocks, in the same direction, "
                "and in both halves of the history (try the History selector). Not financial advice."
            ),
            kind="info",
        )
    verdict
    return


if __name__ == "__main__":
    app.run()
