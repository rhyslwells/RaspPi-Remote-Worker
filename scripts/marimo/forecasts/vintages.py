# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/forecasts/vintages.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/forecasts/vintages.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): the stored forecast paths (forecast_paths,
# schema v9) and the daily bars they are scored against. Writes nothing. The scoring is
# dashboard/vintages.py, the same module the Vintages page uses, so the numbers match it.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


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

    return config, db, go, mo, np, q, v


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
def _(mo):
    mo.accordion({
        "What a vintage is": mo.md(
            """
            A **vintage** is one issued path: the median and the q10 to q90 band for each of the next 21
            trading days, exactly as one model saw it on one evening. Rows are never updated, so a past
            forecast can be redrawn as it was, and set beside a later one.

            The daily forecasts the rest of the system scores are the same numbers at the five hold lengths.
            The path is the full shape, including the days in between that nothing else looks at.
            """
        ),
        "Why watching a forecast get re-made is worth the trouble": mo.md(
            """
            A forecast that is any good should **close in** on the outcome as the day approaches: the band
            narrows, the median drifts toward what happens, and the last forecast before the day is the best
            one. A forecast that instead swings about from night to night is being led by the last close, and
            its band is decoration.

            The dashboard's Vintages page compares two of them. This looks at the whole sequence: how error
            grows with lead time, whether the 80% band really holds 80%, and whether a retrain actually
            helped. Fairness rule, as on that page: vintages are only compared on target dates every one of
            them predicted and that now has a close, and the no-change baseline is scored on those same points.
            """
        ),
    })
    return


@app.cell
def _(config, mo, q):
    problem, syms = None, []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        syms = [s["yahoo"] for s in q.symbols() if q.vintage_models(s["yahoo"])]
        if not syms:
            problem = ("No forecast paths stored yet (they arrive with schema v9: a backtest or a live run "
                       "writes them). Run `python scripts/stocks/forecast.py backtest` first.")
    if problem:
        stock = mo.callout(mo.md(problem), kind="warn")
    else:
        stock = mo.ui.dropdown(syms, value=syms[0], label="Stock")
    stock
    return problem, stock


@app.cell
def _(mo, problem, q, stock):
    if problem:
        model, why = None, ""
        pick_model = mo.md("")
    else:
        _have = q.vintage_models(stock.value)
        _auto = q.vintage_auto(stock.value)
        _default = _auto["model"] if _auto["model"] in _have else _have[0]
        model = mo.ui.dropdown(_have, value=_default, label="Model")
        why = ("this stock's assigned (champion) model" if _auto["why"] == "assigned"
               else "no champion for this stock yet, so the newest real model")
        pick_model = mo.hstack([model, mo.md(f"*default: {why}*")], justify="start", align="center")
    pick_model
    return (model,)


@app.cell
def _(mo, model, problem, q, stock):
    # Every stored vintage for this stock and model, with the closes that have since happened.
    if problem:
        days, paths, actuals = [], None, {}
    else:
        days = q.vintage_days(stock.value, model.value, limit=120)
        paths = q.vintage_paths(stock.value, model.value, [d["issued_at"] for d in days])
        _since = min(paths["target_date"]) if not paths.empty else "9999"
        actuals = q.closes_since(stock.value, _since)
    if problem or not days:
        note = mo.md("" if problem else "No stored vintage for this stock and model.")
    else:
        _live = sum(1 for d in days if d["source"] == "live")
        note = mo.md(f"**{len(days)} vintage(s)** stored for {stock.value} / {model.value}, issued "
                     f"{days[-1]['issued_at'][:10]} to {days[0]['issued_at'][:10]}: {len(paths)} forecast "
                     f"days in all, {_live} of the vintages issued live and the rest filled in after the fact.")
    note
    return actuals, days, paths


@app.cell
def _(actuals, mo, paths, problem, v):
    if problem or paths is None or paths.empty:
        scored = None
        state = mo.md("")
    else:
        scored = v.score(paths, actuals)
        _n = int(scored["scored"].sum())
        state = mo.md(f"{_n} of {len(scored)} forecast days already have a close to score against.")
    state
    return (scored,)


