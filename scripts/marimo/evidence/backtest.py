# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/evidence/backtest.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/evidence/backtest.py
#
# Reads daily and hourly bars from data/stocks.db read-only (STOCKS_DB overrides the path) and replays
# the old rule models (defined in this notebook) and ridge_stock (scripts/stocks/forecaster/models.py)
# in memory. Nothing is written.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="How the backtest fools you",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks import explore
    from stocks.collector import config, db
    from stocks.forecaster import engine, models, standing
    from utils import notebook_ui as ui

    return config, db, engine, explore, go, mo, models, np, standing, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: how the backtest works, and how it fools you

    Replays one model over one stock's real closes exactly the way `forecast.py backtest` does, one
    issue day at a time - then breaks it on purpose, four ways: peeking at the future, ignoring
    costs, counting overlapping trades as independent, and keeping the best of many settings. Each
    one is a mistake that turns a losing rule into a winning-looking one, and the point of the page
    is to show how large each is on real data. Read only.
    """)
    return


@app.cell
def _(config, db, engine):
    # Every stock with enough closes for a backtest: its closes, plus its hourly features for ridge_stock.
    problem = None
    closes_by = {}
    bars_by = {}
    _entries = {e["yahoo"]: e for e in config.watchlist()}
    if not config.DB_PATH.exists():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            for (_s,) in _conn.execute("SELECT symbol FROM bars_1d GROUP BY symbol HAVING count(*) >= 300 ORDER BY symbol"):
                if _s not in _entries:
                    continue
                _bars = engine.load_bars(_conn, _entries[_s])
                _bars = _bars[_bars["close"] > 0].reset_index(drop=True)
                bars_by[_s] = _bars
                closes_by[_s] = (_bars["date"].tolist(), _bars["close"].to_numpy(dtype=float))
        except Exception as exc:
            problem = f"Could not read the bars: {exc}"
        finally:
            _conn.close()
        if problem is None and not closes_by:
            problem = "No stock has 300 daily closes yet (run collect.py backfill)."
    return bars_by, closes_by, problem


@app.cell
def _(RULE_FNS, closes_by, config, mo, problem):
    # The old rule models take milliseconds, so the page can replay years of days. They are no longer issued
    # by the nightly run (the dashboard uses naive, seasonal_naive and the ridge models); they stay here as
    # simple models to break on purpose. ridge_stock uses the hourly features and refits every 21 issue days,
    # so it is slower and abstains until the stock has 120 days with hourly data (about 700 days of 1h bars).
    # ridge_pooled and ensemble need every stock's features at once and are not replayed here.
    RULES = ["ridge_stock", *RULE_FNS]
    if problem:
        stock = hold = rule = None
        controls = mo.callout(mo.md(problem), kind="warn")
    else:
        stock = mo.ui.dropdown(list(closes_by), value=list(closes_by)[0], label="Stock")
        hold = mo.ui.dropdown({f"{h} days": h for h in config.DAILY_HORIZONS}, value="5 days", label="Hold")
        rule = mo.ui.dropdown(RULES, value="momentum_20", label="Model")
        controls = mo.hstack([stock, hold, rule], justify="start", wrap=True)
    controls
    return RULES, hold, rule, stock


@app.cell
def _(RULE_FNS, bars_by, models):
    _books = {}

    def model_fn(name, symbol):
        """The forecast function ``f(closes, h) -> return`` for one model name. ridge_stock reads the day's
        hourly features (row ``len(closes) - 1`` of the stock's bars) and returns 0 (no trade) where it
        abstains; the rules only need the closes."""
        if name != "ridge_stock":
            return RULE_FNS[name]
        if symbol not in _books:
            _books[symbol] = models.RidgeBook()
            _books[symbol].add(symbol, bars_by[symbol])
        book = _books[symbol]

        def ridge(closes, h):
            preds = book.predict(symbol, len(closes) - 1, (h,)).get("ridge_stock", ({}, ""))[0]
            return preds.get(h, 0.0)

        return ridge

    return (model_fn,)


@app.cell
def _(config, models, np):
    def replay(closes, fn, h, peek=0, cost_bps=None, start=None):
        """Walk-forward: on each issue day i the model sees closes[: i + 1 + peek] (peek > 0 is the bug) and
        forecasts the move to day i + h. Returns per-trade arrays (issue index, signed gross return, net return)
        for the days that traded; a forecast inside the threshold places no trade, as in the real scoring.
        ``start`` is the first issue index (default: the forecaster's warm-up)."""
        cost = (config.COST_BPS if cost_bps is None else cost_bps) / 1e4
        thr = config.DIRECTION_THRESHOLD_BPS / 1e4
        idx, gross = [], []
        for i in range(models.WARMUP - 1 if start is None else start, len(closes) - h - peek):
            pred = fn(closes[: i + 1 + peek], h)
            if abs(pred) <= thr:
                continue
            idx.append(i)
            gross.append(np.sign(pred) * (closes[i + h] / closes[i] - 1))
        gross = np.array(gross)
        return np.array(idx, dtype=int), gross, gross - cost

    def momentum(lookback):
        """The momentum rule: the last ``lookback`` sessions' return, scaled to h. ``momentum_20`` is 20."""
        return lambda c, h: float((c[-1] / c[-1 - lookback] - 1) * h / lookback)

    return momentum, replay


@app.cell
def _(models, momentum, np, standing):
    # The old rule models, each ``f(closes, h)`` -> the median simple return over h sessions from the closes up
    # to the issue day. The nightly run used to issue them; this notebook is their only user, so they live here.
    def mean_reversion_20(closes, h):
        """The price drifts back toward its 20-session average, closing the gap over 20 sessions
        (all of it by h = 20, a share h / 20 before that). The opposite bet to momentum."""
        return float(np.mean(closes[-20:]) / closes[-1] - 1) * min(h, 20) / 20

    def trend_21(closes, h):
        """A straight line fitted to the last 21 log closes (about a month), extended h sessions."""
        y = np.log(closes[-21:])
        return float(np.exp(np.polyfit(np.arange(len(y)), y, 1)[0] * h) - 1)

    def drift_60(closes, h):
        """The average daily return of the last 60 sessions carried forward h sessions: the dashboard's
        drift yardstick, ``standing.drift_forecast``."""
        return standing.drift_forecast(closes[-standing.DRIFT_DAYS - 1:], h)

    RULE_FNS = {"momentum_20": momentum(20), "mean_reversion_20": mean_reversion_20, "trend_21": trend_21,
                "drift_60": drift_60, "seasonal_naive": models.seasonal_naive}
    return (RULE_FNS,)


@app.cell
def _(closes_by, hold, model_fn, problem, replay, rule, stock):
    if problem:
        dates = closes = None
        honest = None
    else:
        dates, closes = closes_by[stock.value]
        _fn = model_fn(rule.value, stock.value)
        honest = replay(closes, _fn, hold.value)
    return closes, dates, honest


@app.cell
def _(closes, hold, honest, model_fn, momentum, np, problem, replay, rule, stock):
    # Each flaw at full strength, independent of the sliders below, so one chart can compare them.
    # Overlap is deliberately absent: it does not change the average, only the confidence in it.
    flaws = {}
    if not problem and len(honest[0]):
        _h = hold.value
        _fn = model_fn(rule.value, stock.value)
        _honest = honest[2].mean() * 1e4
        _gross = honest[1].mean() * 1e4                      # the same trades, costs ignored
        _leaky = replay(closes, _fn, _h, peek=_h)[2]          # the whole hold visible in advance
        _half, _looks = len(closes) // 2, list(range(5, 125, 5))
        _first, _second = [], []
        for _L in _looks:
            _idx, _g, _n = replay(closes, momentum(_L), _h, start=max(_looks))
            _a, _b = _n[_idx < _half - _h], _n[_idx >= _half]
            _first.append(_a.mean() * 1e4 if len(_a) else np.nan)
            _second.append(_b.mean() * 1e4 if len(_b) else np.nan)
        _best = int(np.nanargmax(_first))
        flaws = {
            "honest": _honest,
            "peek": (_leaky.mean() * 1e4 if len(_leaky) else np.nan),
            "free": _gross,
            "looks": _looks,
            "first": _first,
            "second": _second,
            "best": _best,
            "chosen": _first[_best],
            "kept": _second[_best],
            "typical": float(np.nanmedian(_second)),
        }
    return (flaws,)


@app.cell
def _(flaws, hold, mo, problem, rule, ui):
    # The page's own question: does this model survive honest treatment?
    if problem or not flaws:
        answer = mo.md("")
    else:
        _rule = "a positive net per trade with no look-ahead, real costs and one chosen setting"
        _h = flaws["honest"]
        _worst = max(flaws["peek"] - _h, flaws["free"] - _h, flaws["chosen"] - flaws["kept"])
        if _h > 0:
            answer = ui.answer("good", f"{rule.value} makes {_h:+.1f} bps a trade at the "
                                       f"{hold.value} day hold under honest treatment; the four "
                                       f"flaws could add up to {_worst:+.1f} bps on top", _rule)
        else:
            answer = ui.answer("bad", f"{rule.value} loses {abs(_h):.1f} bps a trade at the "
                                      f"{hold.value} day hold under honest treatment. A single "
                                      f"flaw below is worth up to {_worst:+.1f} bps, which is how "
                                      f"a rule like this comes to look profitable", _rule)
    answer
    return


@app.cell
def _(config, ui):
    ui.about(
        f"""
        **The question.** How much of a backtest result can be manufactured by mistakes rather than
        earned by the model?

        **The decision it informs.** How much weight to put on *any* backtest number elsewhere in
        this repo - including the champion rule's own. This page is the reason the ledger exists: a
        live, out-of-sample record cannot be inflated by the four flaws below, and a backtest can.

        **The four flaws, and what each one does**

        1. **Look-ahead.** The model is handed closes that did not exist when the forecast was
           issued. Even one day of a {config.DAILY_HORIZONS[0] if config.DAILY_HORIZONS else 1} day
           move is part of what it is scored on, so a losing rule becomes a winning one. Real leaks
           are subtler than this slider: a revised price, a moving average that includes today, a
           stock list chosen because those stocks did well.
        2. **Ignoring costs.** Small per trade, decisive in total. A rule that trades daily
           multiplies {config.COST_BPS:.0f} bps by hundreds, which is why a short hold needs a
           bigger edge per trade than a long one to end up in the same place.
        3. **Overlapping trades.** A forecast issued daily and held h days shares h-1 days of price
           with its neighbour. This one does **not** inflate the average - it inflates the
           confidence, narrowing the interval until an unproven edge looks settled.
        4. **Best of many.** Try enough settings and one looks good by chance. The honest number is
           what the chosen setting does *next*, on data it was not chosen on. This happens one level
           up too: the champion rule picks the best of ten or more models per stock, so a champion's
           backtest record is flattered in exactly the same way.

        **What walk-forward means, and why it is checked.** On each issue day the model sees only
        closes up to that day, then forecasts the move to day i+h; the forecast is scored once its
        target close exists. `tests/test_stocks_models.py` asserts this for every model, which is
        what makes flaw 1 a demonstration here rather than a live risk.

        **The limit to keep in mind.** The rule models on this page - momentum, mean reversion,
        trend, drift - are no longer issued by the nightly run. They are kept because they are simple
        enough to break legibly. `ridge_stock` is replayed properly and abstains until the stock has
        enough hourly history; `ridge_pooled` and `ensemble` need every stock at once and are not
        replayed here.
        """
    )
    return


@app.cell
def _(flaws, go, mo, problem, rule, ui):
    # Conversion (f): the four flaws on one bar chart, as how much each adds to the apparent
    # result, so their relative size is visible before any of the demonstrations below.
    if problem or not flaws:
        summary = mo.md("")
    else:
        _h = flaws["honest"]
        _items = [
            ("Ignoring costs", flaws["free"] - _h),
            ("Best of 24 settings", flaws["chosen"] - flaws["kept"]),
            ("Seeing the whole hold", flaws["peek"] - _h),
        ]
        _items.sort(key=lambda kv: kv[1])
        _fig = go.Figure(go.Bar(
            x=[v for _, v in _items], y=[k for k, _ in _items], orientation="h",
            marker_color=ui.PALETTE[1],
            hovertemplate="%{y}<br>adds %{x:+.1f} bps a trade<extra></extra>"))
        _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
        _fig.update_layout(xaxis_title="bps a trade this flaw adds to the apparent result")
        _biggest = max(_items, key=lambda kv: kv[1])
        summary = ui.section(
            "How much each flaw is worth",
            ui.figure(_fig, height=260, legend=False),
            verdict=ui.badge("warn",
                             f"{_biggest[0]} is the largest single distortion here, worth "
                             f"{_biggest[1]:+.1f} bps a trade against an honest {_h:+.1f}",
                             "nothing: this chart measures the mistakes, it does not judge them"),
            how_to_read=(
                f"Each bar is how many bps a trade that one mistake *adds* to "
                f"{rule.value}'s apparent result, measured on this stock and hold against the "
                f"honest figure of {_h:+.1f} bps. Longer bar, more flattering mistake.\n\n"
                f"Only three bars appear, and the omission is the point: **overlapping trades do "
                f"not change the average at all**, so they cannot appear on this axis. They narrow "
                f"the confidence interval instead, which is why that flaw gets its own section "
                f"below rather than a bar here - and why it is the easiest of the four to commit "
                f"without noticing."),
            good=("Short bars. If none of the mistakes would move the result much on this stock, "
                  "then a backtest number here is relatively robust, and the honest figure is close "
                  "to the best case anyone could claim."),
            bad=("A bar several times the honest figure - which is the usual case. It means the gap "
                 "between a careful backtest and a careless one is larger than the entire effect "
                 "being measured, so any backtest result from an unknown method should be treated "
                 "as uninformative rather than as evidence."),
            unclear=("Bars that change a lot when you switch stock or model. These are measured on "
                     "one stock's history with one rule, so they size the mistakes rather than "
                     "estimate them generally - read them as 'this is the order of magnitude', not "
                     "as a constant."),
        )
    summary
    return


@app.cell
def _(closes, honest, mo, models, problem):
    if problem or len(honest[0]) == 0:
        day = None
        day_pick = mo.md("" if problem else "This model placed no trades on this stock at this hold.")
    else:
        day = mo.ui.slider(models.WARMUP - 1, len(closes) - 30, value=len(closes) - 120, label="Issue day", full_width=True)
        day_pick = day
    day_pick if not problem else mo.md("")
    return (day,)


@app.cell
def _(closes, config, dates, day, go, hold, mo, model_fn, problem, rule, stock, ui):
    if problem or day is None:
        walk = mo.md("")
    else:
        _i, _h = day.value, hold.value
        _pred = model_fn(rule.value, stock.value)(closes[: _i + 1], _h)
        _lo = max(0, _i - 150)
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=dates[_lo: _i + 1], y=closes[_lo: _i + 1], mode="lines", name="what the model saw"))
        _fig.add_trace(go.Scatter(x=dates[_i: _i + _h + 20], y=closes[_i: _i + _h + 20], mode="lines",
                                  line=dict(dash="dot"), name="not yet known"))
        _fig.add_trace(go.Scatter(x=[dates[_i + _h]], y=[closes[_i] * (1 + _pred)], mode="markers",
                                  marker=dict(size=11, symbol="x"), name="forecast"))
        _fig.add_vline(x=dates[_i], line_color="grey")
        _fig.update_layout(xaxis_title="", yaxis_title="close")
        _actual = closes[_i + _h] / closes[_i] - 1
        _thr = config.DIRECTION_THRESHOLD_BPS / 1e4
        _call = "long" if _pred > _thr else "short" if _pred < -_thr else "no trade"
        _right = (_pred > 0) == (_actual > 0)
        walk = ui.section(
            "1. Walk-forward, one day at a time",
            ui.figure(_fig, height=320),
            verdict=ui.badge("good" if _call == "no trade" or _right else "warn",
                             f"On {dates[_i]} it called {_call} from {_i + 1} closes; the price then "
                             f"moved {_actual:+.2%}",
                             "the call matching the direction that followed"),
            how_to_read=(
                "The solid line is everything the model could see on the issue day; the dotted line "
                "is what happened afterwards, which it could not. The cross is where its forecast "
                "put the price. The vertical line is the issue day itself.\n\n"
                "Move the slider and watch the solid line extend while the dotted line retreats. "
                "The backtest does exactly this for every issue day in the history, then scores "
                "each forecast once its target close exists. Because each forecast is built only "
                "from closes up to its own issue day, the backtest cannot use the future - that is "
                "what *walk-forward* means, and `tests/test_stocks_models.py` asserts it for every "
                "model. One day is one sample, so a cross near the dotted line proves nothing on "
                "its own; the point here is the mechanism, not the hit."),
            good=("The cross landing near where the dotted line ends, repeatedly, as you move the "
                  "slider. One good day is luck; the same thing at many slider positions is the "
                  "only version of this chart that means anything."),
            bad=("A forecast that tracks the dotted line suspiciously well at every slider "
                 "position. On this page that would mean a leak, and section 2 is the deliberate "
                 "version of exactly that failure - compare the two and the resemblance is the "
                 "lesson."),
            unclear=("A flat forecast and a 'no trade' call. The model's expected move did not clear "
                     "the threshold, which is a legitimate answer and earns exactly zero - not a "
                     "failure, just an abstention."),
            numbers=mo.md(f"On **{dates[_i]}** {rule.value} saw {_i + 1} closes and nothing after. "
                          f"It forecast **{_pred:+.2%}** over {_h} days (**{_call}**); the price "
                          f"actually moved **{_actual:+.2%}**. The direction threshold is "
                          f"{config.DIRECTION_THRESHOLD_BPS:.0f} bps."),
        )
    walk
    return


