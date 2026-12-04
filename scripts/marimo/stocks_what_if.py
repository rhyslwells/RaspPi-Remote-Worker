# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/stocks_what_if.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/stocks_what_if.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path) through the dashboard's own
# queries, so the figures match the What if page.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys

    import marimo as mo
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parent))
    from stocks.collector import config
    from stocks.dashboard import queries as q

    return config, go, mo, q


@app.cell
def _(mo):
    mo.md("""
    # Stocks: what if I had followed it

    Replays every scored forecast as a trade of a chosen stake, for one model and stock, against
    always-long and naive. It answers "what would £10 a trade have made?" and also what the path was
    like on the way: the worst drop from a peak and the worst single trade. Read only.
    """)
    return


@app.cell
def _(config, mo, q):
    problem = None
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _hs = [k for k in q.horizons() if q.is_daily(k)]
        _with = q.latest_forecast_dates()  # only stocks that have forecasts
        _syms = [s["yahoo"] for s in q.symbols() if s["yahoo"] in _with]
        if not _hs or not _syms:
            problem = "No daily forecasts yet. Run a backtest first."
    if problem:
        controls = mo.callout(mo.md(problem), kind="warn")
        hold = stock = model = stake = window = None
    else:
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in _hs}, value=q.horizon_label(_hs[0]), label="Hold")
        stock = mo.ui.dropdown(["All stocks", *_syms], value="All stocks", label="Stock")
        model = mo.ui.dropdown(q.models(), value=q.models()[-1], label="Model")
        stake = mo.ui.number(1, 1000, step=1, value=config.STAKE_GBP, label="Stake per trade (£)")
        window = mo.ui.dropdown({"All history": None, "Last 30 days": 30, "Last 60 days": 60, "Last 120 days": 120},
                                value="All history", label="Window")
        controls = mo.vstack([mo.hstack([hold, stock, model], justify="start"),
                              mo.hstack([stake, window], justify="start")])
    controls
    return hold, model, problem, stake, stock, window


@app.cell
def _(go, hold, mo, model, problem, q, stake, stock, window):
    if problem:
        out = mo.md("")
    else:
        _sym = None if stock.value == "All stocks" else stock.value
        _sim = q.stake_simulation(_sym, model.value, hold.value, float(stake.value), window.value)
        if not _sim:
            out = mo.callout(mo.md("Nothing scored for this choice."), kind="info")
        else:
            _fig = go.Figure()
            for _name, _curve in _sim["curves"].items():
                _fig.add_trace(go.Scatter(x=_curve.index, y=_curve.values, mode="lines", name=_name))
            _fig.update_layout(height=380, margin={"t": 20}, yaxis_title="cumulative net £")
            _naive = "n/a" if _sim["naive"] is None else f"£{_sim['naive']:+.2f}"
            _win = _sim["wins"] / _sim["n_trades"] if _sim["n_trades"] else 0
            out = mo.vstack([
                mo.md(f"## £{_sim['stake']:.0f} a trade, {_sim['first'][:10]} to {_sim['last'][:10]}"),
                mo.hstack([
                    mo.stat(f"£{_sim['net']:+.2f}", label="Net after costs"),
                    mo.stat(f"£{_sim['always_long']:+.2f}", label="Always-long"),
                    mo.stat(_naive, label="Naive"),
                    mo.stat(f"£{_sim['max_drawdown']:.2f}", label="Worst drop from a peak"),
                ], justify="start"),
                mo.md(f"{_sim['n_trades']} trades placed ({_win:.0%} won), {_sim['n_no_trade']} no-trade days. "
                      f"Best trade £{_sim['best']:+.2f}, worst £{_sim['worst']:+.2f}. "
                      f"Total staked £{_sim['staked']:.0f} (trades overlap, so not all at once)."),
                _fig,
                mo.callout(mo.md("This is a replay, not a promise. The model was ranked on the same days, and every "
                                 "trade opens at the exact close it was forecast from. Treat a profit here as the "
                                 "ceiling, and check the *ledger* notebook for the live record."), kind="info"),
            ])
    out
    return


if __name__ == "__main__":
    app.run()
