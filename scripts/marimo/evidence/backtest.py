# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/evidence/backtest.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/evidence/backtest.py
#
# Reads daily and hourly bars from data/stocks.db read-only (STOCKS_DB overrides the path) and replays
# the old rule models (defined in this notebook) and ridge_stock (scripts/stocks/forecaster/models.py) in memory.
# Nothing is written.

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
    from stocks import explore
    from stocks.collector import config, db
    from stocks.forecaster import engine, models, standing

    return config, db, engine, explore, go, mo, models, np, standing


@app.cell
def _(mo):
    mo.md("""
    # Stocks: how the backtest works, and how it fools you

    Replays one model over one stock's real closes the way `forecast.py backtest` does, one
    issue day at a time, then breaks it on purpose: peeking at the future, ignoring costs, counting
    overlapping trades as independent, and picking the best of many settings. Read only.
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
def _(closes, honest, mo, models, problem):
    if problem or len(honest[0]) == 0:
        day = None
        day_pick = mo.md("" if problem else "This model placed no trades on this stock at this hold.")
    else:
        day = mo.ui.slider(models.WARMUP - 1, len(closes) - 30, value=len(closes) - 120, label="Issue day", full_width=True)
        day_pick = day
    mo.vstack([mo.md("## 1. Walk-forward, one day at a time"), day_pick]) if not problem else mo.md("")
    return (day,)


@app.cell
def _(closes, config, dates, day, go, hold, mo, model_fn, problem, rule, stock):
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
        _fig.update_layout(height=300, margin=dict(l=50, r=10, t=10, b=40), legend=dict(orientation="h", y=-0.25))
        _actual = closes[_i + _h] / closes[_i] - 1
        _thr = config.DIRECTION_THRESHOLD_BPS / 1e4
        _call = "long" if _pred > _thr else "short" if _pred < -_thr else "no trade"
        walk = mo.vstack([
            mo.as_html(_fig),
            mo.md(
                f"On **{dates[_i]}** {rule.value} saw {_i + 1} closes and nothing after. It forecast "
                f"**{_pred:+.2%}** over {_h} days (**{_call}**); the price actually moved **{_actual:+.2%}**. "
                "Move the slider: the backtest does exactly this for every issue day, then scores each forecast "
                "once its target close exists. Because each forecast is made from the closes up to its own issue "
                "day, the backtest cannot use the future. That is what *walk-forward* means, and what "
                "`tests/test_stocks_models.py` checks for every model."
            ),
        ])
    walk
    return


@app.cell
def _(hold, mo, problem):
    peek = None if problem else mo.ui.slider(0, hold.value, value=1, label="Days of the future the model may see")
    mo.vstack([mo.md("## 2. Look-ahead: the backtest that cannot lose"), peek]) if not problem else mo.md("")
    return (peek,)


@app.cell
def _(closes, hold, honest, mo, model_fn, peek, problem, replay, rule, stock):
    if problem or len(honest[0]) == 0:
        leak = mo.md("")
    else:
        _fn = model_fn(rule.value, stock.value)
        _leaky = replay(closes, _fn, hold.value, peek=peek.value)

        def _row(name, r):
            _n = len(r[1])
            return (f"| {name} | {_n} | {(r[1] > 0).mean():.0%} | {r[2].mean() * 1e4:+.1f} |" if _n else
                    f"| {name} | 0 | n/a | n/a |")

        leak = mo.vstack([
            mo.md("\n".join(["| Version | Trades | Hit rate | Net per trade (bps) |", "|---|---|---|---|",
                             _row("honest", honest), _row(f"sees {peek.value} day(s) ahead", _leaky)])),
            mo.md(
                "The leaky version is the same model handed a few closes it should not have. Even one day of the "
                "future can turn a losing momentum or trend rule into a winning one, because the closes it peeks at "
                "are part of the move it is scored on; slide it to the full hold to see a backtest that cannot lose. Real leaks are subtler: a price that was later revised, a moving average "
                "that includes today, a stock list chosen because it did well. The cure is the same: every number "
                "a forecast uses must have existed when it was issued."
            ),
        ])
    leak
    return


@app.cell
def _(mo, problem):
    cost = None if problem else mo.ui.slider(0, 50, value=10, step=1, label="Cost per trade (bps)")
    mo.vstack([mo.md("## 3. Costs: small per trade, large in total"), cost]) if not problem else mo.md("")
    return (cost,)


@app.cell
def _(config, cost, go, honest, mo, np, problem):
    if problem or len(honest[0]) == 0:
        costs = mo.md("")
    else:
        _gross = honest[1] * 1e4
        _net = _gross - cost.value
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(y=np.cumsum(_gross) / 1e4 * config.STAKE_GBP, mode="lines", name="before costs"))
        _fig.add_trace(go.Scatter(y=np.cumsum(_net) / 1e4 * config.STAKE_GBP, mode="lines", name=f"after {cost.value} bps"))
        _fig.update_layout(height=280, xaxis_title="trade number", yaxis_title=f"£ on £{config.STAKE_GBP:.0f} a trade",
                           margin=dict(l=50, r=10, t=10, b=40), legend=dict(orientation="h", y=-0.3))
        _even = _gross.mean()
        costs = mo.vstack([
            mo.as_html(_fig),
            mo.md(
                f"Before costs this model averages **{_even:+.1f} bps** a trade; after {cost.value} bps it averages "
                f"**{_net.mean():+.1f}**. "
                + (f"It breaks even at **{_even:.0f} bps** of cost. " if _even > 0 else
                   "It loses money before any cost at all. ")
                + f"The dashboard assumes {config.COST_BPS:.0f} bps (spread plus fees) for every trade, every stock. "
                "A trade every day multiplies a small cost by hundreds, which is why short holds need a bigger "
                "edge per trade than long ones."
            ),
        ])
    costs
    return


@app.cell
def _(explore, hold, honest, mo, np, problem):
    if problem or len(honest[0]) < 20:
        overlap = mo.md("")
    else:
        _h = hold.value
        _net = honest[2] * 1e4
        _n = len(_net)
        _se = _net.std(ddof=1) / np.sqrt(_n)
        _mean, _lo, _hi = explore.block_bootstrap_ci(_net, block=_h)
        overlap = mo.vstack([
            mo.md("## 4. Overlapping trades are not independent"),
            mo.md(
                "\n".join([
                    "| Treating the trades as | Net per trade (bps), 95% range | Width |", "|---|---|---|",
                    f"| independent (the naive sum) | {_mean:+.1f} ({_mean - 1.96 * _se:+.1f} to {_mean + 1.96 * _se:+.1f}) "
                    f"| {3.92 * _se:.1f} |",
                    f"| overlapping (block bootstrap, blocks of {_h}) | {_mean:+.1f} ({_lo:+.1f} to {_hi:+.1f}) | "
                    f"{_hi - _lo:.1f} |",
                ])
            ),
            mo.md(
                f"A forecast is issued every day but held {_h} days, so neighbouring trades share {_h - 1} day(s) of "
                f"price. These {_n} trades are worth about {_n // _h} independent ones. Treating them as independent "
                "makes the range too narrow and an edge look proven when it is not. The dashboard's evidence and "
                "the *how long until we can tell* notebook use the block version."
            ),
        ])
    overlap
    return


@app.cell
def _(closes, go, hold, mo, momentum, np, problem, replay):
    # Overfitting: try 24 lookbacks on the first half of the data, keep the best, test it on the second half.
    if problem:
        overfit = mo.md("")
    else:
        _h = hold.value
        _half = len(closes) // 2
        _looks = list(range(5, 125, 5))
        _first, _second = [], []
        for _L in _looks:
            _idx, _g, _n = replay(closes, momentum(_L), _h, start=max(_looks))  # same days for every lookback
            _a, _b = _n[_idx < _half - _h], _n[_idx >= _half]
            _first.append(_a.mean() * 1e4 if len(_a) else np.nan)
            _second.append(_b.mean() * 1e4 if len(_b) else np.nan)
        _best = int(np.nanargmax(_first))
        _fig = go.Figure()
        _fig.add_trace(go.Bar(x=_looks, y=_first, name="first half (chosen on)"))
        _fig.add_trace(go.Bar(x=_looks, y=_second, name="second half (unseen)"))
        _fig.update_layout(barmode="group", height=300, xaxis_title="momentum lookback (sessions)",
                           yaxis_title="net bps per trade", margin=dict(l=50, r=10, t=10, b=40),
                           legend=dict(orientation="h", y=-0.3))
        overfit = mo.vstack([
            mo.md("## 5. Overfitting: the best of many is flattered"),
            mo.as_html(_fig),
            mo.callout(mo.md(
                f"The best of 24 lookbacks on the first half was **{_looks[_best]} sessions**, at "
                f"**{_first[_best]:+.1f} bps** a trade. On the second half, which it never saw, the same setting made "
                f"**{_second[_best]:+.1f} bps**. The median of all 24 on the second half was "
                f"{np.nanmedian(_second):+.1f}."), kind="info"),
            mo.md(
                "Pick the best of enough settings and one will look good by chance. The honest number is what the "
                "chosen setting does next, on data it was not chosen on. The same thing happens one level up: the "
                "dashboard picks the best of ten or more models on each stock, so the winner's backtest record is "
                "flattered in the same way. That is why the champion needs a margin to change hands, why the "
                "ledger exists, and why a model's live record matters more than its backtest."
            ),
        ])
    overfit
    return


if __name__ == "__main__":
    app.run()