@app.cell
def _(hold, mo, problem):
    peek = None if problem else mo.ui.slider(0, hold.value, value=1, label="Days of the future the model may see")
    peek if not problem else mo.md("")
    return (peek,)


@app.cell
def _(closes, hold, honest, mo, model_fn, peek, problem, replay, rule, stock, ui):
    if problem or len(honest[0]) == 0:
        leak = mo.md("")
    else:
        _fn = model_fn(rule.value, stock.value)
        _leaky = replay(closes, _fn, hold.value, peek=peek.value)

        def _row(name, r):
            _n = len(r[1])
            return (f"| {name} | {_n} | {(r[1] > 0).mean():.0%} | {r[2].mean() * 1e4:+.1f} |" if _n else
                    f"| {name} | 0 | n/a | n/a |")

        _hn = honest[2].mean() * 1e4 if len(honest[2]) else float("nan")
        _hl = _leaky[2].mean() * 1e4 if len(_leaky[2]) else float("nan")
        leak = ui.section(
            "2. Look-ahead: the backtest that cannot lose",
            mo.md("\n".join(["| Version | Trades | Hit rate | Net per trade (bps) |",
                             "|---|---|---|---|", _row("honest", honest),
                             _row(f"sees {peek.value} day(s) ahead", _leaky)])),
            verdict=ui.badge("bad" if _hl > _hn else "good",
                             f"{peek.value} day(s) of the future turns {_hn:+.1f} bps a trade into "
                             f"{_hl:+.1f}" if peek.value else
                             "The slider is at zero, so both rows are the same honest backtest",
                             "no difference between the two rows"),
            how_to_read=(
                "Two runs of the same model over the same days. The second is handed a few closes "
                "it should not have had, set by the slider; at zero the two rows are identical, and "
                "at the full hold the model can see the entire move it is about to be scored on.\n\n"
                "Slide it up one day at a time and watch the bottom row improve. That is the whole "
                "lesson: the closes it peeks at are *part of* the move being scored, so the "
                "improvement is not a better forecast but a partly revealed answer."),
            good=("The two rows identical at a slider value of zero - which is the real system. "
                  "That equality is what the walk-forward tests guarantee, and it is the only state "
                  "in which a backtest number means anything."),
            bad=("A dramatic gap at one day of look-ahead. The more dramatic it is, the more a "
                 "subtle leak would matter: and real leaks are far subtler than this slider. A "
                 "price later revised, a moving average that quietly includes today, a stock list "
                 "chosen because those stocks did well - each is a fraction of a day's peek, spread "
                 "over every trade."),
            unclear=("A small gap, or 'n/a' because the leaky version placed no trades. Some rules "
                     "barely benefit from a single day, which says more about the rule's time scale "
                     "than about leaks being harmless."),
            numbers=mo.md("The cure for every variant of this is one rule: **every number a "
                          "forecast uses must have existed when the forecast was issued.** That is "
                          "what `tests/test_stocks_models.py` checks, model by model."),
        )
    leak
    return


