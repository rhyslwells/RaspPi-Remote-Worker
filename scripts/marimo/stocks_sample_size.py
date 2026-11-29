# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/stocks_sample_size.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/stocks_sample_size.py
#   All of them, as the Pi does:  python tools/dev.py notebooks
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path). The maths is in
# scripts/stocks/explore.py. Part 1 needs no forecasts, part 2 needs scored forecasts.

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
    # Stocks: how long until we can tell?

    Consecutive daily forecasts overlap, so 100 scored trades are nowhere near 100 independent samples.
    This works out how many independent trades, and so how many months, it takes to tell a real edge
    from luck, then puts honest error bars on the models scored so far. Read only.
    """)
    return


@app.cell
def _(mo):
    # Hideable help: closed by default so the page opens on the answer, not on the explanation.
    mo.accordion(
        {
            "About this page: what it tells you and what you can decide": mo.md(
                """
                **The question.** The dashboard picks a "winner" model from its scored trades. How many trades,
                and so how many months, does it take before that winner means something rather than luck?

                **Part 1** needs no forecasts. Move the two sliders to match the stocks you hold: it shows
                the months of data needed to see a given real edge per trade, for each hold length.

                **Part 2** takes the forecasts scored so far and puts an honest range on each model's average
                gain per trade. A range entirely above zero (and above always-long) is evidence. A range
                that straddles zero means *too early to tell*, not *no edge*.

                **What you can decide from it**

                - *How long to wait* before trusting a winner or acting on Suggestions (Part 1 table).
                - *Whether a model has earned trust yet* (Part 2, the "Clear of zero?" column).
                - *Whether more stocks help:* they help less than you'd think, because they move together.

                **Is it interactive?** Yes. The sliders and the hold-length box recalculate everything, and you
                can tap the charts to read values. The code is hidden and nothing is written to the database.
                """
            )
        }
    )
    return


@app.cell
def _(config, db, explore, np):
    # Typical single-day volatility of the stocks we hold, to seed the slider. Falls back to 1.5%.
    default_vol = 1.5
    have_db = config.DB_PATH.exists()
    if have_db:
        _conn = db.connect_ro()
        try:
            _syms = [r[0] for r in _conn.execute("SELECT symbol FROM bars_1d GROUP BY symbol HAVING COUNT(*) >= 120")]
            _vols = [float(np.std(explore.log_returns(explore.load_closes(_conn, s)[1]), ddof=1)) for s in _syms]
            if _vols:
                default_vol = round(float(np.median(_vols)) * 100, 1)
        except Exception:
            pass
        finally:
            _conn.close()
    return default_vol, have_db


@app.cell
def _(default_vol, mo):
    vol = mo.ui.slider(0.5, 4.0, step=0.1, value=min(max(default_vol, 0.5), 4.0), label="Daily volatility (%)")
    stocks_n = mo.ui.slider(1, 10, step=1, value=3, label="Roughly independent stocks")
    mo.hstack([vol, stocks_n], justify="start", wrap=True)
    return stocks_n, vol


@app.cell
def _(config, explore, go, mo, np, stocks_n, vol):
    # Part 1. Months needed to detect a net edge, per hold length (a trade over h days takes h days).
    # sigma of one h-day trade, in bps: daily vol * sqrt(h). Trades per month per stock: 21 / h
    # non-overlapping. Several stocks help, but they move together, so the slider counts only
    # roughly independent ones.
    horizons = list(config.DAILY_HORIZONS)
    edges = np.arange(5, 101, 5)
    _fig = go.Figure()
    for _h in horizons:
        _sigma = vol.value * 100 * np.sqrt(_h)
        _per_month = stocks_n.value * 21 / _h
        _months = [explore.required_trades(e, _sigma) / _per_month for e in edges]
        _fig.add_trace(go.Scatter(x=edges, y=_months, mode="lines", name=f"{_h}-day hold"))
    _fig.add_hline(y=12, line_dash="dash", line_color="grey", annotation_text="1 year")
    _fig.update_layout(
        xaxis_title="true net edge per trade (bps of stake, after costs)",
        yaxis_title="months needed (log scale)",
        yaxis_type="log",
        height=360,
        legend=dict(orientation="h", y=-0.3),
        margin=dict(l=50, r=10, t=10, b=40),
    )
    _e = 20
    _need = {h: explore.required_trades(_e, vol.value * 100 * np.sqrt(h)) for h in horizons}
    _lines = ["| Hold | Independent trades needed | Months (this many stocks) |", "|---|---|---|"]
    for _h in horizons:
        _lines.append(f"| {_h}d | {_need[_h]:,.0f} | {_need[_h] / (stocks_n.value * 21 / _h):,.1f} |")
    _best = min(horizons, key=lambda h: _need[h])
    _worst = max(horizons, key=lambda h: _need[h])
    mo.vstack(
        [
            mo.callout(
                mo.md(
                    f"**Bottom line:** a real **{_e} bps** edge per trade takes about "
                    f"**{_need[_best] / (stocks_n.value * 21 / _best):,.0f} months** to prove on "
                    f"{_best}-day holds and about **{_need[_worst] / (stocks_n.value * 21 / _worst):,.0f} months** "
                    f"on {_worst}-day holds, with {stocks_n.value} independent stock(s) at "
                    f"{vol.value}% daily volatility.\n\n"
                    "**What to do:** until that long has passed, treat a dashboard winner as a candidate, not a "
                    "result. Prefer short holds when you want an answer sooner."
                ),
                kind="info",
            ),
            mo.md(
                "## 1. How much data does an edge need?\n\n"
                "*Chart: months of forecasts needed to see a real edge (95% confidence, 80% power).*\n\n"
                "A single trade is mostly noise (the volatility of the stock), so telling a small average "
                "gain from zero takes many independent trades. Costs are already inside the edge: "
                f"it is the *net* gain per trade, and the dashboard assumes {config.COST_BPS:.0f} bps of cost. "
                "Longer holds have bigger swings per trade and fewer trades per month, so they are the "
                "slowest to prove."
            ),
            mo.as_html(_fig),
            mo.md(f"For a **{_e} bps** net edge per trade at {vol.value}% daily volatility:\n\n" + "\n".join(_lines)),
        ]
    )
    return


@app.cell
def _(config, mo):
    mo.md(f"""
    ### What the 100-trade rule really buys

    The dashboard calls a model best only with at least {config.MIN_SAMPLE} scored trades. With daily
    forecasts held for h days, neighbouring forecasts share h-1 days of price, so one stock's
    {config.MIN_SAMPLE} trades are about **{config.MIN_SAMPLE}/h independent ones**: roughly
    {config.MIN_SAMPLE // 2} at 2 days, {config.MIN_SAMPLE // 5} at 5 days, {config.MIN_SAMPLE // 21} at 21 days.
    Pooling stocks helps less than it looks, because they fall on the same days. Part 2 corrects for
    this with a block bootstrap.
    """)
    return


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
                    "SELECT f.symbol, f.model, f.horizon_bars AS h, substr(f.issued_at, 1, 10) AS day, "
                    "e.pnl_gbp, e.baseline_long_pnl_gbp AS long_pnl, e.stake_gbp, e.status "
                    "FROM forecast_evals e JOIN forecasts f ON f.id = e.forecast_id "
                    "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade') ORDER BY f.issued_at"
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
def _(config, mo, problem2, scored):
    if problem2:
        hold = None
        pick = mo.callout(mo.md(problem2), kind="warn")
    else:
        hold = mo.ui.dropdown(
            options={f"{h} days": h for h in sorted({x["h"] for x in scored})},
            value=f"{sorted({x['h'] for x in scored})[0]} days",
            label="Hold for",
        )
        pick = hold
    pick
    return (hold,)


@app.cell
def _(explore, go, hold, mo, np, problem2, scored):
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
            part2 = mo.callout(mo.md("No model has made a scored trade at this hold length yet."), kind="warn")
        else:
            _fig = go.Figure(
                go.Scatter(
                    x=[e[3] for e in _entries],
                    y=[e[0] for e in _entries],
                    mode="markers",
                    marker=dict(size=9),
                    error_x=dict(
                        type="data",
                        symmetric=False,
                        array=[e[5] - e[3] for e in _entries],
                        arrayminus=[e[3] - e[4] for e in _entries],
                    ),
                )
            )
            _fig.add_vline(x=0, line_color="grey")
            _fig.update_layout(
                xaxis_title="bps of stake, after costs",
                height=120 + 50 * len(_entries),
                margin=dict(l=100, r=10, t=10, b=40),
            )
            _lines = [
                "| Model | Scored trades | Days with trades | Mean (bps) | 95% range (bps) | Clear of zero? |",
                "|---|---|---|---|---|---|",
            ]
            for _m, _n, _d, _mean, _lo, _hi in _entries:
                _clear = "yes" if _lo > 0 else ("clearly negative" if _hi < 0 else "no")
                _lines.append(f"| {_m} | {_n} | {_d} | {_mean:+.1f} | {_lo:+.1f} to {_hi:+.1f} | {_clear} |")
            _clear_models = [e[0] for e in _entries if e[0] != "always-long" and e[4] > 0]
            _bottom = (
                f"**Bottom line, {_h}-day holds:** {', '.join(_clear_models)} has a range clear of zero. "
                "**What to do:** that is real evidence, but check it again on newer forecasts before staking more."
                if _clear_models
                else f"**Bottom line, {_h}-day holds:** no model's range is clear of zero yet. "
                "**What to do:** keep collecting, and treat Suggestions as unproven for this hold length."
            )
            part2 = mo.vstack(
                [
                    mo.callout(mo.md(_bottom), kind="info"),
                    mo.md(
                        "## 2. What the scored forecasts say so far\n\n"
                        f"*Chart: net gain per trade, {_h}-day hold, with a 95% block-bootstrap range.*\n\n"
                        "Per-day average net gain per trade, resampled in blocks of the hold length so overlapping "
                        "trades and stocks that move together are not counted as independent. A model is "
                        "interesting only if its range sits clear of zero **and** clear of always-long."
                    ),
                    mo.as_html(_fig),
                    mo.md("\n".join(_lines)),
                    mo.callout(
                        mo.md(
                            "A range that straddles zero means *not enough data to tell*, not *no edge*. Compare the "
                            "width of the range with the Part 1 chart to see how much longer it would take."
                        ),
                        kind="info",
                    ),
                ]
            )
    part2
    return


if __name__ == "__main__":
    app.run()
