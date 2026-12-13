# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/forecasts/vintages.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/forecasts/vintages.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): the stored forecast paths (forecast_paths,
# schema v9) and the daily bars they are scored against. Writes nothing. The scoring is
# dashboard/vintages.py, the same module the Vintages page uses, so the numbers match it.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="How a forecast changes as it is re-made",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from stocks.dashboard import vintages as v
    from utils import notebook_ui as ui

    return config, db, go, mo, np, q, ui, v


@app.cell
def _(mo):
    mo.md("""
    # Stocks: how a forecast changes as it is re-made

    Every night each model forecasts the next month of closes, and that whole path is kept. So one future day
    has been predicted many times over, by the same model, with a day more data each time. This watches a
    single day being predicted again and again, then asks how far ahead the forecasts are worth anything and
    whether the bands are honest. Read only.
    """)
    return


@app.cell
def _(q):
    problem, syms = None, []
    if not q.database_available():
        problem = "No stock data yet: the database does not exist."
    else:
        syms = [s["yahoo"] for s in q.symbols() if q.vintage_models(s["yahoo"])]
        if not syms:
            problem = ("No forecast paths stored yet (they arrive with schema v9: a backtest or a live run "
                       "writes them). Run `python scripts/stocks/forecast.py backtest` first.")
    return problem, syms


@app.cell
def _(mo, problem, syms):
    # Built here, shown in the controls row below the page's answer.
    stock = None if problem else mo.ui.dropdown(syms, value=syms[0], label="Stock")
    return (stock,)


@app.cell
def _(mo, problem, q, stock):
    if problem:
        model, why = None, ""
    else:
        _have = q.vintage_models(stock.value)
        _auto = q.vintage_auto(stock.value)
        _default = _auto["model"] if _auto["model"] in _have else _have[0]
        model = mo.ui.dropdown(_have, value=_default, label="Model")
        why = ("this stock's assigned (champion) model" if _auto["why"] == "assigned"
               else "no champion for this stock yet, so the newest real model")
    return model, why


@app.cell
def _(model, problem, q, stock):
    # Every stored vintage for this stock and model, with the closes that have since happened.
    if problem:
        days, paths, actuals = [], None, {}
    else:
        days = q.vintage_days(stock.value, model.value, limit=120)
        paths = q.vintage_paths(stock.value, model.value, [d["issued_at"] for d in days])
        _since = min(paths["target_date"]) if not paths.empty else "9999"
        actuals = q.closes_since(stock.value, _since)
    return actuals, days, paths


@app.cell
def _(actuals, paths, problem, v):
    scored = None if problem or paths is None or paths.empty else v.score(paths, actuals)
    return (scored,)


@app.cell
def _(mo, problem, q, stock, model, actuals):
    # Newest first, defaulting to the newest day that has actually closed: a day still in the future has
    # forecasts but nothing to score them against.
    target = None
    if not problem:
        _targets = q.vintage_target_dates(stock.value, model.value, limit=90)
        if _targets:
            _opts, _default = {}, None
            for _t in _targets:
                _closed = _t["target_date"] in actuals
                _label = (f"{_t['target_date']} ({_t['n']} forecasts"
                          + ("" if _closed else ", still ahead") + ")")
                _opts[_label] = _t["target_date"]
                if _closed and _default is None:
                    _default = _label
            target = mo.ui.dropdown(_opts, value=_default or list(_opts)[0], label="Target day")
    return (target,)


@app.cell
def _(mo, problem):
    recent = mo.ui.dropdown({"3": 3, "6": 6, "10": 10}, value="6", label="Vintages to compare")
    return (recent,)


