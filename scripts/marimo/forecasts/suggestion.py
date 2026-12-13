# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/forecasts/suggestion.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/forecasts/suggestion.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path) through the dashboard's own
# queries (scripts/stocks/dashboard/queries.py), so every number matches the Suggestions page.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Reading a suggestion",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import plotly.graph_objects as go

    # The notebooks live in scripts/marimo/<folder>/; shared code (utils/, stocks/) is two levels up.
    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config, db
    from stocks.dashboard import decision
    from stocks.dashboard import queries as q
    from utils import notebook_ui as ui

    return config, db, decision, go, mo, q, ui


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
def _(config, q):
    problem = None
    stocks, daily, model_names = [], [], []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        try:
            stocks = q.symbols()
            daily = q.horizons()
            model_names = q.models()
        except Exception as exc:
            problem = f"Could not read the database: {exc}"
        if problem is None and not daily:
            problem = "No daily forecasts yet (run stocks_forecast backtest or run)."
    return daily, model_names, problem, stocks


@app.cell
def _(daily, mo, model_names, problem, q, stocks):
    # Built here, shown in the controls row below the page's answer.
    if problem:
        stock = hold = model = None
    else:
        stock = mo.ui.dropdown({s["ticker"]: s["yahoo"] for s in stocks}, value=stocks[0]["ticker"],
                               label="Stock")
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in daily}, value=q.horizon_label(daily[0]),
                              label="Hold")
        model = mo.ui.dropdown({"Assigned model": q.AUTO_MODEL, **{m: m for m in model_names}},
                               value="Assigned model", label="Model")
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
def _(chosen, decision, fc, hold, problem, q, stock):
    # How this model has actually scored on this stock: the card's own verdict comes from it.
    rec = card_verdict = None
    if not problem and fc is not None:
        rec = q.track_record(stock.value, chosen, hold.value)
        card_verdict = decision.verdict(fc, rec)
    return card_verdict, rec


@app.cell
def _(card_verdict, chosen, config, fc, info, mo, problem, ui):
    # The page's own question: should this suggestion be trusted, and what is it saying?
    if problem:
        answer = mo.md("")
    elif chosen is None:
        answer = ui.answer("unknown", "No model is assigned to this stock at this hold length, so the "
                                      "dashboard suggests nothing - which is a valid answer, not a gap",
                          "a champion per stock and hold, from OBJECTIVE.md")
    elif fc is None:
        answer = ui.answer("unknown", f"{chosen} has not issued a forecast for this stock and hold yet",
                          "a forecast from the assigned model")
    else:
        _state = {"success": "good", "warning": "warn", "danger": "bad"}.get(card_verdict["colour"], "unknown")
        if fc["direction"] == "no_trade":
            # The card's verdict is the call itself here, not a judgement on the model's uncertainty.
            answer = ui.answer("unknown", f"No trade on {info['ticker']}: {card_verdict['why']} There is "
                                         f"nothing to decide, which is the system working, not failing.",
                              f"the +/-{config.DIRECTION_THRESHOLD_BPS / 100:g}% no-trade threshold")
        else:
            _call = "Buy" if fc["direction"] == "long" else "Sell short"
            answer = ui.answer(_state, f"{_call} on {info['ticker']}, and the model's own uncertainty rates "
                                       f"as {card_verdict['label'].lower()}: {card_verdict['why']}",
                              "the band's own 80% claim and a 50% coin toss")
    answer
    return


@app.cell
def _(ui):
    ui.about(
        """
        **The question.** The Suggestions page shows a card of numbers. This page asks what each of them
        actually means, and - more usefully - whether that model's numbers have historically been worth
        believing on this stock.

        **What a suggestion is.** One model's forecast for one stock and one hold length, turned into a
        trade: buy (or sell short) at the close the forecast was made from, close the trade at the target
        day's close. Pick a stock and a hold length; "Assigned model" shows the forecast the dashboard would
        suggest. You can also pick any model by hand to read its forecast, which is how to see what a model
        that was *not* picked is saying.

        **What you can decide from this page**

        - *A call with a band that has held up and a hit rate clear of 50%:* the card is worth acting on, as
          far as any single card is.
        - *A confident-looking median inside a band that has not held up:* the model is understating its own
          uncertainty, and the call is worth less than it looks.
        - *No assigned model:* no trade, deliberately. The dashboard will not fall back to an unproven model.

        **What it does not tell you**

        - *Why this model was picked.* That is the *why this model* notebook, which shows it against every
          rival and the assignment rule.
        - *That the band means confidence.* For the rule and statistical models the band is recent
          volatility, shared by every one of those models on a given day - it says how much the stock has
          been moving, not how sure the model is.
        - *Anything about currency.* The expected profit ignores the pound moving against the stock's
          currency, and model details are in `docs/models.md`.
        """
    )
    return


