# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/stocks_price_forecasts.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/stocks_price_forecasts.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path) through the dashboard's own
# queries, so the forecasts match the Decide page.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys

    import marimo as mo
    import pandas as pd
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parent))
    from stocks.collector import config
    from stocks.dashboard import queries as q

    return config, go, mo, pd, q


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
def _(config, mo, q):
    problem = None
    _syms = []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _with = q.latest_forecast_dates()  # only stocks that have forecasts
        _syms = [s["yahoo"] for s in q.symbols() if s["yahoo"] in _with]
        _hs = [k for k in q.horizons() if q.is_daily(k)]
        if not _syms or not _hs:
            problem = "No daily forecasts yet. Run a backtest or a live run first."
    if problem:
        controls = mo.callout(mo.md(problem), kind="warn")
        stock = hold = span = None
    else:
        stock = mo.ui.dropdown(_syms, value=_syms[0], label="Stock")
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in _hs}, value=q.horizon_label(_hs[0]), label="Hold")
        span = mo.ui.dropdown({"3 months": 90, "6 months": 180, "1 year": 365}, value="3 months", label="History")
        controls = mo.hstack([stock, hold, span], justify="start")
    controls
    return hold, problem, span, stock


@app.cell
def _(go, hold, mo, pd, problem, q, span, stock):
    if problem:
        chart = mo.md("")
    else:
        _bars = q.bars_1d(stock.value, span.value)
        _fcs = []
        for _m in q.models():
            _f = q.latest_forecast(stock.value, _m, hold.value)
            if _f:
                _fcs.append((_m, _f))
        if _bars.empty:
            chart = mo.callout(mo.md("No daily bars for this stock."), kind="warn")
        elif not _fcs:
            chart = mo.callout(mo.md("No forecasts for this stock and hold yet."), kind="info")
        else:
            _fig = go.Figure()
            _fig.add_trace(go.Scatter(x=_bars["date"], y=_bars["close"], mode="lines", name="close",
                                      line={"color": "#444"}))
            _last = _bars["close"].iloc[-1]
            _lines = ["| Model | Issued | Target day | Last close | Median | Band (q10 to q90) | Chance up | Call |",
                      "|---|---|---|---|---|---|---|---|"]
            for _m, _f in _fcs:
                _tgt = _f["target_ts"][:10]
                _fig.add_trace(go.Scatter(
                    x=[_tgt], y=[_f["pred_close"]], mode="markers", name=_m,
                    error_y={"type": "data", "symmetric": False, "array": [_f["q90"] - _f["pred_close"]],
                             "arrayminus": [_f["pred_close"] - _f["q10"]]}, marker={"size": 9}))
                _p = "n/a" if _f["p_up"] is None else f"{_f['p_up']:.0%}"
                _lines.append(f"| {_m} | {_f['issued_at'][:10]} | {_tgt} | {_f['last_close']:.2f} | "
                              f"{_f['pred_close']:.2f} | {_f['q10']:.2f} to {_f['q90']:.2f} | {_p} | {_f['direction']} |")
            _fig.update_layout(height=460, margin={"t": 20}, yaxis_title="price (quote currency)",
                               legend={"orientation": "h", "y": -0.2})
            _up = sum(1 for _, f in _fcs if f["pred_close"] > f["last_close"])
            _tdays = sorted({f["issued_at"][:10] for _, f in _fcs})
            _note = (f"Forecasts were issued on different days ({', '.join(_tdays)}), so they are not all from the "
                     "same close." if len(_tdays) > 1 else "")
            chart = mo.vstack([
                mo.md(f"## {stock.value}: {len(_fcs)} models, {_up} expect a rise over {q.horizon_label(hold.value)}"),
                _fig, mo.md("\n".join(_lines)),
                mo.md(f"Last close in the chart: {_last:.2f}. Prices are in the stock's own currency (pence for "
                      f"`.L`). The dashboard shows pounds. {_note}"),
            ])
    chart
    return


if __name__ == "__main__":
    app.run()