@app.cell
def _(mo, problem, scored, ui):
    # The page's own question: do these forecasts beat simply carrying the close forward?
    if problem or scored is None:
        answer = mo.md("")
    else:
        _s = scored[scored["scored"]]
        # Two decided rules, so the headline names both: beating no-change is what the
        # champion rule gates on, and a band is only honest within 10 points of its 80%.
        _rule = "beats no change from the issue day, and a band within 10 points of the 80% it claims"
        if _s.empty:
            answer = ui.answer("unknown", "No target day of these vintages has closed yet, so nothing can "
                                         "be scored", _rule)
        else:
            _g = _s.groupby("step")
            _mae, _naive = _g["abs_err"].mean(), _g["naive_abs_err"].mean()
            _skill = [(int(st), 1 - _mae[st] / _naive[st]) for st in sorted(_s["step"].unique())
                      if _naive[st]]
            _ahead = [st for st, k in _skill if k > 0]
            _cov = float(_s["in_band"].mean())
            # Said the same way wherever it appears, so a green mark never carries a bad number.
            _wide = abs(100 * _cov - 80) > 10
            _band = (f"its band holds {_cov:.0%} rather than the 80% it claims, so the range it "
                     f"quotes is too {'wide' if _cov > 0.8 else 'narrow'} to size a trade from"
                     if _wide else f"its band holds {_cov:.0%}, in line with the 80% it claims")
            if not _skill:
                answer = ui.answer("unknown", "Nothing comparable to the no-change baseline yet", _rule)
            elif not _ahead:
                answer = ui.answer("bad", f"At none of the {len(_skill)} lead times does this model beat "
                                         f"carrying the issue day's close forward, and {_band}", _rule)
            else:
                _best = max(_skill, key=lambda t: t[1])
                _beats = len(_ahead) > len(_skill) / 2
                answer = ui.answer("good" if _beats and not _wide else "warn",
                                  f"Beats no-change at {len(_ahead)} of {len(_skill)} lead times, best at "
                                  f"{_best[0]} day(s) ahead ({100 * _best[1]:+.1f}% of the error removed), "
                                  f"but {_band}" if _wide else
                                  f"Beats no-change at {len(_ahead)} of {len(_skill)} lead times, best at "
                                  f"{_best[0]} day(s) ahead ({100 * _best[1]:+.1f}% of the error removed), "
                                  f"and {_band}", _rule)
    answer
    return


@app.cell
def _(config, ui):
    ui.about(
        f"""
        **The question.** A forecast that is any good should **close in** on the outcome as the day
        approaches: the band narrows, the median drifts toward what happens, and the last forecast before the
        day is the best one. A forecast that instead swings about from night to night is being led by the
        last close, and its band is decoration. This page watches that happen, or fail to.

        **What a vintage is.** One issued path: the median and the q10 to q90 band for each of the next 21
        trading days, exactly as one model saw it on one evening. Rows are never updated, so a past forecast
        can be redrawn as it was, and set beside a later one. The daily forecasts the rest of the system
        scores are the same numbers at the five hold lengths; the path is the full shape, including the days
        in between that nothing else looks at.

        **The fairness rule.** Vintages are only compared on target dates every one of them predicted and
        that now has a close, and the no-change baseline is scored on those same points. Without it a newer
        vintage would get credit for only having to forecast the near days. A row on fewer than
        {config.VINTAGE_MIN_POINTS} points is marked *(few)* and is not a result.

        **What you can decide from this page**

        - *Error that falls as the day approaches, and a band near 80%:* the model is genuinely updating on
          new information, and its stated uncertainty can be used.
        - *A median that tracks the issue-day close:* the model is repeating the last price with extra
          steps, whatever its headline error says.
        - *Coverage well under 80% at longer lead times:* the band is too narrow where it matters most, and
          every q10/q90 number downstream is overstating what the model knows.

        **What it does not tell you**

        - *Whether the model makes money.* Error is not profit: a model can be closer on average and still
          call the direction wrong on the days that matter. The headline measure and the Models page answer
          that.
        - *That a difference between two vintages is real.* A handful of shared days is a handful of coin
          flips.
        - *What a live forecast looked like* where the source says `backfill`: those rows were issued after
          the fact by a backtest or a catch-up, so only `live` rows are a record of what was on the screen
          that night.
        - *Anything about the days in between the hold lengths.* The path is stored for every day, but only
          the 1, 2, 5, 10 and 21 day steps are ever scored, traded or ranked elsewhere in the system.
        """
    )
    return