@app.cell
def _(hold, mo, model, problem, stock, ui):
    ui.missing(problem) if problem else mo.hstack([stock, hold, model], justify="start", wrap=True)
    return


@app.cell
def _(chosen, config, decision, fc, hold, info, is_auto, mo, problem, q, ui):
    # The card, number by number. Every cell here is a name or a meaning, not a measure, so it stays a
    # table under the plot-over-table rule.
    if problem:
        explained = mo.md("")
    elif chosen is None:
        explained = ui.missing(
            "**No model is assigned** to this stock at this hold length, and no model has earned the pooled "
            "title either, so the dashboard suggests nothing. That is deliberate: it will not fall back to "
            "an unproven model. Pick a model in the dropdown to read its forecast anyway.")
    elif fc is None:
        explained = ui.missing(f"{chosen} has not issued a forecast for this stock and hold yet.")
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
            f"Issued at the close on {_issued} (exchange time), for the close on {_target}, from {_who}.",
            "",
            "| Number | Value | What it means |",
            "|---|---|---|",
            f"| Last close | {_p(fc['last_close'])} | The price the trade would open at: the close the model "
            "last saw. |",
            f"| Median | {_p(fc['pred_close'])} ({_mv(fc['pred_close'])}) | The model's middle outcome: as "
            "likely to finish above as below. The call and the expected profit come from this one number. |",
            f"| Low (q10) | {_p(fc['q10'])} ({_mv(fc['q10'])}) | 1 in 10 chance of finishing lower, by the "
            "model's reckoning. |",
            f"| High (q90) | {_p(fc['q90'])} ({_mv(fc['q90'])}) | 1 in 10 chance of finishing higher. Between "
            "the two: the 80% band. |",
            f"| p_up | {fc['p_up']:.0%} | The model's chance that the price ends above the last close. 50% is "
            "a coin toss. |",
            f"| Call | {_call} | Long if the median move is above +{_thr:g}%, short if below -{_thr:g}%, "
            "otherwise no trade (the move would not cover costs and noise). |",
        ]
        if _idea:
            for _c in _idea["cases"]:
                _lines.append(
                    f"| {_c['case']} | £{_c['pnl']:+.2f} | On a £{_idea['stake']:.0f} stake after "
                    f"£{_idea['cost']:.2f} of costs ({config.COST_BPS:.0f} bps). |")
        _extra = ""
        if fc["direction"] == "no_trade":
            _extra = (f"\n\n**No trade:** the median move {_mv(fc['pred_close'])} is inside the "
                      f"+/-{_thr:g}% threshold, so this forecast places no trade and scores £0.")
        explained = ui.section(
            f"{info['ticker']}, {q.horizon_label(hold.value)}: the card, number by number",
            mo.md("\n".join(_lines) + _extra),
            how_to_read=(
                "Read it top to bottom: the price it opens at, the middle outcome, the band either side of "
                "it, the chance of going up, and what that adds up to as a call and as pounds.\n\n"
                "**How the band is made.** For the rule and statistical models the band is the median plus "
                "or minus 1.28 times recent volatility (the last 60 daily returns, scaled by the square root "
                "of the hold). It says how much the stock has been moving, not how sure the model is: every "
                "one of those models shares the same band width on a given day. p_up comes from the same "
                "assumption - a bell curve centred on the median - so a small median move against a wide "
                "band gives a p_up near 50%.\n\n"
                "**Expected profit** is the Expected (median) row: the stake times the median move, minus "
                "costs. It is the figure the Suggestions page sorts by, and it ignores the pound moving "
                "against the stock's currency."),
            good=("A median move comfortably outside the no-trade threshold, with a p_up away from 50%, on a "
                  "model whose band has held up in the section below. The three agreeing is the case where "
                  "the card is saying one coherent thing."),
            bad=("A large median move with a p_up near 50%. That combination means the band is so wide that "
                 "the direction is nearly a coin toss, and the expected-profit figure is being driven by a "
                 "number the model is not confident about."),
            unclear=("A no-trade call, which is most cards most days, and is the system working rather than "
                     "failing. It means the expected move does not cover costs, so there is nothing to "
                     "decide."),
        )
    explained
    return