@app.cell
def _(mo, problem):
    cost = None if problem else mo.ui.slider(0, 50, value=10, step=1, label="Cost per trade (bps)")
    cost if not problem else mo.md("")
    return (cost,)


@app.cell
def _(config, cost, go, honest, mo, np, problem, ui):
    if problem or len(honest[0]) == 0:
        costs = mo.md("")
    else:
        _gross = honest[1] * 1e4
        _net = _gross - cost.value
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(y=np.cumsum(_gross) / 1e4 * config.STAKE_GBP, mode="lines", name="before costs"))
        _fig.add_trace(go.Scatter(y=np.cumsum(_net) / 1e4 * config.STAKE_GBP, mode="lines", name=f"after {cost.value} bps"))
        _fig.update_layout(xaxis_title="trade number",
                           yaxis_title=f"£ on £{config.STAKE_GBP:.0f} a trade")
        _even = _gross.mean()
        costs = ui.section(
            "3. Costs: small per trade, large in total",
            ui.figure(_fig, height=300),
            verdict=ui.badge("good" if _net.mean() > 0 else "bad",
                             f"{_even:+.1f} bps a trade before costs, {_net.mean():+.1f} after "
                             f"{cost.value}"
                             + (f"; it breaks even at {_even:.0f} bps of cost" if _even > 0
                                else "; it loses money before any cost at all"),
                             "a positive net after costs"),
            how_to_read=(
                f"The same trades accumulated twice: once gross, once after the cost the slider "
                f"sets. The gap between the lines widens with every trade, because the cost is paid "
                f"every time while the edge is only earned on average.\n\n"
                f"The system assumes {config.COST_BPS:.0f} bps of spread plus fees for every trade "
                f"on every stock. Read the **slope** of the lower line rather than its level: a "
                f"line that ends up positive after a long climb and a long fall is a different "
                f"proposition from one that rises steadily."),
            good=("Both lines rising, with the after-costs line still clearly climbing at the right "
                  "edge. Then the edge is larger than the friction over the whole period rather "
                  "than only in a favourable stretch."),
            bad=("A gross line that rises while the net line falls. The model is finding something, "
                 "and it is smaller than the cost of acting on it - the single most common way a "
                 "promising rule dies. Trading daily multiplies a small cost by hundreds, which is "
                 "why short holds need a bigger edge per trade than long ones."),
            unclear=("Both lines nearly flat, or a shape dominated by one or two steps. A cumulative "
                     "chart makes a single large win look like a trend, so check the per-trade "
                     "figures in the verdict rather than the final height."),
        )
    costs
    return