@app.cell
def _(days, mo, model, paths, problem, recent, scored, stock, target, ui, why):
    if problem:
        head = ui.missing(problem)
    else:
        _bits = [mo.hstack([stock, model], justify="start", gap=1),
                 mo.hstack([x for x in (target, recent) if x is not None], justify="start", gap=1)]
        if not days:
            _note = "No stored vintage for this stock and model."
        else:
            _live = sum(1 for d in days if d["source"] == "live")
            _n = 0 if scored is None else int(scored["scored"].sum())
            _note = (f"*Default model: {why}.* **{len(days)} vintage(s)** stored for {stock.value} / "
                     f"{model.value}, issued {days[-1]['issued_at'][:10]} to {days[0]['issued_at'][:10]}: "
                     f"{len(paths)} forecast days in all, {_live} issued live and the rest filled in after "
                     f"the fact. {_n} of those days already have a close to score against.")
        head = mo.vstack([*_bits, mo.md(_note)], gap=0.4)
    head
    return


@app.cell
def _(actuals, go, mo, model, problem, q, stock, target, ui):
    # The same future day as each successive vintage saw it: the median, the band, and what happened.
    if problem or target is None:
        one_day = mo.md("")
    else:
        _rows = q.vintage_for_target(stock.value, model.value, target.value)
        _actual = actuals.get(target.value)
        if _rows.empty:
            one_day = ui.missing("No vintage predicted this target day.")
        else:
            _x = [r[:10] for r in _rows["issued_at"]]
            _fig = go.Figure()
            _fig.add_trace(go.Scatter(
                x=_x, y=_rows["pred_close"], mode="lines+markers", name="median forecast",
                line={"color": ui.PALETTE[0], "width": 2}, marker={"size": 8, "color": ui.PALETTE[0]},
                error_y={"type": "data", "symmetric": False, "array": _rows["q90"] - _rows["pred_close"],
                         "arrayminus": _rows["pred_close"] - _rows["q10"],
                         "color": ui.PALETTE[0], "thickness": 1.5, "width": 4}))
            _fig.add_trace(go.Scatter(x=_x, y=_rows["last_close"], mode="lines",
                                      name="close on the issue day",
                                      line={"color": ui.BASELINE, "dash": "dot", "width": 1.5}))
            if _actual is not None:
                _fig.add_hline(y=_actual, line_dash="dash", line_color=ui.STATUS["good"],
                               annotation_text=f"what happened: {_actual:.2f}")
            _fig.update_layout(xaxis_title="issue day (the forecast re-made)",
                               yaxis_title=f"close predicted for {target.value}")

            _detail, _errs = [], []
            for _, _r in _rows.iterrows():
                _row = {"Issued": _r["issued_at"][:10], "Days ahead": int(_r["step"]),
                        "Median": round(float(_r["pred_close"]), 2),
                        "Band": f"{_r['q10']:.2f} to {_r['q90']:.2f}"}
                if _actual is None:
                    _row.update({"Error": "pending", "In band": "", "Beat no-change by": ""})
                else:
                    _e = _r["pred_close"] / _actual - 1
                    _nv = abs(_r["last_close"] / _actual - 1)
                    _errs.append((int(_r["step"]), abs(_e), _nv))
                    _row.update({"Error": f"{_e:+.2%}",
                                 "In band": "yes" if _r["q10"] <= _actual <= _r["q90"] else "no",
                                 "Beat no-change by": f"{(_nv - abs(_e)) / _nv:+.0%}" if _nv else "-"})
                _detail.append(_row)

            if _errs:
                _near = [e for st, e, _n in _errs if st <= 5]
                _far = [e for st, e, _n in _errs if st > 5]
                _beat = sum(1 for _st, _e, _n in _errs if _n and _e < _n)
                if _near and _far:
                    _a, _b = sum(_near) / len(_near), sum(_far) / len(_far)
                    _closer = _a < _b
                    _verdict = ui.badge(
                        "good" if _closer else "bad",
                        f"The last few forecasts before the day were "
                        f"{'closer' if _closer else 'no closer'} than the ones a week or more out "
                        f"({100 * _a:.2f}% against {100 * _b:.2f}% average error); {_beat} of {len(_errs)} "
                        f"beat the issue-day close", "error falling as the day approaches")
                else:
                    _verdict = ui.badge("unknown", "Not yet forecasts both near the day and well before it "
                                                   "to compare", "error falling as the day approaches")
            else:
                _verdict = ui.badge("unknown", "This day has not happened yet, so nothing can be scored",
                                    "a close to score against")

            one_day = ui.section(
                "One day, predicted again and again",
                ui.figure(_fig, height=420),
                verdict=_verdict,
                how_to_read=(
                    "The horizontal axis is **not** time passing for the stock - it is the evening on which "
                    "the forecast was re-made. Every point is the same future day, predicted again with one "
                    "more day of data. The dashed green line is what actually happened; the dotted grey line "
                    "is the stock's close on each of those evenings.\n\n"
                    "A forecast worth having walks toward the dashed line and narrows as it gets there. One "
                    "that tracks the dotted line is repeating the last close with extra steps - the shape to "
                    "watch for is the blue line hugging the grey one."),
                good=("The median converging on the dashed line from the left, with whiskers shrinking as "
                      "the day nears, and the final points closest of all. That is a model actually "
                      "learning from each new close."),
                bad=("A median that parallels the dotted grey line at a fixed offset. The model is adding "
                     "nothing to the last close, and its apparent accuracy is the stock's own persistence."),
                unclear=("A day whose forecasts are all from a similar lead time, or one still ahead. With "
                         "no near and far forecasts to compare there is no convergence to see, which is why "
                         "the badge says so rather than guessing."),
                numbers=mo.ui.table(_detail, selection=None, pagination=True, page_size=10),
            )
    one_day
    return