@app.cell
def _(actuals, mo, model, problem, q, stock):
    # Newest first, defaulting to the newest day that has actually closed: a day still in the future has
    # forecasts but nothing to score them against.
    if problem:
        target = None
        pick_target = mo.md("")
    else:
        _targets = q.vintage_target_dates(stock.value, model.value, limit=90)
        if not _targets:
            target = None
            pick_target = mo.callout(mo.md("No target date has been predicted by two or more vintages yet."),
                                     kind="info")
        else:
            _opts, _default = {}, None
            for _t in _targets:
                _closed = _t["target_date"] in actuals
                _label = (f"{_t['target_date']} ({_t['n']} forecasts"
                          + ("" if _closed else ", still ahead") + ")")
                _opts[_label] = _t["target_date"]
                if _closed and _default is None:
                    _default = _label
            target = mo.ui.dropdown(_opts, value=_default or list(_opts)[0], label="Target day")
            pick_target = mo.vstack([mo.md("## One day, predicted again and again"), target])
    pick_target
    return (target,)


@app.cell
def _(actuals, go, mo, model, problem, q, stock, target):
    # The same future day as each successive vintage saw it: the median, the band, and what happened.
    if problem or target is None:
        one_day = mo.md("")
    else:
        _rows = q.vintage_for_target(stock.value, model.value, target.value)
        _actual = actuals.get(target.value)
        if _rows.empty:
            one_day = mo.md("")
        else:
            _x = [r[:10] for r in _rows["issued_at"]]
            _fig = go.Figure()
            _fig.add_trace(go.Scatter(
                x=_x, y=_rows["pred_close"], mode="lines+markers", name="median forecast",
                error_y={"type": "data", "symmetric": False, "array": _rows["q90"] - _rows["pred_close"],
                         "arrayminus": _rows["pred_close"] - _rows["q10"]}))
            _fig.add_trace(go.Scatter(x=_x, y=_rows["last_close"], mode="lines", name="close on the issue day",
                                      line={"color": "#999", "dash": "dot"}))
            if _actual is not None:
                _fig.add_hline(y=_actual, line_dash="dash", line_color="#444",
                               annotation_text=f"what happened: {_actual:.2f}")
            _fig.update_layout(height=420, margin={"t": 20}, xaxis_title="issue day (the forecast re-made)",
                               yaxis_title=f"close predicted for {target.value}",
                               legend={"orientation": "h", "y": -0.25})
            _lines = ["| Issued | Days ahead | Median | Band (q10 to q90) | Error | In band | "
                      "Beat no-change by |", "|---|---|---|---|---|---|---|"]
            _errs = []
            for _, _r in _rows.iterrows():
                _head = (f"| {_r['issued_at'][:10]} | {_r['step']} | {_r['pred_close']:.2f} | "
                         f"{_r['q10']:.2f} to {_r['q90']:.2f} | ")
                if _actual is None:
                    _lines.append(_head + "pending | | |")
                    continue
                _e = _r["pred_close"] / _actual - 1
                _nv = abs(_r["last_close"] / _actual - 1)
                _errs.append((_r["step"], abs(_e), _nv))
                _band = "yes" if _r["q10"] <= _actual <= _r["q90"] else "no"
                _vs = f"{(_nv - abs(_e)) / _nv:+.0%}" if _nv else "-"
                _lines.append(_head + f"{_e:+.2%} | {_band} | {_vs} |")
            if _errs:
                _near = [e for st, e, _n in _errs if st <= 5]
                _far = [e for st, e, _n in _errs if st > 5]
                _beat = sum(1 for _st, _e, _n in _errs if _n and _e < _n)
                if _near and _far:
                    _a, _b = sum(_near) / len(_near), sum(_far) / len(_far)
                    _shrink = (f"The last few forecasts before the day were "
                               f"{'closer' if _a < _b else 'no closer'} than the ones a week or more out "
                               f"({100 * _a:.2f}% against {100 * _b:.2f}% average error).")
                else:
                    _shrink = "There are not yet forecasts both near the day and well before it to compare."
                _shrink += (f" {_beat} of {len(_errs)} vintages were closer than simply carrying the issue "
                            f"day's close forward.")
            else:
                _shrink = "This day has not happened yet, so nothing can be scored."
            one_day = mo.vstack([
                _fig, mo.md("\n".join(_lines)),
                mo.callout(mo.md(_shrink + " A forecast worth having walks toward the dashed line and narrows "
                                 "as it gets there. One that tracks the dotted line is repeating the last "
                                 "close with extra steps."), kind="info"),
            ])
    one_day
    return


