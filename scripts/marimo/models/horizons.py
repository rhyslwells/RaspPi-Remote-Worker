# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/horizons.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/horizons.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): scored daily forecasts, compared
# across the 1, 2, 5, 10 and 21 day hold lengths. Baselines are excluded: this page is about the
# hold length, not the models. Writes nothing.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Which hold length",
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
    # Stocks: which hold length is worth offering

    The same models, scored at every hold length. A longer hold has a bigger move to catch and pays the
    cost only once, which argues for holding longer; but it also leaves far fewer independent outcomes
    to judge it on, which argues for not believing the result. This page puts that trade-off in one
    place: net per trade, net per day held, how often the models sit out, and how much independent
    evidence each hold actually has. Read only.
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
                "SELECT f.symbol, f.model, f.horizon_bars AS h, substr(f.issued_at, 1, 10) AS day, "
                "e.status, e.direction_hit AS hit, e.pnl_gbp / e.stake_gbp * 10000 AS net_bps, "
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
def _(explore, np, pd, problem, scored):
    # One row per hold length, all real models and stocks pooled.
    rows = pd.DataFrame()
    if not problem:
        _r = []
        for _h, _g in scored.groupby("h"):
            _t = _g[_g["status"] == "scored"]
            _daily = _g.assign(net=_g["net_bps"].fillna(0)).groupby("day")["net"].mean().to_numpy()
            _mean, _lo, _hi = (explore.block_bootstrap_ci(_daily, block=int(_h))
                               if len(_daily) >= 5 else (np.nan,) * 3)
            _r.append({
                "h": int(_h), "scored": len(_g), "trades": len(_t),
                "no_trade": 1 - len(_t) / len(_g),
                "hit": float(_t["hit"].mean()) if len(_t) else np.nan,
                "net": _mean, "lo": _lo, "hi": _hi, "per_day": _mean / int(_h),
                "spread": float(_t["net_bps"].std()) if len(_t) > 1 else np.nan,
                "long": float(_g["long_bps"].mean()), "indep": len(_daily) // int(_h),
            })
        rows = pd.DataFrame(_r).sort_values("h").reset_index(drop=True)
    return (rows,)


@app.cell
def _(mo, problem, rows, ui):
    # The page's own question: is there a hold worth offering at all?
    if problem or rows.empty:
        answer = mo.md("")
    else:
        _rule = "a 95% range above zero on at least 12 independent windows"
        _clear = rows[(rows["lo"] > 0) & (rows["indep"] >= 12)]
        _thin = rows[rows["indep"] < 12]
        _best = rows.loc[rows["per_day"].idxmax()]
        if not _clear.empty:
            _pick = _clear.loc[_clear["per_day"].idxmax()]
            answer = ui.answer("good", f"The {int(_pick['h'])} day hold earns "
                                       f"{_pick['per_day']:+.2f} bps a day held, range "
                                       f"{_pick['lo']:+.1f} to {_pick['hi']:+.1f} bps a trade, on "
                                       f"{int(_pick['indep'])} independent windows", _rule)
        elif len(_thin) == len(rows):
            answer = ui.answer("unknown", f"No hold has 12 independent windows yet (most has "
                                          f"{int(rows['indep'].max())}), so none can be judged",
                               _rule)
        else:
            answer = ui.answer("warn", f"No hold length can be told apart from luck. The best per day "
                                       f"held is {int(_best['h'])} days at "
                                       f"{_best['per_day']:+.2f} bps, "
                                       f"but its range {_best['lo']:+.1f} to {_best['hi']:+.1f} "
                                       f"includes zero", _rule)
    answer
    return


@app.cell
def _(config, ui):
    ui.about(
        f"""
        **The question.** Which hold length, if any, is worth offering a suggestion at.

        **The decision it informs.** Which holds belong on the Suggestions page. A hold whose range
        crosses zero is not evidence of a losing strategy - it is an absence of evidence either way,
        and offering a suggestion at it means trading on a number the record cannot support.

        **The trade-off this page exists to show.** Holding longer gives a bigger move to aim at and
        pays the {config.COST_BPS:.0f} bps cost only once, so net per trade usually rises with the
        hold. It is the wrong number to compare on. Two corrections matter:

        - **Per day held** divides by the hold, so 21 days is not credited simply for being longer.
          Capital committed for three weeks should be judged against three weeks of the alternative.
        - **Independent windows** is the number of non-overlapping stretches the history holds. A
          21 day hold issued daily produces a great many trades that are nearly the same trade. Under
          about 12 independent windows, a range means almost nothing however tight it looks.

        **How no-trades are counted.** Net is averaged over every scored forecast with a no-trade
        counting as zero, so a hold where the models mostly decline is not flattered by its few
        confident calls.

        **The limit to keep in mind.** All real models and all stocks are pooled here. A hold can look
        flat because one model is good at it and another is bad at it - the leaderboard splits that out.
        """
    )
    return