@app.cell
def _(go, mo, problem, scored, ui):
    # How error changes with how far ahead the forecast looks.
    if problem or scored is None:
        by_step = mo.md("")
    else:
        _s = scored[scored["scored"]]
        if _s.empty:
            by_step = ui.missing("Nothing is scored yet: no target day of these vintages has closed.")
        else:
            _g = _s.groupby("step")
            _steps = sorted(int(x) for x in _s["step"].unique())
            _mae, _naive = _g["abs_err"].mean(), _g["naive_abs_err"].mean()
            _fig = go.Figure()
            _fig.add_trace(go.Scatter(x=_steps, y=[100 * _mae[s] for s in _steps], mode="lines+markers",
                                      name="this model",
                                      line={"color": ui.PALETTE[0], "width": 2},
                                      marker={"size": 7, "color": ui.PALETTE[0]}))
            _fig.add_trace(go.Scatter(x=_steps, y=[100 * _naive[s] for s in _steps], mode="lines+markers",
                                      name="no change from the issue day",
                                      line={"color": ui.BASELINE, "dash": "dot", "width": 1.5},
                                      marker={"size": 6, "color": ui.BASELINE}))
            _fig.update_layout(xaxis_title="trading days ahead",
                               yaxis_title="average absolute error, % of price")
            _skill = [(s, 1 - _mae[s] / _naive[s]) for s in _steps if _naive[s]]
            _ahead = [s for s, k in _skill if k > 0]
            _lines = ["| Days ahead | This model | No change | Skill |", "|---|---|---|---|"]
            _lines += [f"| {s} | {100 * _mae[s]:.2f}% | {100 * _naive[s]:.2f}% | "
                       + (f"{100 * (1 - _mae[s] / _naive[s]):+.0f}%" if _naive[s] else "-") + " |"
                       for s in _steps]
            by_step = ui.section(
                "How far ahead it is worth anything",
                ui.figure(_fig, height=360),
                verdict=ui.badge("good" if len(_ahead) > len(_skill) / 2 else
                                 "bad" if _skill and not _ahead else "unknown",
                                 f"Beats no-change at {len(_ahead)} of {len(_skill)} lead times"
                                 if _skill else "Nothing comparable to the baseline yet",
                                 "the dotted no-change line"),
                how_to_read=(
                    f"Scored on {len(_s)} forecast days. Error grows with lead time for any model - that is "
                    f"the stock, not the model. What matters is the **gap to the dotted line**, because "
                    f"carrying today's close forward is free and available to anyone.\n\n"
                    "Where the solid line sits below the dotted one, the model is earning its keep at that "
                    "lead time. Where it sits above, you would have done better doing nothing at all."),
                good=("The solid line below the dotted one across most lead times, and the gap widening "
                      "rather than closing as the horizon grows. Beating no-change far out is harder and "
                      "worth more than beating it tomorrow."),
                bad=("The solid line above the dotted one, especially at short lead times. A model that "
                     "cannot beat 'no change' one day ahead is adding noise to the last close."),
                unclear=("The two lines within a whisker of each other. A percent of error either way over a "
                         "few dozen days is not a difference, and the per-lead-time figures under The "
                         "numbers will show how few days some steps rest on."),
                numbers=mo.md("\n".join(_lines)),
            )
    by_step
    return


