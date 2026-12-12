# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/hourly_features.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/hourly_features.py
#
# Reads daily and hourly bars (and, if a live run has happened, the stored ridge fits) from data/stocks.db
# read-only (STOCKS_DB overrides the path). The maths is in scripts/stocks/forecaster/features.py.
# Needs the hourly backfill: run stocks_collect backfill with bar size 1h first.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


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

    return config, db, engine, features, go, json, mo, models, np


@app.cell
def _(mo):
    mo.md("""
    # Stocks: what the hourly bars give the models

    Forecasts are still daily, but the ridge models read each day's **hourly** bars to measure how
    jumpy the day was (realized volatility) and how it ended (late-session momentum). This shows those
    inputs on one stock: how many hourly bars each day has, why realized volatility beats the old
    60-day spread, whether late momentum says anything about tomorrow, and what the fitted models
    weigh. Read only.
    """)
    return


@app.cell
def _(mo):
    mo.accordion(
        {
            "About this page: what it tells you and what you can decide": mo.md(
                """
                **Hourly coverage.** A day with fewer than 4 hourly bars gives no features, so the ridge
                models say nothing that day (the baselines still forecast). Yahoo's hourly data has gaps; a
                high share of short days means the ridge models will often abstain on that stock.

                **Realized volatility (RV).** The sum of squared hourly log returns inside one local trading
                day, plus the squared return from the previous day's last hourly close to this day's first (the
                overnight gap and the first hour, about two thirds of a day's variance, so leaving it out made every
                band about 1.7 times too narrow). It uses about 7 prices a day instead of 2, so it is a
                steadier read of how much the stock moves than a single close-to-close return.

                **The band.** Every model's q10 to q90 range uses the EWMA (decay 0.94) of daily RV, times
                the square root of the hold. Where hourly data is missing it falls back to the standard
                deviation of the last 60 daily returns. The chart shows how different the two are.

                **Late momentum.** The log return over the last two hourly bars of the day. Whether it
                predicts the next day is an empirical question; the shuffled control tells you if the
                relationship is bigger than chance. Expect little: that is what makes beating naive hard.

                **What you can decide:** whether to trust a stock's ridge forecasts (coverage), whether the
                bands are sensible, and which inputs the models actually lean on.
                """
            )
        }
    )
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
            _syms = [r[0] for r in _conn.execute("SELECT symbol FROM bars_1h GROUP BY symbol HAVING COUNT(*) >= 100 ORDER BY symbol")]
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
def _(bars_by, config, go, mo, np, problem, stock):
    # 1. Coverage: hourly bars per day.
    if problem:
        coverage = mo.md("")
        hourly = None
    else:
        _b = bars_by[stock.value]
        hourly = _b[_b["n_bars"].notna()].reset_index(drop=True)
        _n = hourly["n_bars"].to_numpy(dtype=int)
        _short = float((_n < config.HOURLY_MIN_BARS).mean()) if len(_n) else float("nan")
        _fig = go.Figure(go.Histogram(x=_n, xbins=dict(start=-0.5, end=max(_n.max(), 8) + 0.5, size=1)))
        _fig.update_layout(height=260, xaxis_title="hourly bars in the day", yaxis_title="days",
                           margin=dict(l=50, r=10, t=10, b=40))
        _days = len(_b)
        coverage = mo.vstack([
            mo.md("## 1. How many hourly bars does each day have?"),
            mo.as_html(_fig),
            mo.md(
                f"**{stock.value}**: {len(hourly)} of {_days} daily bars have any hourly bars; the most common "
                f"day has **{int(np.bincount(_n).argmax())}**. **{_short:.0%}** of those days have fewer than "
                f"{config.HOURLY_MIN_BARS} bars, so they give no features and the ridge models abstain on them. "
                f"The ridge fits need {120} days with features per stock before they forecast at all."
            ),
        ])
    coverage
    return (hourly,)