@app.cell
def _(fc, go, info, mo, problem, q, stock, ui):
    # The forecast drawn on the last few months of closes.
    if problem or fc is None:
        fan = mo.md("")
    else:
        _bars = q.bars_1d(stock.value, 120)
        _rate = q.gbp_rate(info["currency"], fc["issued_at"][:10]) or 1.0
        _target_day = q.to_local(fc["target_ts"], info["tz"]).date().isoformat()
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=_bars["date"], y=_bars["close"] / _rate, mode="lines", name="close",
                                  line={"color": ui.PALETTE[0], "width": 2}))
        _fig.add_trace(go.Scatter(
            x=[_target_day], y=[fc["pred_close"] / _rate], mode="markers", name="median, q10 to q90",
            marker={"size": 11, "color": ui.PALETTE[1]},
            error_y={"type": "data", "symmetric": False,
                     "array": [(fc["q90"] - fc["pred_close"]) / _rate],
                     "arrayminus": [(fc["pred_close"] - fc["q10"]) / _rate],
                     "color": ui.PALETTE[1], "thickness": 2, "width": 6}))
        _fig.update_layout(yaxis_title="£ per share" if _rate != 1.0 or info["currency"] in ("GBP", "GBp")
                           else f"{info['currency']} per share")
        fan = ui.section(
            "The forecast, drawn",
            ui.figure(_fig, height=340),
            how_to_read=(
                "The last 120 days of closes, with the forecast placed at the day it is for. The marker is "
                "the median and the whisker is the q10 to q90 band, so the whisker's height against the "
                "recent wiggle of the line is the honest picture of how much this forecast narrows things "
                "down.\n\n"
                "Prices are converted to pounds where a rate is stored for the issue day, which is why the "
                "axis label changes with the stock."),
            good=("A band noticeably tighter than the recent swings of the line, with the median clearly "
                  "off the last close. That is a forecast making a real claim."),
            bad=("A band as tall as several months of the line's own movement. The forecast is then saying "
                 "little more than 'the stock will keep moving as it has been', whatever the median says."),
            unclear=("A median almost on top of the last close. The model is predicting no change, which is "
                     "the naive baseline, and there is nothing to act on either way."),
        )
    fan
    return