@app.cell
def _(go, mo, problem, scored, ui):
    # Whether the band is honest, lead time by lead time.
    if problem or scored is None:
        band = mo.md("")
    else:
        _s = scored[scored["scored"]]
        if _s.empty:
            band = mo.md("")
        else:
            _steps = sorted(int(x) for x in _s["step"].unique())
            _cov = _s.groupby("step")["in_band"].mean()
            _all = float(_s["in_band"].mean())
            _colours = [ui.STATUS["good"] if abs(100 * _cov[s] - 80) <= 10 else ui.STATUS["warn"]
                        for s in _steps]
            _fig = go.Figure(go.Bar(x=_steps, y=[100 * _cov[s] for s in _steps], marker_color=_colours,
                                    hovertemplate="%{x} days ahead: %{y:.0f}% inside the band<extra></extra>"))
            _fig.add_hline(y=80, line_dash="dot", line_color=ui.AXIS,
                           annotation_text="the band's own claim: 80%")
            _fig.update_layout(xaxis_title="trading days ahead",
                               yaxis_title="actual inside the q10 to q90 band, %", yaxis_range=[0, 100])
            band = ui.section(
                "Is the band honest?",
                ui.figure(_fig, height=320, legend=False),
                verdict=ui.badge("good" if abs(100 * _all - 80) <= 10 else "warn",
                                 f"Across every lead time {100 * _all:.0f}% of closes landed inside the band",
                                 "the 80% the band claims"),
                how_to_read=(
                    "Each bar is one lead time, and its height is the share of closes that actually landed "
                    "inside the q10 to q90 band at that distance. The dotted line is the 80% the band claims "
                    "by construction. Bars within ten points of it are green.\n\n"
                    "The bands come from one volatility estimate per stock, so they widen with the square "
                    "root of time whether or not the median deserves it. That is why coverage can be honest "
                    "at one lead time and wrong at another without the model changing at all."),
                good=("Bars sitting on the dotted line at every lead time. Then the band means what it says "
                      "and the q10/q90 numbers on a suggestion card can be read at face value."),
                bad=("Bars well below 80%, particularly far out: the band is too narrow, surprises are "
                     "bigger than the model admits, and every downstream band is overconfident."),
                unclear=("Bars far above 80%, or very short bars. Above 80% the band is so wide it excludes "
                         "almost nothing - technically honest, practically useless - and a lead time with "
                         "few scored days can land anywhere by chance."),
            )
    band
    return


