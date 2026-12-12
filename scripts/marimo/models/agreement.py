# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/agreement.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/agreement.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): scored daily forecasts, compared
# model against model on the same stock and day.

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
    # Stocks: do the models agree, and does it matter

    Each stock and day, every model makes a call (long, short or no trade). This shows how often they
    agree with each other, whether a day when most of them agree is a better day to trade, and whether
    a simple vote of all of them beats the best single model. Several models that always agree are
    really one model. Read only.
    """)
    return


@app.cell
def _(BASELINES, config, db, pd, q):
    problem = None
    calls = pd.DataFrame()
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            calls = pd.DataFrame([dict(r) for r in _conn.execute(
                "SELECT f.symbol, f.model, f.horizon_bars AS h, f.issued_at AS day, f.direction, "
                "e.actual_return, e.cost_bps "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade') AND e.actual_return IS NOT NULL")])
        finally:
            _conn.close()
        if not calls.empty:
            calls = calls[~calls["model"].isin(BASELINES)]
        if calls.empty:
            problem = "No scored forecasts from real models yet. Run a backtest first."
    return calls, problem


@app.cell
def _(calls, mo, problem, q):
    if problem:
        hold = None
        pick = mo.callout(mo.md(problem), kind="warn")
    else:
        _hs = sorted(calls["h"].unique())
        hold = mo.ui.dropdown({q.horizon_label(f"1d:{h}"): int(h) for h in _hs}, value=q.horizon_label(f"1d:{_hs[0]}"),
                               label="Hold")
        pick = hold
    pick
    return (hold,)


@app.cell
def _(calls, go, hold, mo, np, pd, problem):
    # Pairwise agreement: share of stock-days on which two models made the same call.
    wide = pd.DataFrame()
    if problem:
        pairs = mo.md("")
    else:
        _d = calls[calls["h"] == hold.value]
        wide = _d.pivot_table(index=["symbol", "day"], columns="model", values="direction", aggfunc="first")
        # Models with only a few forecasts (AutoGluon is fitted on fewer days) would force almost every
        # stock-day to be dropped, so only models with at least half the most-covered model's rows stay.
        wide = wide[[c for c in wide.columns if wide[c].notna().sum() >= 0.5 * wide.notna().sum().max()]].dropna()
        _names = list(wide.columns)
        _m = np.array([[float((wide[a] == wide[b]).mean()) for b in _names] for a in _names])
        _fig = go.Figure(go.Heatmap(z=_m, x=_names, y=_names, zmin=0, zmax=1, colorscale="Blues",
                                    text=np.round(_m, 2), texttemplate="%{text}"))
        _fig.update_layout(height=60 + 38 * len(_names), margin={"t": 20}, yaxis={"autorange": "reversed"})
        pairs = mo.vstack([
            mo.md(f"## How often two models make the same call ({len(wide)} stock-days, {wide.shape[1]} models)"), _fig,
            mo.md("Near 1.0 means the pair is effectively one model. Near the base rate of 0.4 to 0.5 means they "
                  "see different things, which is what makes a vote worth having."),
        ])
    pairs
    return (wide,)


@app.cell
def _(calls, go, hold, mo, np, pd, problem, wide):
    # Does consensus predict a better trade? Bucket days by the share of models that agree with the majority call.
    if problem or wide.empty:
        consensus = mo.md("")
    else:
        _votes = pd.DataFrame({
            "long": (wide == "long").sum(axis=1), "short": (wide == "short").sum(axis=1),
        })
        _n = wide.shape[1]
        _out = calls[calls["h"] == hold.value].drop_duplicates(["symbol", "day"]).set_index(["symbol", "day"])
        _votes = _votes.join(_out[["actual_return", "cost_bps"]])
        _votes["side"] = np.where(_votes["long"] > _votes["short"], 1, np.where(_votes["short"] > _votes["long"], -1, 0))
        _votes["agree"] = _votes[["long", "short"]].max(axis=1) / _n
        _t = _votes[_votes["side"] != 0].copy()
        _t["net_bps"] = _t["side"] * _t["actual_return"] * 1e4 - _t["cost_bps"]
        _t["bucket"] = pd.cut(_t["agree"], [0, 0.5, 0.7, 0.9, 1.0], labels=["up to 50%", "50-70%", "70-90%", "90-100%"])
        _g = _t.groupby("bucket", observed=True).agg(days=("net_bps", "size"), net=("net_bps", "mean"))
        if _g.empty:
            consensus = mo.callout(mo.md("No days with a clear majority."), kind="info")
        else:
            _fig = go.Figure(go.Bar(x=[str(i) for i in _g.index], y=_g["net"]))
            _fig.update_layout(height=320, margin={"t": 20}, xaxis_title="share of models agreeing with the majority",
                               yaxis_title="net bps per trade")
            _lines = ["| Agreement | Days | Net per trade (bps) |", "|---|---|---|"]
            _lines += [f"| {i} | {int(r.days)} | {r.net:+.1f} |" for i, r in _g.iterrows()]
            _vote = float(_t["net_bps"].mean())
            consensus = mo.vstack([
                mo.md("## Is a day with strong agreement a better day?"), _fig, mo.md("\n".join(_lines)),
                mo.md(f"The simple majority vote of all {_n} models averages **{_vote:+.1f} bps** per trade over "
                      f"{len(_t)} days. Compare that with the best single model on the *leaderboard* notebook. "
                      "If strong agreement does not pay better than weak agreement, a vote adds nothing."),
            ])
    consensus
    return


if __name__ == "__main__":
    app.run()