@app.cell
def _(card_verdict, chosen, db, fc, go, hold, mo, problem, q, rec, ui):
    # Conversion (e): the p_up calibration table became a calibration curve against the diagonal.
    if problem or fc is None:
        check = mo.md("")
    else:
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
        _pts, _cal = [], ["| Model said p_up | Forecasts | Actually went up |", "|---|---|---|"]
        for _lo, _hi in _bins:
            _sel = [r["actual_return"] > 0 for r in _rows if _lo <= r["p_up"] < _hi]
            if _sel:
                _pts.append(((_lo + min(_hi, 1)) / 2, sum(_sel) / len(_sel), len(_sel),
                             f"{_lo:.0%} to {min(_hi, 1):.0%}"))
                _cal.append(f"| {_lo:.0%} to {min(_hi, 1):.0%} | {len(_sel)} | {sum(_sel) / len(_sel):.0%} |")

        _guard = ui.scatter_guard(len(_pts), "p_up bands")
        if _guard is not None:
            _chart = _guard
        else:
            _fig = go.Figure()
            _fig.add_trace(go.Scatter(x=[0.3, 0.75], y=[0.3, 0.75], mode="lines", showlegend=False,
                                      line={"color": ui.AXIS, "dash": "dot", "width": 1},
                                      hovertemplate="perfectly calibrated<extra></extra>"))
            _fig.add_trace(go.Scatter(
                x=[p[0] for p in _pts], y=[p[1] for p in _pts], mode="markers+lines", showlegend=False,
                marker={"size": [max(8, min(22, 7 + p[2] ** 0.5)) for p in _pts], "color": ui.PALETTE[0]},
                line={"color": ui.PALETTE[0], "width": 2},
                customdata=[(p[2], p[3]) for p in _pts],
                hovertemplate="said %{customdata[1]}: went up %{y:.0%} of %{customdata[0]} forecasts"
                              "<extra></extra>"))
            _fig.update_layout(xaxis_title="what the model said (p_up)",
                               yaxis_title="how often it actually went up",
                               xaxis={"tickformat": ".0%"}, yaxis={"tickformat": ".0%"})
            _chart = ui.figure(_fig, height=360, legend=False)

        _cov = "n/a" if rec["coverage"] is None else f"{rec['coverage']:.0%}"
        _hit = ("n/a" if rec["hit_rate"] is None else
                f"{rec['hit_rate']:.0%} (95% range {rec['hit_lo']:.0%} to {rec['hit_hi']:.0%})")
        check = ui.section(
            "Does this model's uncertainty hold up?",
            mo.vstack([
                mo.md(
                    f"On this stock, {chosen} has {rec['n_scored']} scored forecasts at this hold "
                    f"({rec['n_trades']} trades, {rec['n_no_trade']} no-trade calls).\n\n"
                    f"- **Band coverage:** the band claims 80%; the actual close landed inside it "
                    f"**{_cov}** of the time.\n"
                    f"- **Direction hit rate:** {_hit}."),
                mo.md("**Is p_up honest?** All stocks pooled, this hold length."),
                _chart,
            ], gap=0.4),
            verdict=ui.badge({"success": "good", "warning": "warn", "danger": "bad"}.get(
                card_verdict["colour"], "unknown"),
                f"The card's verdict: {card_verdict['label']} - {card_verdict['why']}",
                "80% band coverage and a hit rate clear of 50%"),
            how_to_read=(
                "The dotted diagonal is a perfectly honest model: when it says 60%, the price goes up 60% of "
                "the time. The line is what this model actually did, one point per p_up band, with the "
                "marker size showing how many forecasts sit behind each point.\n\n"
                "**Above** the diagonal the model is too cautious - things went up more often than it said. "
                "**Below** it, too confident. Band coverage is the same question for the band rather than "
                "the direction: well under 80% means the band is too narrow and surprises are bigger than it "
                "admits; well over means it is too wide to be useful."),
            good=("The line tracking the diagonal, and coverage near 80%. That is a model whose stated "
                  "uncertainty can be taken at face value, which is what makes the band on the card worth "
                  "reading at all."),
            bad=("A line well below the diagonal, especially at the confident end: the model says 60% and "
                 "gets 45%. Combined with coverage well under 80% it means every number on the card "
                 "overstates what the model knows."),
            unclear=("Few points, or small markers. Each point needs dozens of forecasts before its height "
                     "means anything, and with one or two bands populated there is no shape to read - which "
                     "is why the chart is replaced by a note until at least two bands have data."),
            numbers=mo.md("\n".join(_cal)) if len(_cal) > 2 else None,
        )
    check
    return


@app.cell
def _(ui):
    ui.foot(
        """
        Read from `data/stocks.db`, read-only, through the dashboard's own
        `scripts/stocks/dashboard/queries.py` (`latest_forecast`, `resolve_model`, `track_record`,
        `price_text`, `gbp_rate`) and `dashboard/decision.py` (`trade_idea`, `verdict`), so every number
        here matches the Suggestions card. Nothing is written.

        The calibration chart is the one thing computed on this page: `p_up` against the realised direction
        for every scored forecast of this model at this hold length, all stocks pooled, in five bands. It is
        pooled on purpose - per stock there are nowhere near enough forecasts for the shape to mean anything.

        Model details, including how each one builds its band, are in [docs/models.md](../../docs/models.md).
        """,
        terms=("q10 to q90", "hit rate", "no-trade", "bps", "champion"),
        see_also=("models/ranking", "forecasts/price_forecasts", "forecasts/accuracy"),
    )
    return


if __name__ == "__main__":
    app.run()