@app.cell
def _(config, mo, problem, recent, scored, ui, v):
    # The vintage scorecard: the same maths as the Vintages page. Only the most recent few are compared,
    # because the fairness rule needs target dates that every compared vintage predicted.
    board = mo.md("")
    if not problem and scored is not None:
        def _share(x, digits=2, sign=False):
            if x is None:
                return "-"
            return f"{100 * x:+.{digits}f}%" if sign else f"{100 * x:.{digits}f}%"

        # Only vintages whose whole month has closed can be compared: two vintages issued a day apart
        # overlap on 20 of their 21 days, but the newest ones overlap only on days still in the future.
        _done = sorted(i for i, g in scored.groupby("issued_at") if bool(g["scored"].all()))
        _keep = _done[-recent.value:]
        _sub = scored[scored["issued_at"].isin(_keep)]
        _dates = v.shared_dates(_sub) if _keep else []
        if not _dates:
            board = ui.missing(
                "No vintage has a full month of closes behind it yet, so none can be judged against another "
                "on shared days. This fills in as the stored forecast days pass.")
        else:
            _rows = v.summary(_sub, _dates)
            _lines = ["| Issued | Trained to | Source | Points | Avg error | Bias | In band | Band width | "
                      "No-change error | Skill |", "|---|---|---|---|---|---|---|---|---|---|"]
            for _r in _rows:
                _few = " (few)" if _r["few"] else ""
                _lines.append("| " + " | ".join([
                    _r["issued_at"][:10], _r["trained_at"][:10], _r["source"], f"{_r['n']}{_few}",
                    _share(_r["mae"]), _share(_r["bias"], sign=True), _share(_r["coverage"], digits=0),
                    _share(_r["width"]), _share(_r["naive_mae"]), _share(_r["skill"], digits=0, sign=True),
                ]) + " |")
            _trained = {_r["trained_at"][:10] for _r in _rows}
            _best = min((r for r in _rows if r["mae"] is not None), key=lambda r: r["mae"], default=None)
            _newest = sorted(scored["issued_at"].unique())[-1][:10]
            _lag = "" if _keep[-1][:10] == _newest else (
                f" The {_newest} vintage is not here: its forecast days have not all closed, so it cannot be "
                f"scored on the same footing yet.")
            if _best is not None:
                _place = 1 + _rows.index(_best)
                _newest_won = _place == len(_rows)
                _verdict = ui.badge(
                    "good" if _newest_won else "warn",
                    f"The closest of them was issued {_best['issued_at'][:10]} ({_place} of {len(_rows)}, "
                    f"oldest first)" + (", the newest, which is what you would hope for"
                                        if _newest_won else ", not the newest: more data did not help here"),
                    "the newest vintage being the closest")
            else:
                _verdict = ui.badge("unknown", "No vintage could be scored on the shared days",
                                    "the newest vintage being the closest")
            board = ui.section(
                f"The last {len(_rows)} finished vintages, judged on the same {len(_dates)} day(s)",
                mo.md("\n".join(_lines)),
                verdict=_verdict,
                how_to_read=(
                    f"Every row is scored on the target dates **all** of these vintages predicted, so a "
                    f"newer vintage gets no credit for only having to forecast the near days. Skill is the "
                    f"share of the no-change error removed; positive beats carrying the close forward. Bias "
                    f"positive means it forecast too high. A row on fewer than {config.VINTAGE_MIN_POINTS} "
                    f"points is marked *(few)* and is not a result.\n\n"
                    f"These vintages come from **{len(_trained)}** distinct training date(s). Where that is "
                    f"1, the differences between rows are not retraining at all: the model is the same, and "
                    f"only the day it starts from has moved.{_lag}"),
                good=("The newest vintage closest, with skill positive across the rows. That is the "
                      "retrain-and-roll-forward machinery doing what it is supposed to: more data, better "
                      "forecast."),
                bad=("An old vintage clearly closest while newer ones drift away. Either the extra data is "
                     "hurting, or the model is chasing the recent close - and if the training dates column "
                     "is all the same, it cannot be the retraining."),
                unclear=("Rows marked *(few)*, or a handful of shared days. The fairness rule is strict, so "
                         "early on it leaves very few comparable points, and the ordering of near-identical "
                         "error figures means nothing."),
            )
    board
    return