@app.cell
def _(go, mo, np, problem, rows, ui):
    # Conversion: the nine-column table becomes a dot plot by hold with intervals. Two measures
    # share the chart because the whole point is that they disagree - per trade rises with the
    # hold while per day held need not.
    if problem or rows.empty:
        money = mo.md("")
    else:
        _guard = ui.scatter_guard(len(rows), "hold lengths")
        if _guard is not None:
            money = _guard
        else:
            _lab = [f"{h} d" for h in rows["h"]]
            _fig = go.Figure()
            _fig.add_trace(go.Scatter(
                x=rows["net"], y=_lab, mode="markers", name="net per trade",
                marker=dict(size=12, color=ui.PALETTE[0]),
                error_x=dict(type="data", symmetric=False, array=rows["hi"] - rows["net"],
                             arrayminus=rows["net"] - rows["lo"], color=ui.AXIS, thickness=2),
                customdata=np.stack([rows["trades"], rows["indep"], rows["no_trade"] * 100,
                                     rows["per_day"]], axis=-1),
                hovertemplate=("<b>%{y} hold</b><br>%{x:+.1f} bps a trade"
                               "<br>%{customdata[3]:+.2f} bps a day held"
                               "<br>%{customdata[0]:.0f} trades, about %{customdata[1]:.0f} "
                               "independent<br>%{customdata[2]:.0f}% no-trade<extra></extra>")))
            _fig.add_trace(go.Scatter(
                x=rows["long"], y=_lab, mode="markers", name="always-long",
                marker=dict(size=10, color=ui.BASELINE, symbol="line-ns-open",
                            line=dict(width=2.5, color=ui.BASELINE)),
                hovertemplate="always-long at %{y}: %{x:+.1f} bps<extra></extra>"))
            _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
            _fig.update_layout(xaxis_title="net per forecast, bps of stake after costs")

            _lines = ["| Hold | Trades | No-trade | Hit rate | Net per forecast (bps), 95% range "
                      "| Per day held | Always-long | Noise (sd, bps) | Independent windows |",
                      "|---|---|---|---|---|---|---|---|---|"]
            for _x in rows.itertuples():
                _hit = "n/a" if np.isnan(_x.hit) else f"{_x.hit:.0%}"
                _sd = "n/a" if np.isnan(_x.spread) else f"{_x.spread:.0f}"
                _lines.append(f"| {_x.h} d | {_x.trades} | {_x.no_trade:.0%} | {_hit} | "
                              f"{_x.net:+.1f} ({_x.lo:+.1f} to {_x.hi:+.1f}) | {_x.per_day:+.2f} | "
                              f"{_x.long:+.1f} | {_sd} | about {_x.indep} |")

            _clear = rows[(rows["lo"] > 0) & (rows["indep"] >= 12)]
            _thin = rows[rows["indep"] < 12]
            if not _clear.empty:
                _verdict = ui.badge("good", f"{', '.join(f'{h} d' for h in _clear['h'])} clear of "
                                            f"zero with enough independent windows to mean it",
                                    "a 95% range above zero on 12+ independent windows")
            elif len(_thin) == len(rows):
                _verdict = ui.badge("unknown", f"No hold has 12 independent windows yet; the most is "
                                               f"{int(rows['indep'].max())}",
                                    "at least 12 independent windows")
            else:
                _verdict = ui.badge("warn", "Every hold's range includes zero: the differences between "
                                            "them are not measurable yet",
                                    "a 95% range above zero")
            money = ui.section(
                "The hold lengths side by side",
                ui.figure(_fig, height=140 + 46 * len(rows)),
                verdict=_verdict,
                how_to_read=(
                    "One row per hold length, shortest at the top. The blue dot is net per forecast "
                    "with its 95% block-bootstrap range; the grey tick is what simply buying and "
                    "holding the same stocks over the same windows returned.\n\n"
                    "**Expect the dots to drift right as the hold gets longer** - that is arithmetic, "
                    "not skill: a longer window contains a bigger move and pays the cost once. The "
                    "two things worth reading are whether the bar clears the dotted zero line, and "
                    "whether the blue dot is right of the grey tick. A hold that beats zero but not "
                    "always-long is earning the market's drift, not timing. Hover for net per day "
                    "held, which is the figure that compares holds fairly, and for how many "
                    "independent windows sit behind the number."),
                good=("A bar entirely right of zero and a blue dot clearly right of its grey tick, "
                      "at a hold whose hover shows a dozen or more independent windows. All three "
                      "together mean the hold earns something the market was not handing out, by "
                      "more than resampling can explain, on enough separate evidence to believe."),
                bad=("The grey tick right of the blue dot at every hold. The models are then "
                     "underperforming simply buying the stocks, and the costs and the sitting out "
                     "are what the extra machinery bought. Also bad: the longest hold showing the "
                     "best net per trade *and* the fewest independent windows, which is the shape "
                     "of a number that will move a lot as more history arrives."),
                unclear=("Bars that overlap each other across every hold, or hovers showing single "
                         "figures for independent windows. The hold lengths cannot be ranked from "
                         "this much history; what the page says then is 'not yet', not 'they are "
                         "equal'."),
                numbers=mo.md("\n".join(_lines)),
            )
    money
    return


