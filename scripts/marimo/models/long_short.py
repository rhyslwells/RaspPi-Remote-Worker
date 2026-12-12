# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/long_short.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/long_short.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): scored daily forecasts, split by call.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import pandas as pd
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from stocks.forecaster.models import BASELINES

    return BASELINES, config, db, go, mo, np, pd, q


@app.cell
def _(mo):
    mo.md("""
    # Stocks: long calls against short calls

    A model that only makes money in one direction is a common false positive: in a rising market, buy
    calls look clever and short calls look bad, whatever the model knows. This splits each model's trades
    into long and short, so you can see which direction its profit comes from, and whether the short
    calls are worth acting on (many UK accounts, such as an ISA, cannot short). Read only.
    """)
    return


@app.cell
def _(config, db, pd, q):
    problem = None
    trades = pd.DataFrame()
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            trades = pd.DataFrame([dict(r) for r in _conn.execute(
                "SELECT f.symbol, f.model, f.horizon_bars AS h, f.direction, e.direction_hit AS hit, "
                "e.pnl_gbp / e.stake_gbp * 10000 AS net_bps, e.actual_return "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND e.status = 'scored'")])
        finally:
            _conn.close()
        if trades.empty:
            problem = "No scored trades yet. Run a backtest first."
    return problem, trades


@app.cell
def _(mo, problem, q, trades):
    if problem:
        hold = stock = None
        pick = mo.callout(mo.md(problem), kind="warn")
    else:
        _hs = sorted(trades["h"].unique())
        hold = mo.ui.dropdown({q.horizon_label(f"1d:{h}"): int(h) for h in _hs}, value=q.horizon_label(f"1d:{_hs[0]}"),
                              label="Hold")
        stock = mo.ui.dropdown(["All stocks", *sorted(trades["symbol"].unique())], value="All stocks", label="Stock")
        pick = mo.hstack([hold, stock], justify="start")
    pick
    return hold, stock


@app.cell
def _(BASELINES, go, hold, mo, np, pd, problem, stock, trades):
    split = pd.DataFrame()
    if problem:
        out = mo.md("")
    else:
        _d = trades[trades["h"] == hold.value]
        if stock.value != "All stocks":
            _d = _d[_d["symbol"] == stock.value]
        _rows = []
        for _m, _g in _d.groupby("model"):
            _row = {"model": _m}
            for _side in ("long", "short"):
                _s = _g[_g["direction"] == _side]
                _row[f"{_side}_n"] = len(_s)
                _row[f"{_side}_bps"] = float(_s["net_bps"].mean()) if len(_s) else np.nan
                _row[f"{_side}_hit"] = float(_s["hit"].mean()) if len(_s) else np.nan
            _rows.append(_row)
        split = pd.DataFrame(_rows)
        if split.empty:
            out = mo.callout(mo.md("No trades for this choice."), kind="info")
        else:
            split = split[~split["model"].isin(BASELINES)]
            _lines = ["| Model | Long trades | Long hit | Long net (bps) | Short trades | Short hit | Short net (bps) |",
                      "|---|---|---|---|---|---|---|"]
            def _f(v, fmt):
                return "n/a" if np.isnan(v) else format(v, fmt)

            for _r in split.itertuples():
                _lines.append(f"| {_r.model} | {_r.long_n} | {_f(_r.long_hit, '.0%')} | {_f(_r.long_bps, '+.1f')} | "
                              f"{_r.short_n} | {_f(_r.short_hit, '.0%')} | {_f(_r.short_bps, '+.1f')} |")
            _fig = go.Figure()
            _fig.add_trace(go.Bar(x=split["model"], y=split["long_bps"], name="long calls"))
            _fig.add_trace(go.Bar(x=split["model"], y=split["short_bps"], name="short calls"))
            _fig.update_layout(barmode="group", height=360, margin={"t": 20}, xaxis_tickangle=-40,
                               yaxis_title="net bps per trade, after costs")
            out = mo.vstack([mo.md("## Net per trade, by direction"), _fig, mo.md("\n".join(_lines)),
                             mo.md("Baselines are left out. Net is after the 10 bps cost.")])
    out
    return (split,)


@app.cell
def _(mo, np, problem, split):
    # Plain verdict: which models make their money from one side only?
    if problem or split.empty:
        verdict = mo.md("")
    else:
        _lines = []
        for _r in split.itertuples():
            if _r.long_n < 20 or _r.short_n < 20:
                continue
            if _r.long_bps > 0 >= _r.short_bps:
                _lines.append(f"- **{_r.model}** earns on long calls ({_r.long_bps:+.1f} bps) but loses on short "
                              f"calls ({_r.short_bps:+.1f} bps): treat it as long-only.")
            elif _r.short_bps > 0 >= _r.long_bps:
                _lines.append(f"- **{_r.model}** earns on short calls ({_r.short_bps:+.1f} bps) but loses on long "
                              f"calls ({_r.long_bps:+.1f} bps): a short-only edge cannot be used in an ISA.")
            elif _r.long_bps > 0 and _r.short_bps > 0:
                _lines.append(f"- **{_r.model}** earns on both sides ({_r.long_bps:+.1f} and {_r.short_bps:+.1f} bps).")
        verdict = mo.vstack([
            mo.md("## Which side pays?"),
            mo.md("\n".join(_lines) if _lines else "No model has 20 trades on both sides yet, so there is nothing "
                  "fair to say. Pick a longer window or all stocks."),
            mo.callout(mo.md("Always check the trade counts. A side with a few dozen trades is mostly luck, and "
                             "overlapping trades share days of price, so the real sample is smaller still."),
                       kind="info"),
        ])
    verdict
    return


if __name__ == "__main__":
    app.run()