@app.cell
def _(go, hourly, mo, np, problem, stock):
    # 2. RV against the close-to-close move.
    if problem or hourly is None or hourly["rv"].notna().sum() < 30:
        rv_view = mo.md("" if problem else "Fewer than 30 days with hourly features: nothing to compare yet.")
    else:
        _h = hourly.copy()
        _h["cc"] = np.log(_h["close"]).diff().abs()
        _h["rv_vol"] = np.sqrt(_h["rv"])
        _ok = _h.dropna(subset=["rv_vol", "cc"])
        _corr = float(np.corrcoef(_ok["rv_vol"], _ok["cc"])[0, 1])
        _fig = go.Figure(go.Scatter(x=_ok["rv_vol"] * 100, y=_ok["cc"] * 100, mode="markers",
                                    marker=dict(size=5, opacity=0.5), text=_ok["date"], name="days"))
        _top = float(max(_ok["rv_vol"].max(), _ok["cc"].max()) * 100)
        _fig.add_trace(go.Scatter(x=[0, _top], y=[0, _top], mode="lines", line=dict(dash="dot"), name="equal"))
        _fig.update_layout(height=320, xaxis_title="realized volatility of the day (%, from hourly bars)",
                           yaxis_title="close-to-close move, absolute (%)", margin=dict(l=50, r=10, t=10, b=40),
                           legend=dict(orientation="h", y=-0.25))
        rv_view = mo.vstack([
            mo.md("## 2. Realized volatility against the day's move"),
            mo.as_html(_fig),
            mo.md(
                f"Each dot is a day. Realized volatility tracks the size of the close-to-close move "
                f"(correlation **{_corr:.2f}**), but not exactly: it splits the day into pieces and counts "
                f"every hourly swing, up or down. A day that went nowhere but whipsawed has high RV and a small "
                f"move. That is the extra information the models get: how restless the stock was, not only where "
                f"it ended."
            ),
        ])
    rv_view
    return


@app.cell
def _(features, go, hourly, mo, np, problem, stock):
    # 3. The band: EWMA of RV against the old 60-day standard deviation.
    if problem or hourly is None or hourly["rv"].notna().sum() < 30:
        band_view = mo.md("")
    else:
        _h = hourly.reset_index(drop=True)
        _ew = np.sqrt(features.ewma_rv(_h["rv"].to_numpy(dtype=float)))
        _old = np.log(_h["close"]).diff().rolling(60).std().to_numpy()
        _fig = go.Figure()
        _fig.add_trace(go.Scatter(x=_h["date"], y=_ew * 100, mode="lines", name="EWMA of realized volatility (now)"))
        _fig.add_trace(go.Scatter(x=_h["date"], y=_old * 100, mode="lines", name="60-day std of daily returns (before)"))
        _fig.update_layout(height=300, yaxis_title="daily volatility (%)", margin=dict(l=50, r=10, t=10, b=40),
                           legend=dict(orientation="h", y=-0.25))
        _last_ew, _last_old = float(_ew[-1]), float(_old[-1])
        _ratio = _last_ew / _last_old if _last_old > 0 else float("nan")
        band_view = mo.vstack([
            mo.md("## 3. The band: how jumpy is the stock right now?"),
            mo.as_html(_fig),
            mo.md(
                f"Today's daily volatility on {stock.value} is **{_last_ew:.2%}** by the new measure and "
                f"**{_last_old:.2%}** by the old one (new is **{_ratio:.2f}x** old). The q10 to q90 band is that "
                f"number times the square root of the hold, times 1.28 each side, so a 5-day band is "
                f"about **±{_last_ew * (5 ** 0.5) * 1.2816:.1%}** now. The EWMA reacts within days to a calm or "
                f"stormy spell; the 60-day figure takes weeks, which is why it understated risk after a shock "
                f"and overstated it after things calmed down."
            ),
        ])
    band_view
    return