@app.cell
def _(go, mo, problem, scored):
    # How error and band honesty change with how far ahead the forecast looks.
    if problem or scored is None:
        by_step = mo.md("")
    else:
        _s = scored[scored["scored"]]
        if _s.empty:
            by_step = mo.callout(mo.md("Nothing is scored yet: no target day of these vintages has closed."),
                                 kind="info")
        else:
            _g = _s.groupby("step")
            _steps = sorted(_s["step"].unique())
            _mae = _g["abs_err"].mean()
            _naive = _g["naive_abs_err"].mean()
            _cov = _g["in_band"].mean()
            _fig = go.Figure()
            _fig.add_trace(go.Scatter(x=_steps, y=[100 * _mae[s] for s in _steps], mode="lines+markers",
                                      name="this model"))
            _fig.add_trace(go.Scatter(x=_steps, y=[100 * _naive[s] for s in _steps], mode="lines+markers",
                                      name="no change from the issue day", line={"dash": "dot"}))
            _fig.update_layout(height=360, margin={"t": 20}, xaxis_title="trading days ahead",
                               yaxis_title="average absolute error, % of price",
                               legend={"orientation": "h", "y": -0.25})
            _fig2 = go.Figure(go.Bar(x=_steps, y=[100 * _cov[s] for s in _steps]))
            _fig2.add_hline(y=80, line_dash="dot", annotation_text="the band's own claim: 80%")
            _fig2.update_layout(height=320, margin={"t": 20}, xaxis_title="trading days ahead",
                                yaxis_title="actual inside the q10 to q90 band, %", yaxis_range=[0, 100])
            _skill = [(s, 1 - _mae[s] / _naive[s]) for s in _steps if _naive[s]]
            _best = max(_skill, key=lambda t: t[1]) if _skill else None
            _ahead = [s for s, k in _skill if k > 0]
            _cov_all = float(_s["in_band"].mean())
            by_step = mo.vstack([
                mo.md("## How far ahead it is worth anything"), _fig,
                mo.md(f"Scored on {len(_s)} forecast days. "
                      + (f"The model beats no-change at {len(_ahead)} of the {len(_skill)} lead times"
                         + (f", best at {_best[0]} day(s) ahead ({100 * _best[1]:+.1f}% of the error removed)."
                            if _best else ".")
                         if _skill else "")
                      + " Error grows with lead time for any model; what matters is the gap to the dotted "
                        "line, because carrying today's close forward is free."),
                mo.md("## Is the band honest?"), _fig2,
                mo.md(f"Across every lead time {100 * _cov_all:.0f}% of closes landed inside the band that "
                      f"claims 80%. Below 80% the band is too narrow and the model is overconfident; well "
                      f"above it, the band is so wide it says nothing. The bands come from one volatility "
                      f"estimate per stock, so they widen with the square root of time whether or not the "
                      f"median deserves it."),
            ])
    by_step
    return


@app.cell
def _():
    def share(x, digits: int = 2, sign: bool = False):
        """A stored share as a percentage string, or '-' when it could not be worked out."""
        if x is None:
            return "-"
        return f"{100 * x:+.{digits}f}%" if sign else f"{100 * x:.{digits}f}%"

    return (share,)


@app.cell
def _(mo, problem):
    recent = mo.ui.dropdown({"3": 3, "6": 6, "10": 10}, value="6", label="Vintages to compare")
    mo.md("") if problem else recent
    return (recent,)