@app.cell
def _(explore, go, hold, honest, mo, np, problem, ui):
    if problem or len(honest[0]) < 20:
        overlap = mo.md("")
    else:
        _h = hold.value
        _net = honest[2] * 1e4
        _n = len(_net)
        _se = _net.std(ddof=1) / np.sqrt(_n)
        _mean, _lo, _hi = explore.block_bootstrap_ci(_net, block=_h)
        _naive_w, _block_w = 3.92 * _se, _hi - _lo
        _ratio = _block_w / _naive_w if _naive_w else float("nan")
        # The two intervals on one axis: same centre, honestly different widths.
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(
            x=[_mean], y=["treated as independent"], mode="markers",
            marker=dict(size=12, color=ui.BASELINE), name="naive",
            error_x=dict(type="data", symmetric=True, array=[1.96 * _se],
                         color=ui.BASELINE, thickness=3),
            hovertemplate=f"naive: {_mean:+.1f}, width {_naive_w:.1f} bps<extra></extra>"))
        _fig.add_trace(go.Scatter(
            x=[_mean], y=[f"blocks of {_h} days"], mode="markers",
            marker=dict(size=12, color=ui.PALETTE[0]), name="block bootstrap",
            error_x=dict(type="data", symmetric=False, array=[_hi - _mean],
                         arrayminus=[_mean - _lo], color=ui.PALETTE[0], thickness=3),
            hovertemplate=f"blocks: {_mean:+.1f}, {_lo:+.1f} to {_hi:+.1f}<extra></extra>"))
        _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
        _fig.update_layout(xaxis_title="net per trade, bps of stake after costs")
        _flips = _lo <= 0 <= _hi and not (_mean - 1.96 * _se <= 0 <= _mean + 1.96 * _se)
        overlap = ui.section(
            "4. Overlapping trades are not independent",
            ui.figure(_fig, height=220, legend=False),
            verdict=ui.badge("bad" if _flips else "warn",
                             f"Counting the overlap widens the range {_ratio:.1f} times, from "
                             f"{_naive_w:.1f} to {_block_w:.1f} bps"
                             + (" - which is the difference between an edge that looks proven and "
                                "one that does not" if _flips else ""),
                             "the two ranges being the same width"),
            how_to_read=(
                f"The same {_n} trades, the same average, two different claims about how sure we "
                f"can be. The **grey bar treats every trade as independent evidence**; the blue bar "
                f"resamples in blocks of {_h} days so that overlapping trades are not counted "
                f"twice.\n\n"
                f"Both dots sit at exactly the same place - this flaw does not change the average, "
                f"which is precisely why it is the easiest of the four to commit without noticing. "
                f"A forecast issued daily and held {_h} days shares {_h - 1} day(s) of price with "
                f"its neighbour, so these {_n} trades are worth about {_n // _h} independent ones."),
            good=("The two bars nearly the same width, which happens only at a one day hold where "
                  "there is no overlap to correct for. Then the naive interval was telling the "
                  "truth and no correction is needed."),
            bad=("A grey bar clear of zero and a blue bar straddling it. The naive calculation says "
                 "'proven' and the honest one says 'not yet' - from identical data. Every claim of "
                 "an edge in this repo uses the blue version, which is why they read as more "
                 "cautious than a naive backtest would."),
            unclear=("Both bars straddling zero. The correction did not change the conclusion "
                     "because there was no conclusion to change; the honest answer at this hold is "
                     "still 'not enough evidence'."),
            numbers=mo.md("\n".join([
                "| Treating the trades as | Net per trade (bps), 95% range | Width |",
                "|---|---|---|",
                f"| independent (the naive sum) | {_mean:+.1f} "
                f"({_mean - 1.96 * _se:+.1f} to {_mean + 1.96 * _se:+.1f}) | {_naive_w:.1f} |",
                f"| overlapping (block bootstrap, blocks of {_h}) | {_mean:+.1f} "
                f"({_lo:+.1f} to {_hi:+.1f}) | {_block_w:.1f} |",
                "", f"These {_n} trades are worth about {_n // _h} independent ones. *How long "
                    f"until we can tell?* and the Results pages all use the block version."])),
        )
    overlap
    return