@app.cell
def _(go, hourly, mo, np, problem, stock):
    # 4. Late-session momentum against the next day's return, with a shuffled control.
    if problem or hourly is None or hourly["late_mom"].notna().sum() < 60:
        late_view = mo.md("")
    else:
        _h = hourly.reset_index(drop=True)
        _nxt = np.log(_h["close"]).diff().shift(-1)
        _ok = _h.assign(nxt=_nxt).dropna(subset=["late_mom", "nxt"])
        _x, _y = _ok["late_mom"].to_numpy(), _ok["nxt"].to_numpy()
        _corr = float(np.corrcoef(_x, _y)[0, 1])
        _rng = np.random.default_rng(0)
        _null = np.array([np.corrcoef(_rng.permutation(_x), _y)[0, 1] for _ in range(300)])
        _p = float((1 + np.sum(np.abs(_null) >= abs(_corr))) / 301)
        _fig = go.Figure(go.Scatter(x=_x * 100, y=_y * 100, mode="markers", marker=dict(size=5, opacity=0.5),
                                    text=_ok["date"], name="days"))
        _fig.update_layout(height=320, xaxis_title="late-session return, last two hours (%)",
                           yaxis_title="next day's close-to-close return (%)", margin=dict(l=50, r=10, t=10, b=40))
        late_view = mo.vstack([
            mo.md("## 4. Does the end of the day say anything about tomorrow?"),
            mo.as_html(_fig),
            mo.md(
                f"Across {len(_ok)} days on {stock.value} the correlation is **{_corr:+.3f}**. Shuffling the "
                f"late returns 300 times gives a spread of ±{1.96 * _null.std():.3f}, and **{_p:.0%}** of shuffles "
                f"are at least as extreme. "
                + ("That is within what chance produces: treat it as no signal on this stock. "
                   if _p > 0.05 else
                   "That is outside chance on this stock, but check the others before believing it. ")
                + "One stock is one test; with 21 stocks, a few will pass by luck."
            ),
        ])
    late_view
    return


@app.cell
def _(config, db, json, mo, problem):
    # 5. What the stored ridge fits weigh (only after a live run has written model_params).
    if problem:
        fits_view = mo.md("")
    else:
        _conn = db.connect_ro()
        try:
            _rows = _conn.execute(
                "SELECT model, symbol, horizon_bars, fitted_at, n_rows, params FROM model_params "
                "ORDER BY model, symbol, horizon_bars"
            ).fetchall()
        except Exception:
            _rows = []
        finally:
            _conn.close()
        if not _rows:
            fits_view = mo.vstack([
                mo.md("## 5. What the ridge models weigh"),
                mo.md("No fits stored yet. `forecast.py run` (the nightly run) writes the newest fit of each "
                      "ridge model; a backtest does not."),
            ])
        else:
            _names = json.loads(_rows[0][5])["features"]
            _lines = ["| Model | Stock | Hold | Fitted on | " + " | ".join(_names) + " |",
                      "|---|---|---|---|---|" + "---|" * len(_names)]
            for _m, _s, _h, _at, _n, _p in _rows:
                if _h not in (1, 5, 21):
                    continue
                _beta = json.loads(_p)["beta"]
                _lines.append(f"| {_m} | {_s} | {_h}d | {_n} days | " + " | ".join(f"{b:+.3f}" for b in _beta) + " |")
            fits_view = mo.vstack([
                mo.md("## 5. What the ridge models weigh"),
                mo.md("\n".join(_lines)),
                mo.md(
                    "Weights are on standardised inputs, so they compare across columns: a bigger magnitude means "
                    "the model leans on that input more. Ridge shrinks every weight toward zero (alpha 1.0), so "
                    "weights near 0 mean an input the model found little use for; all-small rows mean it "
                    "found little to predict at all, which is the usual honest answer for daily stock returns. "
                    "Columns: `log_rv` is today's RV against its EWMA, `log_rv5` and `log_rv21` are the 5 and "
                    "21-day averages, `late_mom` is late-session momentum, `ret1`, `ret5`, `ret21` are past "
                    "daily returns. Only holds of 1, 5 and 21 days are shown."
                ),
            ])
    fits_view
    return


if __name__ == "__main__":
    app.run()
