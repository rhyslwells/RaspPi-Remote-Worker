# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/leaderboard.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/leaderboard.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): every scored daily forecast,
# the same rows the Models page ranks.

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
    from stocks import explore
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from stocks.forecaster.models import BASELINES

    return BASELINES, config, db, explore, go, mo, np, pd, q


@app.cell
def _(mo):
    mo.md("""
    # Stocks: the model leaderboard

    Every model side by side for one hold length: how often it called the direction, what it made per
    trade after costs, and how that compares with always-long and with the other models. Then the same
    numbers split by stock. The range on each bar is a block bootstrap, so overlapping trades are not
    counted as independent. Read only.
    """)
    return


@app.cell
def _(config, db, pd, q):
    problem = None
    scored = pd.DataFrame()
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            scored = pd.DataFrame([dict(r) for r in _conn.execute(
                "SELECT f.symbol, f.model, f.horizon_bars AS h, substr(f.issued_at, 1, 10) AS day, f.direction, "
                "e.status, e.direction_hit AS hit, e.pnl_gbp / e.stake_gbp * 10000 AS net_bps, "
                "e.baseline_long_pnl_gbp / e.stake_gbp * 10000 AS long_bps, e.in_band "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade')")])
        finally:
            _conn.close()
        if scored.empty:
            problem = "No scored daily forecasts yet. Run a backtest first."
    return problem, scored


@app.cell
def _(mo, problem, q, scored):
    if problem:
        hold = None
        pick = mo.callout(mo.md(problem), kind="warn")
    else:
        _hs = sorted(scored["h"].unique())
        hold = mo.ui.dropdown({q.horizon_label(f"1d:{h}"): int(h) for h in _hs}, value=q.horizon_label(f"1d:{_hs[0]}"),
                              label="Hold")
        pick = hold
    pick
    return (hold,)


@app.cell
def _(BASELINES, explore, hold, mo, np, pd, problem, scored):
    # One row per model: trades, hit rate, net per trade with a block-bootstrap range, always-long.
    board = pd.DataFrame()
    if problem:
        table = mo.md("")
    else:
        _d = scored[scored["h"] == hold.value]
        _rows = []
        for _m, _g in _d.groupby("model"):
            _t = _g[_g["status"] == "scored"]
            # One average per issue day keeps the series in time order for the bootstrap.
            _daily = _g.assign(net=_g["net_bps"].fillna(0)).groupby("day")["net"].mean().to_numpy()
            _mean, _lo, _hi = explore.block_bootstrap_ci(_daily, block=hold.value) if len(_daily) >= 5 else (np.nan,) * 3
            _rows.append({
                "model": _m, "kind": "baseline" if _m in BASELINES else "model", "scored": len(_g), "trades": len(_t),
                "no_trade_share": 1 - len(_t) / len(_g),
                "hit": float(_t["hit"].mean()) if len(_t) else np.nan,
                "net_bps": _mean, "lo": _lo, "hi": _hi,
                "long_bps": float(_g["long_bps"].mean()),
                "band": float(_g["in_band"].mean()),
            })
        board = pd.DataFrame(_rows).sort_values("net_bps", ascending=False).reset_index(drop=True)
        _lines = ["| Model | Trades | No-trade | Hit rate | Net per forecast (bps), 95% range | Always-long (bps) | Band cover |",
                  "|---|---|---|---|---|---|---|"]
        for _r in board.itertuples():
            _hit = "n/a" if np.isnan(_r.hit) else f"{_r.hit:.0%}"
            _tag = " (baseline)" if _r.kind == "baseline" else ""
            _lines.append(f"| {_r.model}{_tag} | {_r.trades} | {_r.no_trade_share:.0%} | {_hit} | {_r.net_bps:+.1f} "
                          f"({_r.lo:+.1f} to {_r.hi:+.1f}) | {_r.long_bps:+.1f} | {_r.band:.0%} |")
        table = mo.vstack([
            mo.md("## The leaderboard"),
            mo.md("\n".join(_lines)),
            mo.md("Net is after the 10 bps cost, averaged over every scored forecast (a no-trade counts as zero), so a "
                  "model that rarely trades is not penalised or flattered by the days it sat out. A range that "
                  "includes zero means the model cannot be told apart from luck yet. Band cover should be near 80%."),
        ])
    table
    return (board,)


@app.cell
def _(board, go, mo, problem):
    if problem or board.empty:
        chart = mo.md("")
    else:
        _fig = go.Figure()
        _fig.add_trace(go.Bar(
            x=board["model"], y=board["net_bps"], name="net per forecast",
            error_y={"type": "data", "symmetric": False, "array": board["hi"] - board["net_bps"],
                     "arrayminus": board["net_bps"] - board["lo"]},
            marker_color=["#8c8c8c" if k == "baseline" else "#1f77b4" for k in board["kind"]],
        ))
        _fig.add_hline(y=float(board["long_bps"].mean()), line_dash="dot", annotation_text="always-long")
        _fig.update_layout(height=380, yaxis_title="bps per scored forecast, after costs", margin={"t": 20},
                           xaxis_tickangle=-40)
        chart = mo.vstack([mo.md("## Net per forecast, with a 95% range"), _fig,
                           mo.md("Grey bars are the baselines (naive, seasonal naive): the yardsticks, never a pick.")])
    chart
    return


@app.cell
def _(go, hold, mo, np, problem, scored):
    # Model by stock: where does each model work?
    if problem:
        bystock = mo.md("")
    else:
        _d = scored[scored["h"] == hold.value].assign(net=lambda x: x["net_bps"].fillna(0))
        _p = _d.pivot_table(index="model", columns="symbol", values="net", aggfunc="mean")
        if _p.shape[1] < 2:
            bystock = mo.callout(mo.md("Only one stock has scored forecasts, so there is no split by stock yet."),
                                 kind="info")
        else:
            _fig = go.Figure(go.Heatmap(
                z=_p.to_numpy(), x=list(_p.columns), y=list(_p.index), colorscale="RdBu", zmid=0,
                text=np.round(_p.to_numpy(), 1), texttemplate="%{text}", colorbar={"title": "bps"}))
            _fig.update_layout(height=60 + 34 * len(_p), margin={"t": 20})
            bystock = mo.vstack([
                mo.md("## Model by stock (net bps per forecast)"), _fig,
                mo.md("A model that is blue on one stock and red on another has no general edge: its pooled "
                      "figure is an average of luck. This is why each stock gets its own assigned model."),
            ])
    bystock
    return


if __name__ == "__main__":
    app.run()