@app.cell
def _(flaws, go, mo, problem, ui):
    # Overfitting: try 24 lookbacks on the first half of the data, keep the best, test it on the second half.
    if problem or not flaws:
        overfit = mo.md("")
    else:
        _looks, _first, _second = flaws["looks"], flaws["first"], flaws["second"]
        _best, _chosen, _kept = flaws["best"], flaws["chosen"], flaws["kept"]
        _fig = go.Figure()
        _fig.add_trace(go.Bar(x=_looks, y=_first, name="first half (chosen on)",
                              marker_color=ui.PALETTE[0],
                              hovertemplate="%{x} sessions<br>%{y:+.1f} bps<extra>chosen on"
                                            "</extra>"))
        _fig.add_trace(go.Bar(x=_looks, y=_second, name="second half (never seen)",
                              marker_color=ui.BASELINE,
                              hovertemplate="%{x} sessions<br>%{y:+.1f} bps<extra>unseen"
                                            "</extra>"))
        _fig.add_vline(x=_looks[_best], line_color=ui.PALETTE[1], line_dash="dot",
                       annotation_text="the one that looked best", annotation_position="top")
        _fig.update_layout(barmode="group", xaxis_title="momentum lookback (sessions)",
                           yaxis_title="net bps per trade")
        overfit = ui.section(
            "5. Overfitting: the best of many is flattered",
            ui.figure(_fig, height=320),
            verdict=ui.badge("bad" if _kept < _chosen else "good",
                             f"The best of {len(_looks)} lookbacks made {_chosen:+.1f} bps on the "
                             f"half it was chosen on and {_kept:+.1f} on the half it never saw",
                             "the chosen setting holding up on unseen data"),
            how_to_read=(
                f"Every momentum lookback from 5 to 120 sessions, scored twice: **blue on the first "
                f"half of the history**, where the winner is chosen, and **grey on the second "
                f"half**, which that choice never saw. The dotted line marks the lookback with the "
                f"tallest blue bar.\n\n"
                f"Compare the two bars at the dotted line, and ignore everything else. The blue one "
                f"is the number a careless backtest would report; the grey one is what the setting "
                f"actually went on to do. The median of all {len(_looks)} on the second half - "
                f"{flaws['typical']:+.1f} bps - is the fairer expectation for a setting picked "
                f"without foresight."),
            good=("A grey bar at the dotted line about as tall as its blue neighbour, and a blue "
                  "profile that is smooth rather than spiky. A smooth profile means neighbouring "
                  "settings agree, which is the signature of a real effect rather than one lucky "
                  "parameter."),
            bad=("A tall blue bar at the dotted line with a short or negative grey one beside it. "
                 "The winner was chosen *because* of noise, and the noise did not repeat. This "
                 "happens one level up too: the champion rule picks the best of ten or more models "
                 "per stock, so a champion's backtest record is flattered in exactly this way - "
                 "which is why the title needs a margin to change hands, why the ledger exists, and "
                 "why a live record outweighs any backtest."),
            unclear=("A ragged blue profile with no clear winner, or halves that disagree about "
                     "every setting. Then the experiment has not got enough data to choose from, "
                     "and the right conclusion is that no lookback has been shown to work."),
            numbers=mo.md(f"Best of {len(_looks)} lookbacks on the first half: "
                          f"**{_looks[_best]} sessions** at **{_chosen:+.1f} bps** a trade. The "
                          f"same setting on the second half, which it never saw: "
                          f"**{_kept:+.1f} bps**. Median of all {len(_looks)} on the second half: "
                          f"**{flaws['typical']:+.1f} bps**."),
        )
    overfit
    return