@app.cell
def _(go, mo, np, problem, rows, ui):
    # The hit rate kept its own view, but as a dot plot on one axis rather than a bar chart with a
    # clipped y range, which made small differences look large.
    if problem or rows.empty:
        hits = mo.md("")
    else:
        _ok = rows.dropna(subset=["hit"])
        _guard = ui.scatter_guard(len(_ok), "hold lengths with scored trades")
        if _guard is not None:
            hits = _guard
        else:
            _fig = go.Figure(go.Scatter(
                x=_ok["hit"] * 100, y=[f"{h} d" for h in _ok["h"]], mode="markers", showlegend=False,
                marker=dict(size=12, color=ui.PALETTE[0]),
                customdata=np.stack([_ok["trades"], _ok["net"]], axis=-1),
                hovertemplate=("<b>%{y} hold</b><br>%{x:.0f}% of %{customdata[0]:.0f} trades called "
                               "the direction<br>net %{customdata[1]:+.1f} bps<extra></extra>")))
            _fig.add_vline(x=50, line_color=ui.BASELINE, line_dash="dot",
                           annotation_text="coin flip", annotation_position="top")
            _fig.update_layout(xaxis_title="share of placed trades that called the direction, %")
            _above = _ok[_ok["hit"] > 0.5]
            # Right more often than not AND making money is the only good case: being right
            # often while losing money is the sizing problem the notes below describe.
            _paid = _ok[(_ok["hit"] > 0.5) & (_ok["lo"] > 0)]
            _hollow = _ok[(_ok["hit"] > 0.5) & (_ok["net"] <= 0)]
            if len(_paid):
                _hit_verdict = ui.badge("good", f"{len(_paid)} of {len(_ok)} holds call the direction "
                                                f"more often than a coin and turn that into money",
                                        "above 50% and a net range above zero")
            elif len(_hollow):
                _hit_verdict = ui.badge("warn", f"{len(_above)} of {len(_ok)} holds beat a coin flip, "
                                                f"but {len(_hollow)} of those still "
                                                f"{'loses' if len(_hollow) == 1 else 'lose'} money: "
                                                f"the losses are bigger than the wins",
                                        "above 50% and a net range above zero")
            else:
                _hit_verdict = ui.badge("warn", f"{len(_above)} of {len(_ok)} holds beat a coin flip, "
                                                f"but none has a net range clear of zero",
                                        "above 50% and a net range above zero")
            hits = ui.section(
                "Calling the direction, by hold",
                ui.figure(_fig, height=120 + 40 * len(_ok), legend=False),
                verdict=_hit_verdict,
                how_to_read=(
                    "The share of **placed** trades whose direction was right - no-trades are not "
                    "counted here, unlike the money chart above. The dotted line is a coin flip.\n\n"
                    "This chart is deliberately on a full axis rather than a zoomed one, because a "
                    "hit rate of 52% against 48% looks dramatic on a cropped scale and means very "
                    "little. Treat it as a sanity check, never as the decision: a high hit rate with "
                    "a negative net means many small wins and a few large losses, which is the "
                    "classic way a strategy that looks right loses money. The call threshold, the "
                    "costs and the size of wins against losses all sit between this number and "
                    "profit."),
                good=("Dots a little right of the dotted line at the holds that also made money in "
                      "the chart above. Agreement between the two is reassuring; it means the profit "
                      "came from being right often rather than from one lucky outsized win."),
                bad=("A dot well right of the line at a hold whose net is negative. The direction "
                     "was called more often than not and money was still lost, which means the "
                     "losses are bigger than the wins - a sizing and threshold problem that no "
                     "amount of forecasting accuracy will fix."),
                unclear=("Everything within two or three points of 50%, which is the usual picture. "
                         "Hit rate is the noisiest measure on the page and the least connected to "
                         "profit; the money chart above is the one to decide on."),
            )
    hits
    return


@app.cell
def _(config, ui):
    ui.foot(
        f"""
        `data/stocks.db`, read-only: every daily forecast with a scored or no-trade eval, joined to
        `forecast_evals`, with the baselines removed - this page compares hold lengths, so naive and
        seasonal naive would only pull every hold toward the same place. All real models and all stocks
        are pooled at each hold.

        Costs {config.COST_BPS:.0f} bps a trade, charged once per trade whatever the hold. Ranges are
        moving-block bootstraps at 95%, 2000 resamples, blocks the length of the hold. "Independent
        windows" is scored days divided by the hold: a rough count of non-overlapping stretches, and
        the honest denominator for how much this page really knows.
        """,
        terms=("bps", "block bootstrap", "independent trades", "no-trade", "hit rate", "exposure"),
        see_also=("models/leaderboard", "evidence/sample_size", "results/headline"),
    )
    return


if __name__ == "__main__":
    app.run()