@app.cell
def _(config, mo, problem, recent, scored, share, v):
    # The vintage scorecard: the same maths as the Vintages page. Only the most recent few are compared,
    # because the fairness rule needs target dates that every compared vintage predicted, and vintages
    # months apart share none.
    board = mo.md("")
    if not problem and scored is not None:
        # Only vintages whose whole month has closed can be compared: two vintages issued a day apart
        # overlap on 20 of their 21 days, but the newest ones overlap only on days still in the future.
        _done = sorted(i for i, g in scored.groupby("issued_at") if bool(g["scored"].all()))
        _keep = _done[-recent.value:]
        _sub = scored[scored["issued_at"].isin(_keep)]
        _dates = v.shared_dates(_sub) if _keep else []
        if not _dates:
            board = mo.callout(mo.md(
                "No vintage has a full month of closes behind it yet, so none can be judged against another "
                "on shared days. This fills in as the stored forecast days pass."), kind="info")
        else:
            _rows = v.summary(_sub, _dates)
            _lines = ["| Issued | Trained to | Source | Points | Avg error | Bias | In band | Band width | "
                      "No-change error | Skill |", "|---|---|---|---|---|---|---|---|---|---|"]
            for _r in _rows:
                _few = " (few)" if _r["few"] else ""
                _cells = [
                    _r["issued_at"][:10], _r["trained_at"][:10], _r["source"], f"{_r['n']}{_few}",
                    share(_r["mae"]), share(_r["bias"], sign=True), share(_r["coverage"], digits=0),
                    share(_r["width"]), share(_r["naive_mae"]), share(_r["skill"], digits=0, sign=True),
                ]
                _lines.append("| " + " | ".join(_cells) + " |")
            _trained = {_r["trained_at"][:10] for _r in _rows}
            _best = min((r for r in _rows if r["mae"] is not None), key=lambda r: r["mae"], default=None)
            _said = ""
            if _best is not None:
                _place = 1 + _rows.index(_best)
                _said = (f"The closest of them was the one issued {_best['issued_at'][:10]} "
                         f"({_place} of {len(_rows)}, oldest first)")
                _said += (", the newest, which is what you would hope for."
                          if _place == len(_rows) else
                          ", not the newest: more data did not help here.")
            _newest = sorted(scored["issued_at"].unique())[-1][:10]
            _lag = "" if _keep[-1][:10] == _newest else (
                f" The {_newest} vintage is not here: its forecast days have not all closed, so it cannot be "
                f"scored on the same footing yet.")
            board = mo.vstack([
                mo.md(f"## The last {len(_rows)} finished vintages, judged on the same {len(_dates)} day(s)"),
                mo.md("\n".join(_lines)),
                mo.md(f"Every row is scored on the target dates **all** of these vintages predicted, so a "
                      f"newer vintage gets no credit for only having to forecast the near days. Skill is the "
                      f"share of the no-change error removed; positive beats carrying the close forward. Bias "
                      f"positive means it forecast too high. A row on fewer than "
                      f"{config.VINTAGE_MIN_POINTS} points is marked *(few)* and is not a result."),
                mo.md(_said + _lag),
                mo.md(f"These vintages come from {len(_trained)} distinct training date(s). Where that is 1, "
                      f"the differences between rows are not retraining at all: the model is the same, and "
                      f"only the day it starts from has moved."),
            ])
    board
    return


@app.cell
def _(go, mo, paths, problem, q, scored, stock, v):
    # The paths as drawn: the last few vintages over the price that followed.
    if problem or scored is None or paths is None or paths.empty:
        overlay = mo.md("")
    else:
        _issued = sorted(paths["issued_at"].unique())[-4:]
        _first = min(paths.loc[paths["issued_at"].isin(_issued), "target_date"])
        _closes = q.closes_since(stock.value, min(_first, min(i[:10] for i in _issued)))
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=list(_closes), y=list(_closes.values()), mode="lines", name="close",
                                  line={"color": "#444"}))
        for _i in _issued:
            _p = v.band_path(paths[paths["issued_at"] == _i])
            _fig.add_trace(go.Scatter(x=_p["target_date"], y=_p["pred_close"], mode="lines",
                                      name=f"issued {_i[:10]}", line={"dash": "dash"}))
            _fig.add_trace(go.Scatter(x=list(_p["target_date"]) + list(_p["target_date"])[::-1],
                                      y=list(_p["q90"]) + list(_p["q10"])[::-1], fill="toself",
                                      fillcolor="rgba(99,110,250,0.10)", line={"width": 0},
                                      hoverinfo="skip", showlegend=False))
        _fig.update_layout(height=460, margin={"t": 20}, yaxis_title="price (quote currency)",
                           legend={"orientation": "h", "y": -0.25})
        overlay = mo.vstack([
            mo.md(f"## The last {len(_issued)} paths, over what happened next"), _fig,
            mo.md("Each dashed line starts at the close it was issued from. Lines that sit on top of each "
                  "other say the model's view barely moved; lines that fan out with every issue day say it "
                  "is chasing the last close. The shaded bands are q10 to q90."),
        ])
    overlay
    return


@app.cell
def _(mo):
    mo.md("""
    ## What these vintages do and do not tell you

    **They tell you**

    - Whether a forecast improves as the day approaches, which is the cheapest test of whether a model knows
      anything the last close does not already say.
    - How far ahead it beats carrying today's close forward, lead time by lead time.
    - Whether the bands are honest at each lead time, and what a retrain actually changed.

    **They do not tell you**

    - *Whether the model makes money.* Error is not profit: a model can be closer on average and still call
      the direction wrong on the days that matter. The headline measure and the Models page answer that.
    - *That a difference between two vintages is real.* A handful of shared days is a handful of coin flips;
      anything under `VINTAGE_MIN_POINTS` points is marked *(few)* for that reason.
    - *What a live forecast looked like* where the source says `backfill`: those rows were issued after the
      fact by a backtest or a catch-up, so only `live` rows are a record of what was on the screen that night.
    - *Anything about the days in between the hold lengths.* The path is stored for every day, but only the
      1, 2, 5, 10 and 21 day steps are ever scored, traded or ranked elsewhere in the system.
    """)
    return


if __name__ == "__main__":
    app.run()