@app.cell
def _(config, ui):
    ui.foot(
        f"""
        `data/stocks.db`, read-only: daily and hourly bars only, for stocks with at least 300 daily
        closes. Every model on this page is replayed **in memory** - no stored forecast or eval is
        read, and nothing is written, so this page cannot be affected by, or affect, the real record.

        The replay is the same walk-forward shape as `forecast.py backtest`: on issue day i the model
        sees closes up to i, forecasts the move to i+h, and places a trade only if the forecast
        clears {config.DIRECTION_THRESHOLD_BPS:.0f} bps. Costs default to
        {config.COST_BPS:.0f} bps a trade, the stake to £{config.STAKE_GBP:.0f}. Intervals are
        moving-block bootstraps at 95% with blocks the length of the hold.

        The rule models - momentum, mean reversion, trend, drift - are defined in this notebook and
        are no longer issued by the nightly run. `ridge_stock` is the real model and abstains until
        the stock has enough hourly history; `ridge_pooled` and `ensemble` need every stock at once
        and are not replayed here.
        """,
        terms=("walk-forward", "bps", "block bootstrap", "independent trades", "no-trade", "edge"),
        see_also=("evidence/sample_size", "results/ledger", "models/ranking"),
    )
    return


if __name__ == "__main__":
    app.run()
