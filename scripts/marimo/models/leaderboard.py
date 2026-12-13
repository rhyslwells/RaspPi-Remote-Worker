# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/leaderboard.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/leaderboard.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): every scored daily forecast, the
# same rows the Models page ranks. Writes nothing.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="The model leaderboard",
    css_file="../_theme.css",
)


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
    from utils import notebook_ui as ui

    return BASELINES, config, db, explore, go, mo, np, pd, q, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: the model leaderboard

    Every model side by side for one hold length: how often it called the direction, what it made per
    trade after costs, and how that compares with always-long and with the other models. Then the same
    numbers split by stock, which is where a model with no general edge gives itself away. Every range
    is a block bootstrap, so overlapping trades are not counted as independent evidence. Read only.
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
                "SELECT f.symbol, f.model, f.horizon_bars AS h, substr(f.issued_at, 1, 10) AS day, "
                "f.direction, e.status, e.direction_hit AS hit, "
                "e.pnl_gbp / e.stake_gbp * 10000 AS net_bps, "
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
        hold = mo.ui.dropdown({q.horizon_label(f"1d:{h}"): int(h) for h in _hs},
                              value=q.horizon_label(f"1d:{_hs[0]}"), label="Hold")
        pick = hold
    pick
    return (hold,)


@app.cell
def _(BASELINES, explore, hold, np, pd, problem, scored):
    # One row per model: trades, hit rate, net per trade with a block-bootstrap range, always-long.
    board = pd.DataFrame()
    if not problem:
        _d = scored[scored["h"] == hold.value]
        _rows = []
        for _m, _g in _d.groupby("model"):
            _t = _g[_g["status"] == "scored"]
            # One average per issue day keeps the series in time order for the bootstrap.
            _daily = _g.assign(net=_g["net_bps"].fillna(0)).groupby("day")["net"].mean().to_numpy()
            _mean, _lo, _hi = (explore.block_bootstrap_ci(_daily, block=hold.value)
                               if len(_daily) >= 5 else (np.nan,) * 3)
            _rows.append({
                "model": _m, "kind": "baseline" if _m in BASELINES else "model",
                "scored": len(_g), "trades": len(_t),
                "no_trade_share": 1 - len(_t) / len(_g),
                "hit": float(_t["hit"].mean()) if len(_t) else np.nan,
                "net_bps": _mean, "lo": _lo, "hi": _hi,
                "long_bps": float(_g["long_bps"].mean()),
                "band": float(_g["in_band"].mean()),
            })
        board = pd.DataFrame(_rows).sort_values("net_bps").reset_index(drop=True)
    return (board,)


@app.cell
def _(board, mo, np, problem, ui):
    # The page's own question: is any model clear of both zero and the baselines?
    if problem or board.empty:
        answer = mo.md("")
    else:
        _rule = "a 95% block-bootstrap range entirely above zero"
        _real = board[board["kind"] == "model"]
        _clear = _real[_real["lo"] > 0]
        _best = _real.loc[_real["net_bps"].idxmax()] if not _real.empty else None
        _base = board[board["kind"] == "baseline"]["net_bps"]
        _beat_base = (_best is not None and not _base.empty
                      and _best["net_bps"] > float(_base.max()))
        if _best is None or np.isnan(_best["net_bps"]):
            answer = ui.answer("unknown", "Nothing is scored at this hold yet, so no model can be "
                                          "ranked", _rule)
        elif not _clear.empty:
            answer = ui.answer("good", f"{len(_clear)} of {len(_real)} models are clear of zero; the "
                                       f"best is {_best['model']} at "
                                       f"{_best['net_bps']:+.1f} bps a forecast "
                                       f"({_best['lo']:+.1f} to {_best['hi']:+.1f})", _rule)
        else:
            answer = ui.answer("warn", f"No model is distinguishable from luck at this hold. The best "
                                       f"is {_best['model']} at {_best['net_bps']:+.1f} bps, range "
                                       f"{_best['lo']:+.1f} to {_best['hi']:+.1f}, which includes "
                                       f"zero"
                                       + ("" if _beat_base else ", and it is behind a baseline"),
                               _rule)
    answer
    return


@app.cell
def _(config, ui):
    ui.about(
        f"""
        **The question.** Pooled over every stock, is any model actually making money at this hold
        length - and can that be told apart from luck?

        **The decision it informs.** Which model becomes the pooled fallback for a stock that has no
        model of its own, and whether the whole approach is earning anything at this hold. A hold where
        every range crosses zero is a hold not worth trading.

        **How the money is counted.** Net is after the {config.COST_BPS:.0f} bps cost, averaged over
        **every scored forecast** - a no-trade counts as zero rather than being dropped. That matters:
        it means a model that declines most days is neither flattered nor punished by the days it sat
        out, and the figure is comparable across models that trade at very different rates.

        **Why the range is wide.** A suggestion is issued daily, so at a 5 day hold neighbouring
        trades share four days of the same price move. The bootstrap resamples in blocks of the hold
        length rather than single days, which stops that overlap being counted as independent
        evidence. The honest consequence is a wide interval.

        **The limit to keep in mind.** Pooling across stocks hides that different stocks may want
        different models - a model that is strongly positive on one stock and negative on another
        averages out to "no edge" here. The split by stock at the foot of the page is where that shows,
        and it is why each stock gets its own assigned model rather than the pooled winner.
        """
    )
    return


