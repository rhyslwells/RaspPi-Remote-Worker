# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/stocks_suggestion.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/stocks_suggestion.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path) through the dashboard's own
# queries (scripts/stocks/dashboard/queries.py), so every number matches the Suggestions page.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys

    import marimo as mo
    import plotly.graph_objects as go

    # The notebooks live in scripts/marimo/; shared code (utils/, stocks/) is one level up.
    sys.path.insert(0, str(mo.notebook_dir().parent))
    from stocks.collector import config, db
    from stocks.dashboard import decision
    from stocks.dashboard import queries as q

    return config, db, decision, go, mo, q


@app.cell
def _(mo):
    mo.md("""
    # Stocks: reading a suggestion

    Takes one stock's latest forecast and explains each number on its Suggestions card: the median,
    the q10 to q90 band, p_up, the call, and the expected profit in pounds. Then it checks the band and
    p_up against how that model has actually scored. Read only.
    """)
    return


@app.cell
def _(mo):
    mo.accordion(
        {
            "About this page": mo.md(
                """
                A suggestion is one model's forecast for one stock and one hold length, turned into a trade:
                buy (or sell short) at the close the forecast was made from, close the trade at the target
                day's close. Pick a stock and a hold length; "Assigned model" shows the forecast the
                dashboard would suggest. You can also pick any model to read its forecast.

                Model details are in `docs/models.md`. Why a model is the assigned one is the
                *Stocks: why this model* notebook.
                """
            )
        }
    )
    return


@app.cell
def _(config, q):
    problem = None
    stocks, daily, model_names = [], [], []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        try:
            stocks = q.symbols()
            daily = [k for k in q.horizons() if q.is_daily(k)]
            model_names = q.models()
        except Exception as exc:
            problem = f"Could not read the database: {exc}"
        if problem is None and not daily:
            problem = "No daily forecasts yet (run stocks_forecast backtest or run)."
    return daily, model_names, problem, stocks


@app.cell
def _(daily, mo, model_names, problem, q, stocks):
    if problem:
        stock = hold = model = None
        controls = mo.callout(mo.md(problem), kind="warn")
    else:
        stock = mo.ui.dropdown({s["ticker"]: s["yahoo"] for s in stocks}, value=stocks[0]["ticker"], label="Stock")
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in daily}, value=q.horizon_label(daily[0]), label="Hold")
        model = mo.ui.dropdown(
            {"Assigned model": q.AUTO_MODEL, **{m: m for m in model_names}}, value="Assigned model", label="Model"
        )
        controls = mo.hstack([stock, hold, model], justify="start", wrap=True)
    controls
    return hold, model, stock


@app.cell
def _(hold, model, problem, q, stock):
    # The forecast to explain, picked the way the Suggestions page picks it.
    fc = info = chosen = None
    is_auto = False
    if not problem:
        chosen, is_auto = q.resolve_model(model.value, hold.value, stock.value)
        info = q.symbol_info(stock.value)
        if chosen:
            fc = q.latest_forecast(stock.value, chosen, hold.value)
    return chosen, fc, info, is_auto


@app.cell
def _(chosen, config, decision, fc, hold, info, is_auto, mo, problem, q):
    if problem:
        explained = mo.md("")
    elif chosen is None:
        explained = mo.callout(
            mo.md(
                "**No model is assigned** to this stock at this hold length, and no model has earned the pooled "
                "title either, so the dashboard suggests nothing. That is deliberate: it will not fall back to "
                "an unproven model. Pick a model in the dropdown to read its forecast anyway."
            ),
            kind="warn",
        )
    elif fc is None:
        explained = mo.callout(mo.md(f"{chosen} has not issued a forecast for this stock and hold yet."), kind="warn")
    else:
        _cur = info["currency"]
        _day = fc["issued_at"][:10]

        def _p(price):
            return q.price_text(price, _cur, _day)

        def _mv(price):
            return f"{(price / fc['last_close'] - 1) * 100:+.2f}%"

        _idea = decision.trade_idea(fc)
        _thr = config.DIRECTION_THRESHOLD_BPS / 100
        _issued = q.to_local(fc["issued_at"], info["tz"]).strftime("%a %d %b %Y %H:%M")
        _target = q.to_local(fc["target_ts"], info["tz"]).strftime("%a %d %b %Y %H:%M")
        _who = f"**{chosen}** (the assigned model)" if is_auto else f"**{chosen}** (chosen by hand)"
        _call = {"long": "**Buy** (long)", "short": "**Sell short**", "no_trade": "**No trade**"}[fc["direction"]]
        _lines = [
            f"## {info['ticker']}, {q.horizon_label(hold.value)}, from {_who}",
            "",
            f"Issued at the close on {_issued} (exchange time), for the close on {_target}.",
            "",
            "| Number | Value | What it means |",
            "|---|---|---|",
            f"| Last close | {_p(fc['last_close'])} | The price the trade would open at: the close the model last saw. |",
            f"| Median | {_p(fc['pred_close'])} ({_mv(fc['pred_close'])}) | The model's middle outcome: as likely to "
            "finish above as below. The call and the expected profit come from this one number. |",
            f"| Low (q10) | {_p(fc['q10'])} ({_mv(fc['q10'])}) | 1 in 10 chance of finishing lower, by the model's reckoning. |",
            f"| High (q90) | {_p(fc['q90'])} ({_mv(fc['q90'])}) | 1 in 10 chance of finishing higher. Between the two: "
            "the 80% band. |",
            f"| p_up | {fc['p_up']:.0%} | The model's chance that the price ends above the last close. 50% is a coin "
            "toss. |",
            f"| Call | {_call} | Long if the median move is above +{_thr:g}%, short if below -{_thr:g}%, otherwise no "
            "trade (the move would not cover costs and noise). |",
        ]
        if _idea:
            for _c in _idea["cases"]:
                _lines.append(
                    f"| {_c['case']} | £{_c['pnl']:+.2f} | On a £{_idea['stake']:.0f} stake after "
                    f"£{_idea['cost']:.2f} of costs ({config.COST_BPS:.0f} bps). |"
                )
        _notes = [
            "**How the band is made.** For the rule and statistical models the band is the median plus or minus "
            "1.28 times recent volatility (the last 60 daily returns, scaled by the square root of the hold). It "
            "says how much the stock has been moving, not how sure the model is: every one of those models shares "
            "the same band width on a given day. p_up comes from the same assumption (a bell curve centred on the "
            "median), so a small median move against a wide band gives a p_up near 50%.",
            "**Expected profit** is the Expected (median) row: the stake times the median move, minus costs. It is "
            "the figure the Suggestions page sorts by. It ignores the pound moving against the stock's currency.",
        ]
        if fc["direction"] == "no_trade":
            _notes.insert(0, f"**No trade:** the median move {_mv(fc['pred_close'])} is inside the +/-{_thr:g}% "
                             "threshold, so this forecast places no trade and scores £0.")
        explained = mo.vstack([mo.md("\n".join(_lines)), *[mo.md(n) for n in _notes]])
    explained
    return