@app.cell
def _(go, mo, paths, problem, q, scored, stock, ui, v):
    # The paths as drawn: the last few vintages over the price that followed.
    if problem or scored is None or paths is None or paths.empty:
        overlay = mo.md("")
    else:
        _issued = sorted(paths["issued_at"].unique())[-4:]
        _first = min(paths.loc[paths["issued_at"].isin(_issued), "target_date"])
        _closes = q.closes_since(stock.value, min(_first, min(i[:10] for i in _issued)))
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=list(_closes), y=list(_closes.values()), mode="lines", name="close",
                                  line={"color": ui.PALETTE[0], "width": 2}))
        # One hue for every path, newest strongest: four cycled colours would break the palette's
        # three-series limit, and the ordering (how recent) is what the reader needs, not identity.
        for _k, _i in enumerate(_issued):
            _alpha = 0.3 + 0.7 * (_k + 1) / len(_issued)
            _p = v.band_path(paths[paths["issued_at"] == _i])
            _fig.add_trace(go.Scatter(
                x=_p["target_date"], y=_p["pred_close"], mode="lines", name=f"issued {_i[:10]}",
                line={"color": f"rgba(231,102,36,{_alpha:.2f})", "dash": "dash", "width": 2}))
            _fig.add_trace(go.Scatter(
                x=list(_p["target_date"]) + list(_p["target_date"])[::-1],
                y=list(_p["q90"]) + list(_p["q10"])[::-1], fill="toself",
                fillcolor=f"rgba(231,102,36,{0.06 * (_k + 1) / len(_issued):.3f})",
                line={"width": 0}, hoverinfo="skip", showlegend=False))
        _fig.update_layout(yaxis_title="price (quote currency)")
        overlay = ui.section(
            f"The last {len(_issued)} paths, over what happened next",
            ui.figure(_fig, height=460),
            how_to_read=(
                "Each dashed line is one evening's whole 21-day path, starting at the close it was issued "
                "from, drawn over the price that actually followed. The paths share one colour and get "
                "stronger as they get newer, so the eye reads recency rather than hunting a legend; the "
                "faint fills are their q10 to q90 bands.\n\n"
                "Lines sitting on top of each other say the model's view barely moved from night to night. "
                "Lines that fan out with every issue day say it is chasing the last close."),
            good=("Paths clustered together and pointing the same way as the price that followed. A stable "
                  "view that was also roughly right is the only combination that means anything."),
            bad=("Paths fanning out, each one starting from wherever the stock happened to close that "
                 "evening. That is the picture of a model with no view of its own, and it usually comes with "
                 "the median hugging the issue-day close in the first chart."),
            unclear=("Paths clustered tightly but all wrong in the same direction. Stability is not "
                     "accuracy: a model can be consistently confident and consistently mistaken, which is "
                     "what the error-by-lead-time chart above is for."),
        )
    overlay
    return


@app.cell
def _(ui):
    ui.foot(
        """
        Read from `data/stocks.db`, read-only: the stored `forecast_paths` (schema v9) and the daily bars
        they are scored against. Nothing is written.

        The scoring is **`scripts/stocks/dashboard/vintages.py`** - `score`, `shared_dates`, `summary` and
        `band_path` - the same module the dashboard's Vintages page uses, so the figures match it. The
        queries (`vintage_days`, `vintage_paths`, `vintage_for_target`, `vintage_target_dates`,
        `closes_since`) are the dashboard's own.

        A vintage's `source` says how it was made: `live` rows were written by a nightly run before the
        outcome was known, `backfill` rows by a backtest or a catch-up after the fact. Only `live` rows are a
        record of what was on the screen that night, which matters when a scorecard row looks surprisingly
        good.
        """,
        terms=("q10 to q90", "skill", "walk-forward", "champion", "no-trade"),
        see_also=("forecasts/suggestion", "forecasts/accuracy", "models/ranking"),
    )
    return


if __name__ == "__main__":
    app.run()
