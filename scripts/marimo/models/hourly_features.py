# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/hourly_features.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/hourly_features.py
#
# Reads daily and hourly bars (and, if a live run has happened, the stored ridge fits) from
# data/stocks.db read-only (STOCKS_DB overrides the path). The maths is in
# scripts/stocks/forecaster/features.py. Needs the hourly backfill: run stocks_collect backfill
# with bar size 1h first. Writes nothing.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="What the hourly bars give",
    css_file="../_theme.css",
)


@app.cell
def _():
    import json
    import sys

    import marimo as mo
    import numpy as np
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config, db
    from stocks.forecaster import engine, features, models
    from utils import notebook_ui as ui

    return config, db, engine, features, go, json, mo, models, np, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: what the hourly bars give the models

    Forecasts are still daily, but the ridge models read each day's **hourly** bars to measure two
    things a daily close cannot show: how jumpy the day was, and how it ended. This page audits those
    inputs on one stock - whether the hourly data is there at all, whether the new volatility measure
    is better than the old one, whether the end of the day says anything about tomorrow, and what the
    fitted models actually lean on. Read only.
    """)
    return


@app.cell
def _(config, db, engine):
    # Every stock with some hourly history, and its daily bars with the hourly features of each day.
    problem = None
    bars_by = {}
    _entries = {e["yahoo"]: e for e in config.watchlist()}
    if not config.DB_PATH.exists():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            _syms = [r[0] for r in _conn.execute(
                "SELECT symbol FROM bars_1h GROUP BY symbol HAVING COUNT(*) >= 100 ORDER BY symbol")]
            for _s in _syms:
                if _s in _entries:
                    bars_by[_s] = engine.load_bars(_conn, _entries[_s])
        except Exception as exc:
            problem = f"Could not read the hourly bars (older database, or no bars_1h yet): {exc}"
        finally:
            _conn.close()
        if problem is None and not bars_by:
            problem = "No stock has hourly bars yet. Run stocks_collect backfill with bar size 1h."
    return bars_by, problem


@app.cell
def _(bars_by, mo, problem):
    if problem:
        stock = None
        controls = mo.callout(mo.md(problem), kind="warn")
    else:
        stock = mo.ui.dropdown(list(bars_by), value=list(bars_by)[0], label="Stock")
        controls = stock
    controls
    return (stock,)


@app.cell
def _(bars_by, config, np, problem, stock):
    # The coverage numbers, shared by the answer and the first section.
    cover = {}
    if not problem:
        _b = bars_by[stock.value]
        _h = _b[_b["n_bars"].notna()].reset_index(drop=True)
        _n = _h["n_bars"].to_numpy(dtype=int)
        cover = {
            "hourly": _h,
            "days": len(_b),
            "with_hours": len(_h),
            "counts": _n,
            "usable": int((_n >= config.HOURLY_MIN_BARS).sum()) if len(_n) else 0,
            "short": float((_n < config.HOURLY_MIN_BARS).mean()) if len(_n) else float("nan"),
            "mode": int(np.bincount(_n).argmax()) if len(_n) else 0,
        }
    return (cover,)


@app.cell
def _(cover, mo, models, problem, stock, ui):
    # The page's own question: can the ridge models forecast this stock at all?
    if problem or not cover:
        answer = mo.md("")
    else:
        _rule = f"at least {models.MIN_ROWS} days carrying hourly features"
        _usable = cover["usable"]
        if _usable >= models.MIN_ROWS:
            answer = ui.answer("good", f"{stock.value} has {_usable} days with usable hourly bars, "
                                       f"past the {models.MIN_ROWS} a ridge fit needs, so its ridge "
                                       f"forecasts rest on real features", _rule)
        elif _usable == 0:
            answer = ui.answer("bad", f"{stock.value} has no day with enough hourly bars, so every "
                                      f"ridge model abstains on it and only the baselines forecast",
                               _rule)
        else:
            answer = ui.answer("warn", f"{stock.value} has {_usable} days with usable hourly bars, "
                                       f"short of the {models.MIN_ROWS} a ridge fit needs: the ridge "
                                       f"models cannot forecast it yet", _rule)
    answer
    return


@app.cell
def _(config, models, ui):
    ui.about(
        f"""
        **The question.** The ridge models are the only ones reading hourly data. Is that data good
        enough on this stock for their forecasts to mean anything, and which of its inputs are they
        actually using?

        **The decision it informs.** Whether to trust a ridge forecast for this stock at all, and
        whether the band it quotes is sensible. A stock whose hourly history is full of gaps will have
        the ridge models abstaining most days - worth knowing before wondering why a suggestion never
        appears for it.

        **Hourly coverage.** A day with fewer than {config.HOURLY_MIN_BARS} hourly bars gives no
        features, so the ridge models say nothing that day; the baselines still forecast. Yahoo's
        hourly data has gaps, and a ridge fit needs {models.MIN_ROWS} days **with** features per stock
        before it will forecast at all.

        **Realized volatility.** The sum of squared hourly log returns inside one local trading day,
        plus the squared return from the previous day's last hourly close to this day's first. That
        overnight piece is about two thirds of a day's variance - leaving it out made every band about
        1.7 times too narrow. It uses roughly 7 prices a day instead of 2, so it reads how much the
        stock moves far more steadily than a single close-to-close return.

        **The band.** Every model's q10 to q90 range is the EWMA (decay 0.94) of daily realized
        volatility, times the square root of the hold, times 1.28 each side. Where hourly data is
        missing it falls back to the standard deviation of the last 60 daily returns; section 3 shows
        how far apart those two measures are on this stock.

        **Late momentum.** The log return over the last two hourly bars of the day. Whether it predicts
        tomorrow is an empirical question, and section 4 answers it with a shuffled control rather
        than a correlation alone. Expect almost nothing - that is precisely why beating naive is hard,
        and a page that found a strong signal here would be more suspicious than encouraging.

        **The limit to keep in mind.** Everything here is one stock. With a watchlist of this size a
        few stocks will show an apparently significant late-momentum effect by luck alone, so a single
        passing test is not a finding.
        """
    )
    return


@app.cell
def _(config, cover, go, mo, models, problem, stock, ui):
    # 1. Coverage: hourly bars per day.
    if problem or not cover:
        coverage = mo.md("")
    else:
        _n = cover["counts"]
        if not len(_n):
            coverage = ui.missing(f"No day on {stock.value} has any hourly bars yet.")
        else:
            _fig = go.Figure(go.Histogram(
                x=_n, xbins=dict(start=-0.5, end=max(int(_n.max()), 8) + 0.5, size=1),
                marker_color=ui.PALETTE[0],
                hovertemplate="%{x} hourly bars<br>%{y} days<extra></extra>"))
            _fig.add_vline(x=config.HOURLY_MIN_BARS - 0.5, line_color=ui.BASELINE, line_dash="dot",
                           annotation_text="features need this many",
                           annotation_position="top right")
            _fig.update_layout(xaxis_title="hourly bars in the day", yaxis_title="days")
            _usable = cover["usable"]
            if _usable >= models.MIN_ROWS:
                _verdict = ui.badge("good", f"{_usable} usable days, past the {models.MIN_ROWS} a "
                                            f"ridge fit needs", f"{models.MIN_ROWS} usable days")
            else:
                _verdict = ui.badge("warn" if _usable else "bad",
                                    f"{_usable} usable days of the {models.MIN_ROWS} a ridge fit "
                                    f"needs", f"{models.MIN_ROWS} usable days")
            coverage = ui.section(
                "1. How many hourly bars does each day have?",
                ui.figure(_fig, height=280, legend=False),
                verdict=_verdict,
                how_to_read=(
                    f"One bar per count: how many days had that many hourly bars. The dotted line is "
                    f"{config.HOURLY_MIN_BARS} bars, the minimum for a day to produce any features - "
                    f"everything left of it is a day the ridge models sat out.\n\n"
                    f"A full US trading day gives about 7 hourly bars, a UK one about 8, so expect a "
                    f"tall spike near there and a short tail of half-days and holidays. What matters "
                    f"is not the shape but how much mass sits left of the dotted line."),
                good=("Nearly all the mass in one tall spike well right of the dotted line, with "
                      f"{models.MIN_ROWS} or more days clearing it. The ridge models then have a "
                      f"dense, even history to fit on, and their forecasts for this stock rest on "
                      f"the same quality of input on most days."),
                bad=("A large block of days at zero to three bars. Those days produce no features, so "
                     "the ridge models abstain and the stock is effectively forecast by the baselines "
                     "alone. Worse than a low total: a *patchy* history, where the fitted model has "
                     "learned from one regime and is asked about another."),
                unclear=(f"A total near {models.MIN_ROWS} with a long thin tail. The fit may exist "
                         f"but it is standing on the minimum, and the first thing to doubt about any "
                         f"forecast for this stock is the amount of history behind it."),
                numbers=mo.md(
                    f"**{stock.value}**: {cover['with_hours']} of {cover['days']} daily bars have any "
                    f"hourly bars, and **{cover['usable']}** have at least "
                    f"{config.HOURLY_MIN_BARS}. The most common day has **{cover['mode']}** bars. "
                    f"**{cover['short']:.0%}** of days with hourly data fall short of the minimum. A "
                    f"ridge fit needs **{models.MIN_ROWS}** days with features per stock."),
            )
    coverage
    return


@app.cell
def _(cover, go, mo, np, problem, stock, ui):
    # 2. RV against the close-to-close move: the scatter is already the right form.
    if problem or not cover:
        rv_view = mo.md("")
    elif cover["hourly"]["rv"].notna().sum() < 30:
        rv_view = ui.missing(f"Fewer than 30 days with hourly features on {stock.value}: nothing to "
                             f"compare yet.")
    else:
        _h = cover["hourly"].copy()
        _h["cc"] = np.log(_h["close"]).diff().abs()
        _h["rv_vol"] = np.sqrt(_h["rv"])
        _ok = _h.dropna(subset=["rv_vol", "cc"])
        _corr = float(np.corrcoef(_ok["rv_vol"], _ok["cc"])[0, 1])
        _fig = go.Figure(go.Scatter(
            x=_ok["rv_vol"] * 100, y=_ok["cc"] * 100, mode="markers", name="days",
            marker=dict(size=6, opacity=0.55, color=ui.PALETTE[0]), text=_ok["date"],
            hovertemplate="%{text}<br>realized vol %{x:.2f}%<br>close-to-close "
                          "%{y:.2f}%<extra></extra>"))
        _top = float(max(_ok["rv_vol"].max(), _ok["cc"].max()) * 100)
        _fig.add_trace(go.Scatter(
            x=[0, _top], y=[0, _top], mode="lines", name="equal",
            line=dict(dash="dot", color=ui.BASELINE), hoverinfo="skip"))
        _fig.update_layout(xaxis_title="realized volatility of the day (%, from hourly bars)",
                           yaxis_title="close-to-close move, absolute (%)")
        rv_view = ui.section(
            "2. Realized volatility against the day's move",
            ui.figure(_fig, height=340),
            verdict=ui.badge("good" if 0.3 <= _corr <= 0.9 else "warn",
                             f"Correlation {_corr:.2f} with the day's close-to-close move: "
                             + ("related but not the same measure" if 0.3 <= _corr <= 0.9
                                else "too close to a duplicate" if _corr > 0.9
                                else "barely related, which is hard to explain"),
                             "a correlation between 0.3 and 0.9"),
            how_to_read=(
                "Each dot is one day: how much the stock moved around inside the day (across) "
                "against how far it ended from where it started (up). The dotted line is where the "
                "two would be equal.\n\n"
                "**Dots should sit mostly below the line**, and that is the point of the chart. "
                "Realized volatility counts every hourly swing in both directions, so a day that "
                "whipsawed and came back has high volatility and a small net move. Those below-line "
                "dots are the information the ridge models get that a daily close cannot give them: "
                "how restless the stock was, not just where it finished."),
            good=("A broad cloud below the dotted line with a clear upward slope - correlated enough "
                  "that the measure is tracking real movement, loose enough that it is saying "
                  "something extra. That gap between the two measures is the whole reason for "
                  "collecting hourly bars."),
            bad=("Dots hugging the dotted line. Realized volatility would then be a more expensive "
                 "way to compute the close-to-close move, and the hourly collection is buying "
                 "nothing. Also bad: a shapeless cloud with no slope, which means the measure is "
                 "not tracking the stock's movement at all and something is wrong upstream."),
            unclear=("Fewer than a hundred dots, or a few extreme points stretching the axes so the "
                     "rest bunch into a corner. One crash day can set the correlation on its own; "
                     "hover the outliers and see whether a single date is carrying the number."),
        )
    rv_view
    return


@app.cell
def _(cover, features, go, mo, np, problem, stock, ui):
    # 3. The band: EWMA of RV against the old 60-day standard deviation.
    if problem or not cover or cover["hourly"]["rv"].notna().sum() < 30:
        band_view = mo.md("")
    else:
        _h = cover["hourly"].reset_index(drop=True)
        _ew = np.sqrt(features.ewma_rv(_h["rv"].to_numpy(dtype=float)))
        _old = np.log(_h["close"]).diff().rolling(60).std().to_numpy()
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=_h["date"], y=_ew * 100, mode="lines",
                                  name="EWMA of realized volatility (now)",
                                  line=dict(color=ui.PALETTE[0], width=2),
                                  hovertemplate="%{x}<br>%{y:.2f}% a day<extra></extra>"))
        _fig.add_trace(go.Scatter(x=_h["date"], y=_old * 100, mode="lines",
                                  name="60-day std of daily returns (before)",
                                  line=dict(color=ui.BASELINE, width=2, dash="dot"),
                                  hovertemplate="%{x}<br>%{y:.2f}% a day<extra></extra>"))
        _fig.update_layout(yaxis_title="daily volatility (%)")
        _last_ew, _last_old = float(_ew[-1]), float(_old[-1])
        _ratio = _last_ew / _last_old if _last_old > 0 else float("nan")
        band_view = ui.section(
            "3. The band: how jumpy is the stock right now?",
            ui.figure(_fig, height=320),
            verdict=ui.badge("good" if 0.5 <= _ratio <= 2.0 else "warn",
                             f"The band's volatility is {_ratio:.2f} times the old 60-day measure"
                             + ("" if 0.5 <= _ratio <= 2.0
                                else ", a large enough gap that which measure is used changes the "
                                     "band materially"),
                             "within half to twice the old measure"),
            how_to_read=(
                "Two ways of answering 'how much does this stock move in a day'. The **blue line** is "
                "what the bands actually use: an exponentially weighted average of realized "
                "volatility, which reacts within days. The **grey dotted line** is the old measure, "
                "the standard deviation of the last 60 daily returns, which takes weeks to turn.\n\n"
                "Watch the gaps rather than the levels. Where blue rises above grey, the old measure "
                "was understating risk and the bands would have been too narrow; where blue falls "
                "below, the old one was still carrying a shock that had passed. The grey line is "
                "also the fallback: on a stock with no hourly data, the bands are built from it."),
            good=("Blue tracking grey's general level while turning faster - leading it into calm and "
                  "stormy spells rather than wandering independently. That is a measure which is "
                  "both responsive and anchored, which is exactly what a band needs."),
            bad=("Blue persistently far below grey. Bands would then be systematically too narrow, "
                 "the forecasts would look more confident than they are, and band cover on the "
                 "*accuracy* page would come in well under the 80% it claims. Persistently far above "
                 "is the gentler failure: bands too wide to size a trade from."),
            unclear=("A grey line that only starts well into the chart, or a blue line with jumps "
                     "and flat stretches. Both mean sparse hourly data: the fallback needs 60 daily "
                     "returns before it exists at all, and flat stretches in blue are days with no "
                     "features carried forward."),
            numbers=mo.md(
                f"Today's daily volatility on {stock.value} is **{_last_ew:.2%}** by the new measure "
                f"and **{_last_old:.2%}** by the old one, a ratio of **{_ratio:.2f}x**. The q10 to "
                f"q90 band is that number times the square root of the hold, times 1.28 each side, "
                f"so a 5 day band is about **±{_last_ew * (5 ** 0.5) * 1.2816:.1%}** right now."),
        )
    band_view
    return


@app.cell
def _(cover, go, mo, np, problem, stock, ui):
    # 4. Late-session momentum against the next day's return, with a shuffled control.
    if problem or not cover or cover["hourly"]["late_mom"].notna().sum() < 60:
        late_view = mo.md("")
    else:
        _h = cover["hourly"].reset_index(drop=True)
        _nxt = np.log(_h["close"]).diff().shift(-1)
        _ok = _h.assign(nxt=_nxt).dropna(subset=["late_mom", "nxt"])
        _x, _y = _ok["late_mom"].to_numpy(), _ok["nxt"].to_numpy()
        _corr = float(np.corrcoef(_x, _y)[0, 1])
        _rng = np.random.default_rng(0)
        _null = np.array([np.corrcoef(_rng.permutation(_x), _y)[0, 1] for _ in range(300)])
        _p = float((1 + np.sum(np.abs(_null) >= abs(_corr))) / 301)
        _fig = go.Figure(go.Scatter(
            x=_x * 100, y=_y * 100, mode="markers", name="days",
            marker=dict(size=6, opacity=0.55, color=ui.PALETTE[0]), text=_ok["date"],
            hovertemplate="%{text}<br>late move %{x:+.2f}%<br>next day "
                          "%{y:+.2f}%<extra></extra>"))
        _fig.add_hline(y=0, line_color=ui.BASELINE, line_dash="dot")
        _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
        _fig.update_layout(xaxis_title="late-session return, last two hours (%)",
                           yaxis_title="next day's close-to-close return (%)")
        # No signal is the EXPECTED and healthy answer here, so it is not a warning.
        late_view = ui.section(
            "4. Does the end of the day say anything about tomorrow?",
            ui.figure(_fig, height=340, legend=False),
            verdict=ui.badge("good" if _p > 0.05 else "warn",
                             f"Correlation {_corr:+.3f}, and {_p:.0%} of shuffles are at least as "
                             f"extreme: "
                             + ("within what chance produces, which is the expected answer"
                                if _p > 0.05 else
                                "outside chance on this stock, which with a watchlist this size will "
                                "happen somewhere by luck"),
                             "a shuffled control at 5%"),
            how_to_read=(
                "Each dot is a day: how the stock moved in its last two hours (across) against what "
                "it did the next day (up). The dotted lines are zero on each axis.\n\n"
                "The correlation alone would be misleading, so the real test is the **shuffled "
                "control**: the late returns are randomly re-paired with the next-day returns 300 "
                "times, and the verdict reports how often chance alone produced a correlation at "
                "least this large. Read it the other way round from most charts here - **finding "
                "nothing is the good outcome**. A late-afternoon move that reliably predicted "
                "tomorrow would be an obvious, well-known effect, and seeing it on one stock in a "
                "watchlist of this size is far more likely to be luck than discovery."),
            good=("A shapeless cloud centred on the crossing of the dotted lines, with the control "
                  "saying chance explains it. That is an honest, efficient market and a feature that "
                  "is pulling its weight by measuring volatility rather than by predicting "
                  "direction - which is what the ridge models actually use it for."),
            bad=("A visible diagonal tilt *and* a control that rules out chance. That is the result "
                 "to distrust, not to celebrate: with this many stocks, one or two will pass by "
                 "luck, and the way to tell is to check the others before believing any of them. A "
                 "real effect would show on most of the watchlist."),
            unclear=("A few extreme days stretching both axes. Correlation is dominated by outliers, "
                     "so one crash day can create or destroy the whole number; hover the far dots "
                     "and see whether a single date is doing the work."),
            numbers=mo.md(
                f"Across {len(_ok)} days on {stock.value} the correlation is **{_corr:+.3f}**. "
                f"Shuffling the late returns 300 times gives a spread of "
                f"±{1.96 * _null.std():.3f}, and **{_p:.0%}** of shuffles are at least as extreme. "
                f"One stock is one test: with a watchlist this size, a few will pass by luck."),
        )
    late_view
    return


@app.cell
def _(db, go, json, mo, np, problem, ui):
    # 5. Conversion: the ridge weight table becomes a heat map. Weights are signed and on
    # standardised inputs, which is exactly what a diverging scale is for - and it makes the
    # usual finding (everything near zero) visible as a pale grid rather than a column of numbers.
    if problem:
        fits_view = mo.md("")
    else:
        _conn = db.connect_ro()
        try:
            _rows = _conn.execute(
                "SELECT model, symbol, horizon_bars, fitted_at, n_rows, params FROM model_params "
                "ORDER BY model, symbol, horizon_bars").fetchall()
        except Exception:
            _rows = []
        finally:
            _conn.close()
        _rows = [r for r in _rows if r[2] in (1, 5, 21)]
        if not _rows:
            fits_view = ui.missing(
                "No ridge fits stored yet. The nightly `forecast.py run` writes the newest fit of "
                "each ridge model; a backtest does not, so this section stays empty until a live run "
                "has happened.")
        else:
            _names = json.loads(_rows[0][5])["features"]
            _labels = [f"{_m} · {_s} · {_h}d" for _m, _s, _h, _at, _n, _p in _rows]
            _z = np.array([json.loads(_p)["beta"] for *_, _p in _rows], dtype=float)
            _lim = float(np.nanmax(np.abs(_z))) or 1.0
            _fig = go.Figure(go.Heatmap(
                z=_z, x=_names, y=_labels, zmid=0, zmin=-_lim, zmax=_lim,
                colorscale=list(ui.DIVERGING),
                text=np.round(_z, 3), texttemplate="%{text}", textfont={"size": 10},
                colorbar={"title": "weight", "thickness": 12},
                hovertemplate="<b>%{y}</b><br>%{x}: %{z:+.3f}<extra></extra>"))
            _fig.update_layout(yaxis={"autorange": "reversed"})
            _big = int((np.abs(_z) > 0.1).sum())
            _lean = _names[int(np.nanargmax(np.abs(_z).mean(axis=0)))]
            fits_view = ui.section(
                "5. What the ridge models weigh",
                ui.figure(_fig, height=140 + 30 * len(_labels), legend=False),
                verdict=ui.badge("good" if _big else "warn",
                                 f"{_big} of {_z.size} weights are above 0.1 in size; the input "
                                 f"leaned on most across these fits is {_lean}"
                                 if _big else
                                 f"Every one of the {_z.size} weights is under 0.1 in size: the fits "
                                 f"found almost nothing to lean on",
                                 "a weight above 0.1 on standardised inputs"),
                how_to_read=(
                    "One row per stored fit, one column per input. **Blue is a positive weight, red "
                    "negative, grey near zero**, and the scale is symmetric so the two colours are "
                    "comparable. Inputs are standardised before fitting, so the numbers compare "
                    "across columns: a bigger magnitude means the model leans on that input more.\n\n"
                    "Ridge deliberately shrinks every weight toward zero, so a pale grid is the "
                    "normal, honest result for daily stock returns - it means the fit found little "
                    "to predict, not that it is broken. The columns: `log_rv` is today's realized "
                    "volatility against its own average, `log_rv5` and `log_rv21` the 5 and 21 day "
                    "averages, `late_mom` late-session momentum, and `ret1`, `ret5`, `ret21` past "
                    "daily returns. Only holds of 1, 5 and 21 days are stored."),
                good=("A consistent pattern down a column - the same input weighted the same way "
                      "across stocks and holds. That is the signature of something general having "
                      "been found, and it is what would justify adding more features of that kind. "
                      "A pale grid is also a perfectly good outcome; it is honest."),
                bad=("The same input strongly blue for one stock and strongly red for another. The "
                     "fits are then disagreeing about the direction of the effect, which means each "
                     "has fitted its own stock's noise - and it predicts exactly the sign-flipping "
                     "seen on the *leaderboard* page's grid."),
                unclear=("Only one or two rows present, or a `Fitted on` count near the "
                         "minimum in the numbers below. A single fit says nothing about whether a "
                         "weight is stable, and a fit on the minimum history will move "
                         "substantially as more arrives."),
                numbers=mo.md("\n".join(
                    ["| Model | Stock | Hold | Fitted on | " + " | ".join(_names) + " |",
                     "|---|---|---|---|" + "---|" * len(_names)]
                    + [f"| {_m} | {_s} | {_h}d | {_n} days | "
                       + " | ".join(f"{b:+.3f}" for b in json.loads(_p)["beta"]) + " |"
                       for _m, _s, _h, _at, _n, _p in _rows])),
            )
    fits_view
    return


@app.cell
def _(config, models, ui):
    ui.foot(
        f"""
        `data/stocks.db`, read-only: `bars_1d` and `bars_1h` for the chosen stock, loaded through
        `engine.load_bars` so the features are computed by exactly the code the forecaster uses
        (`forecaster/features.py`). Section 5 reads `model_params`, which only the nightly
        `forecast.py run` writes - a backtest leaves it empty.

        A stock appears in the dropdown once it has 100 hourly bars. A day needs
        {config.HOURLY_MIN_BARS} hourly bars to produce features; a ridge fit needs
        {models.MIN_ROWS} such days per stock. The band uses an EWMA of realized volatility with
        decay 0.94, falling back to the 60-day standard deviation of daily returns. The late-momentum
        control is 300 permutations at seed 0.
        """,
        terms=("q10 to q90", "skill", "walk-forward", "block bootstrap"),
        see_also=("forecasts/accuracy", "models/leaderboard", "system/status"),
    )
    return


if __name__ == "__main__":
    app.run()