@app.cell
def _(fc, go, info, mo, problem, q, stock):
    # The forecast drawn on the last few months of closes.
    if problem or fc is None:
        fan = mo.md("")
    else:
        _bars = q.bars_1d(stock.value, 120)
        _rate = q.gbp_rate(info["currency"], fc["issued_at"][:10]) or 1.0
        _target_day = q.to_local(fc["target_ts"], info["tz"]).date().isoformat()
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=_bars["date"], y=_bars["close"] / _rate, mode="lines", name="close"))
        _fig.add_trace(
            go.Scatter(
                x=[_target_day], y=[fc["pred_close"] / _rate], mode="markers", name="median, q10 to q90",
                marker=dict(size=10),
                error_y=dict(type="data", symmetric=False, array=[(fc["q90"] - fc["pred_close"]) / _rate],
                             arrayminus=[(fc["pred_close"] - fc["q10"]) / _rate]),
            )
        )
        _fig.update_layout(height=320, yaxis_title="£ per share" if _rate != 1.0 or info["currency"] in ("GBP", "GBp")
                           else f"{info['currency']} per share", margin=dict(l=50, r=10, t=10, b=40),
                           legend=dict(orientation="h", y=-0.2))
        fan = mo.vstack([mo.md("*Chart: the last 120 days of closes and the forecast at its target day.*"),
                         mo.as_html(_fig)])
    fan
    return


@app.cell
def _(chosen, db, decision, fc, hold, mo, problem, q, stock):
    # Does the model's own uncertainty hold up? Compare what it claimed with what happened.
    if problem or fc is None:
        check = mo.md("")
    else:
        _rec = q.track_record(stock.value, chosen, hold.value)
        _verdict = decision.verdict(fc, _rec)
        _size, _n = q.parse_horizon(hold.value)
        _conn = db.connect_ro()
        try:
            _rows = _conn.execute(
                "SELECT f.p_up, e.actual_return FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "WHERE f.model = ? AND f.bar_size = ? AND f.horizon_bars = ? AND e.status IN ('scored','no_trade')",
                (chosen, _size, _n),
            ).fetchall()
        finally:
            _conn.close()
        _bins = [(0, 0.4), (0.4, 0.47), (0.47, 0.53), (0.53, 0.6), (0.6, 1.01)]
        _cal = ["| Model said p_up | Forecasts | Actually went up |", "|---|---|---|"]
        for _lo, _hi in _bins:
            _sel = [r["actual_return"] > 0 for r in _rows if _lo <= r["p_up"] < _hi]
            if _sel:
                _cal.append(f"| {_lo:.0%} to {min(_hi, 1):.0%} | {len(_sel)} | {sum(_sel) / len(_sel):.0%} |")
        _cov = "n/a" if _rec["coverage"] is None else f"{_rec['coverage']:.0%}"
        _hit = ("n/a" if _rec["hit_rate"] is None else
                f"{_rec['hit_rate']:.0%} (95% range {_rec['hit_lo']:.0%} to {_rec['hit_hi']:.0%})")
        check = mo.vstack(
            [
                mo.md("## Does this model's uncertainty hold up?"),
                mo.callout(mo.md(f"**Verdict on the card: {_verdict['label']}.** {_verdict['why']}"),
                           kind={"success": "success", "warning": "warn", "danger": "danger"}.get(_verdict["colour"],
                                                                                                    "neutral")),
                mo.md(
                    f"On this stock, {chosen} has {_rec['n_scored']} scored forecasts at this hold "
                    f"({_rec['n_trades']} trades, {_rec['n_no_trade']} no-trade calls).\n\n"
                    f"- **Band coverage:** the band claims 80%; the actual close landed inside it **{_cov}** of the "
                    "time. Well under 80% means the band is too narrow (surprises are bigger than it admits); well "
                    "over means it is too wide.\n"
                    f"- **Direction hit rate:** {_hit}. A range that includes 50% means the calls are not yet "
                    "distinguishable from a coin toss."
                ),
                mo.md(
                    "**Is p_up honest?** All stocks pooled, this hold length. If p_up means what it says, forecasts "
                    "with p_up near 60% should go up about 60% of the time.\n\n" + "\n".join(_cal)
                    if len(_cal) > 2 else "No scored forecasts yet to check p_up against."
                ),
            ]
        )
    check
    return


if __name__ == "__main__":
    app.run()