@app.cell
def _(board, go, mo, np, problem, ui):
    # Conversion: the table and the bar chart said the same thing twice. One horizontal dot plot with
    # intervals replaces both - names read straight on a phone instead of at -40 degrees - and the
    # table moves into the collapsed numbers block.
    if problem or board.empty:
        standings = mo.md("")
    else:
        _ok = board.dropna(subset=["net_bps"])
        _guard = ui.scatter_guard(len(_ok), "models at this hold")
        if _guard is not None:
            standings = _guard
        else:
            _fig = go.Figure(go.Scatter(
                x=_ok["net_bps"], y=_ok["model"], mode="markers", showlegend=False,
                marker=dict(size=12,
                            color=[ui.BASELINE if k == "baseline" else ui.PALETTE[0]
                                   for k in _ok["kind"]]),
                error_x=dict(type="data", symmetric=False,
                             array=_ok["hi"] - _ok["net_bps"],
                             arrayminus=_ok["net_bps"] - _ok["lo"],
                             color=ui.AXIS, thickness=2),
                customdata=np.stack([_ok["trades"], _ok["no_trade_share"] * 100,
                                     _ok["hit"].fillna(-1) * 100, _ok["band"] * 100], axis=-1),
                hovertemplate=("<b>%{y}</b><br>%{x:+.1f} bps a forecast"
                               "<br>%{customdata[0]:.0f} trades, %{customdata[1]:.0f}% no-trade"
                               "<br>hit rate %{customdata[2]:.0f}%, band cover "
                               "%{customdata[3]:.0f}%<extra></extra>")))
            _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
            _fig.add_vline(x=float(board["long_bps"].mean()), line_color=ui.BASELINE,
                           annotation_text="always-long", annotation_position="top")
            _fig.update_layout(xaxis_title="net per scored forecast, bps of stake after costs")

            _lines = ["| Model | Trades | No-trade | Hit rate | Net per forecast (bps), 95% range "
                      "| Always-long (bps) | Band cover |", "|---|---|---|---|---|---|---|"]
            for _r in board.sort_values("net_bps", ascending=False).itertuples():
                _hit = "n/a" if np.isnan(_r.hit) else f"{_r.hit:.0%}"
                _tag = " (baseline)" if _r.kind == "baseline" else ""
                _rng = ("n/a" if np.isnan(_r.net_bps) else
                        f"{_r.net_bps:+.1f} ({_r.lo:+.1f} to {_r.hi:+.1f})")
                _lines.append(f"| {_r.model}{_tag} | {_r.trades} | {_r.no_trade_share:.0%} | {_hit} "
                              f"| {_rng} | {_r.long_bps:+.1f} | {_r.band:.0%} |")

            _real = _ok[_ok["kind"] == "model"]
            _clear = _real[_real["lo"] > 0]
            _bestbase = _ok[_ok["kind"] == "baseline"]["net_bps"]
            if not _clear.empty:
                _verdict = ui.badge("good", f"{', '.join(_clear['model'])} clear of zero on the full "
                                            f"range", "a 95% range above zero")
            elif not _real.empty and not _bestbase.empty and \
                    float(_real["net_bps"].max()) <= float(_bestbase.max()):
                _verdict = ui.badge("bad", "Every real model is behind at least one baseline: nothing "
                                           "here beats carrying the last price forward",
                                    "beating the best baseline")
            else:
                _verdict = ui.badge("warn", f"All {len(_real)} models have ranges that include zero: "
                                            f"the ordering is a best guess, not a finding",
                                    "a 95% range above zero")
            standings = ui.section(
                "The leaderboard",
                ui.figure(_fig, height=120 + 36 * len(_ok), legend=False),
                verdict=_verdict,
                how_to_read=(
                    "One row per model, best at the top. The dot is the average net per scored "
                    "forecast and the bar is the 95% block-bootstrap range. **Grey dots are the "
                    "baselines** - naive and seasonal naive - which are the yardsticks and never a "
                    "pick. The dotted line is break-even and the solid line is always-long.\n\n"
                    "Read the bars, not the order. The ordering of the dots is what the window "
                    "happened to produce; the bars are what it can actually support. If every bar "
                    "crosses the dotted line, the leaderboard has no leader, however confident the "
                    "ranking looks. Hover any row for its trade count, how often it declined to "
                    "trade, its hit rate and its band cover."),
                good=("At least one blue bar sitting entirely to the right of the dotted zero line, "
                      "and to the right of the always-long line too. That is a model making money "
                      "the market was not handing out, by more than resampling can explain - the "
                      "only configuration on this page that justifies trading it."),
                bad=("A grey baseline dot at the top of the chart. Pooled over every stock and every "
                     "day, nothing cleverer than carrying the last price forward did better, which "
                     "means the models are adding cost and complication for nothing at this hold. "
                     "Equally bad: a model far right with a bar stretching well past zero in both "
                     "directions, which is a lottery ticket rather than an edge."),
                unclear=("Every bar overlapping every other bar, or trade counts in double figures "
                         "on the hover. With a few hundred overlapping trades this is the expected "
                         "picture, not a fault - it means wait for more evidence rather than pick "
                         "the top row. *How long until we can tell?* puts a number on the wait."),
                numbers=mo.md("\n".join(_lines)),
            )
    standings
    return


