# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/horizons.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/horizons.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): scored daily forecasts, compared
# across the 1, 2, 5, 10 and 21 day hold lengths.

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
    # Stocks: which hold length is worth offering

    The same models, scored at each hold length. A longer hold has a bigger move to catch and costs the
    same 10 bps once, but there are far fewer independent outcomes to judge it on. This puts the hold
    lengths next to each other: hit rate, net per trade, net per day held, how often the models sit out,
    and how wide the noise is. Read only.
    """)
    return


@app.cell
def _(BASELINES, config, db, pd, q):
    problem = None
    scored = pd.DataFrame()
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            scored = pd.DataFrame([dict(r) for r in _conn.execute(
                "SELECT f.symbol, f.model, f.horizon_bars AS h, substr(f.issued_at, 1, 10) AS day, e.status, "
                "e.direction_hit AS hit, e.pnl_gbp / e.stake_gbp * 10000 AS net_bps, "
                "e.baseline_long_pnl_gbp / e.stake_gbp * 10000 AS long_bps, e.in_band "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade')")])
        finally:
            _conn.close()
        if not scored.empty:
            scored = scored[~scored["model"].isin(BASELINES)]
        if scored.empty:
            problem = "No scored forecasts from real models yet. Run a backtest first."
    return problem, scored


@app.cell
def _(explore, mo, np, pd, problem, scored):
    # One row per hold length, all real models and stocks pooled.
    rows = pd.DataFrame()
    if problem:
        table = mo.md("")
    else:
        _r = []
        for _h, _g in scored.groupby("h"):
            _t = _g[_g["status"] == "scored"]
            _daily = _g.assign(net=_g["net_bps"].fillna(0)).groupby("day")["net"].mean().to_numpy()
            _mean, _lo, _hi = explore.block_bootstrap_ci(_daily, block=int(_h)) if len(_daily) >= 5 else (np.nan,) * 3
            _r.append({
                "h": int(_h), "scored": len(_g), "trades": len(_t), "no_trade": 1 - len(_t) / len(_g),
                "hit": float(_t["hit"].mean()) if len(_t) else np.nan,
                "net": _mean, "lo": _lo, "hi": _hi, "per_day": _mean / int(_h),
                "spread": float(_t["net_bps"].std()) if len(_t) > 1 else np.nan,
                "long": float(_g["long_bps"].mean()), "indep": len(_daily) // int(_h),
            })
        rows = pd.DataFrame(_r).sort_values("h").reset_index(drop=True)
        _lines = ["| Hold | Trades | No-trade | Hit rate | Net per forecast (bps), 95% range | Per day held | "
                  "Always-long | Noise (sd, bps) | Independent days |", "|---|---|---|---|---|---|---|---|---|"]
        for _x in rows.itertuples():
            _hit = "n/a" if np.isnan(_x.hit) else f"{_x.hit:.0%}"
            _lines.append(f"| {_x.h} d | {_x.trades} | {_x.no_trade:.0%} | {_hit} | {_x.net:+.1f} "
                          f"({_x.lo:+.1f} to {_x.hi:+.1f}) | {_x.per_day:+.2f} | {_x.long:+.1f} | {_x.spread:.0f} | "
                          f"about {_x.indep} |")
        table = mo.vstack([
            mo.md("## The hold lengths side by side (all real models pooled)"), mo.md("\n".join(_lines)),
            mo.md("Net is averaged over every scored forecast, a no-trade counting as zero. **Per day held** "
                  "divides by the hold, so 21 days is not flattered for simply being longer. **Independent days** "
                  "is the number of non-overlapping windows the history holds: a range that includes zero "
                  "on a small number here says nothing yet."),
        ])
    table
    return (rows,)


@app.cell
def _(go, mo, problem, rows):
    if problem or rows.empty:
        chart = mo.md("")
    else:
        _lab = [f"{h} d" for h in rows["h"]]
        _fig = go.Figure()
        _fig.add_trace(go.Bar(x=_lab, y=rows["net"], name="models, net",
                              error_y={"type": "data", "symmetric": False, "array": rows["hi"] - rows["net"],
                                       "arrayminus": rows["net"] - rows["lo"]}))
        _fig.add_trace(go.Bar(x=_lab, y=rows["long"], name="always-long"))
        _fig.update_layout(barmode="group", height=360, margin={"t": 20}, yaxis_title="bps per forecast, after costs")
        _fig2 = go.Figure(go.Bar(x=_lab, y=rows["hit"] * 100))
        _fig2.add_hline(y=50, line_dash="dot", annotation_text="coin flip")
        _fig2.update_layout(height=300, margin={"t": 20}, yaxis_title="hit rate %", yaxis_range=[30, 80])
        chart = mo.vstack([mo.md("## Net per forecast, by hold"), _fig, mo.md("## Hit rate, by hold"), _fig2,
                           mo.callout(mo.md(
                               "A high hit rate is not profit: the call threshold, costs and the size of the "
                               "wins against the losses all sit between the two. Use net, and always the range."),
                               kind="info")])
    chart
    return


@app.cell
def _(mo, np, problem, rows):
    if problem or rows.empty:
        reading = mo.md("")
    else:
        _ok = rows[(rows["lo"] > 0)]
        _few = rows[rows["indep"] < 12]
        _lines = []
        if len(_ok):
            _lines.append("- Holds whose range sits wholly above zero: " + ", ".join(f"**{h} d**" for h in _ok["h"]) + ".")
        else:
            _lines.append("- **No hold length has a net range wholly above zero**, so none can be told from luck yet.")
        if len(_few):
            _lines.append("- Too few independent windows to judge (under 12): " + ", ".join(f"{h} d" for h in _few["h"])
                          + ". These can only get clearer with more history or more stocks.")
        reading = mo.vstack([mo.md("## Reading it"), mo.md("\n".join(_lines))])
    reading
    return


if __name__ == "__main__":
    app.run()