@app.cell
def _(BASELINES, go, hold, mo, np, problem, scored, ui):
    # Model by stock: where does each model work? A heat map is already the right form here.
    if problem:
        bystock = mo.md("")
    else:
        _d = scored[scored["h"] == hold.value].assign(net=lambda x: x["net_bps"].fillna(0))
        _p = _d.pivot_table(index="model", columns="symbol", values="net", aggfunc="mean")
        if _p.shape[1] < 2:
            bystock = ui.scatter_guard(_p.shape[1], "stocks at this hold")
        else:
            _z = _p.to_numpy()
            _fig = go.Figure(go.Heatmap(
                z=_z, x=list(_p.columns), y=list(_p.index), colorscale=list(ui.DIVERGING), zmid=0,
                text=np.round(_z, 1), texttemplate="%{text}", textfont={"size": 11},
                colorbar={"title": "bps", "thickness": 12},
                hovertemplate="<b>%{y}</b> on %{x}<br>%{z:+.1f} bps a forecast<extra></extra>"))
            # Changing sign across stocks is only a fault for a real model: a baseline is not
            # claiming to generalise. So count over models, matching the leaderboard's denominator.
            _names = list(_p.index)
            _real = [_i for _i, _n in enumerate(_names) if _n not in BASELINES]
            _flip = int(sum(1 for _i in _real
                            if np.nanmax(_z[_i]) > 0 and np.nanmin(_z[_i]) < 0))
            bystock = ui.section(
                "The same models, stock by stock",
                ui.figure(_fig, height=120 + 34 * len(_p), legend=False),
                verdict=ui.badge("warn" if _flip else "good",
                                 f"{_flip} of {len(_real)} models make money on some of these stocks "
                                 f"and lose it on others"
                                 if _flip else
                                 f"All {len(_real)} models keep the same sign on every stock",
                                 "one sign across every stock, baselines aside"),
                how_to_read=(
                    "One cell per model and stock: **blue is money made, red is money lost**, and "
                    "the number in the cell is net bps per forecast. Grey means near zero.\n\n"
                    "Read along a row. A row that is blue at one end and red at the other is a model "
                    "with no general edge: its pooled figure in the chart above is an average of "
                    "unrelated luck, and trading it on the stock where it loses would be following "
                    "a number that was never about that stock. Reading down a column instead tells "
                    "you something different - whether a stock is hard for everything. The "
                    "baselines are in the grid for comparison but out of the verdict's count: naive "
                    "changing sign between stocks is not a fault, it is what a yardstick does."),
                good=("Rows that are consistently one colour, and ideally a column or two that is "
                      "blue for most models. Consistency along a row is the only evidence on this "
                      "page that a model has found something general rather than fitted one stock; "
                      "a blue column means the stock itself is tractable."),
                bad=("A patchwork with no pattern, or rows that are strongly blue in one cell and "
                     "strongly red in the next. That is what overfitting looks like from the "
                     "outside, and it is the reason the champion rule assigns a model per stock "
                     "rather than crowning one winner for everything."),
                unclear=("Cells near zero across the board, or a grid with only two or three stocks "
                         "in it. Too little per cell to read a sign from: each cell here is a single "
                         "stock's forecasts, so it is the thinnest evidence on the page."),
            )
    bystock
    return


@app.cell
def _(config, ui):
    ui.foot(
        f"""
        `data/stocks.db`, read-only: every daily forecast with a scored or no-trade eval, joined to
        `forecast_evals`. No window is applied - this is the full record at the chosen hold, unlike the
        champion rule, which looks only at the last {config.CHAMPION_WINDOW_DAYS} days.

        Costs {config.COST_BPS:.0f} bps a trade. Ranges are moving-block bootstraps at 95%, 2000
        resamples, blocks the length of the hold; a model with fewer than 5 scored days gets no range.
        Always-long is `baseline_long_pnl_gbp`: buying the same stocks over the same windows.
        """,
        terms=("bps", "block bootstrap", "no-trade", "hit rate", "independent trades", "edge"),
        see_also=("models/ranking", "models/horizons", "evidence/sample_size"),
    )
    return


if __name__ == "__main__":
    app.run()
