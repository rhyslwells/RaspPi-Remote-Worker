# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/stocks_ledger.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/stocks_ledger.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): the paper_trades ledger
# (schema v6) and the forecasts it points at.

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np

    sys.path.insert(0, str(mo.notebook_dir().parent))
    from stocks import explore
    from stocks.collector import config, db
    from stocks.dashboard import queries as q

    return config, db, explore, mo, np, q


@app.cell
def _(mo):
    mo.md("""
    # Stocks: what the ledger tells you

    The ledger is the live record: every forecast a nightly run made, written down the moment it
    was made, and marked when it was the suggestion. This shows what it holds so far, how its live
    numbers compare with the backtest, and what it can and cannot tell you yet. Read only.
    """)
    return


@app.cell
def _(mo):
    mo.accordion(
        {
            "Why a ledger at all": mo.md(
                """
                A backtest re-issues forecasts for past days. Even with no look-ahead, it is re-run whenever a
                model changes, and the model that "won" was chosen by looking at those same backtest numbers. The
                ledger cannot be re-run: a row exists only because a live run recorded it before the outcome was
                known. A rebuild (`forecast.py backtest --rebuild`) deletes backtest rows but keeps every forecast
                in the ledger. That makes the ledger the only fully out-of-sample test of the suggestions, and the
                one to believe when it disagrees with the backtest.
                """
            )
        }
    )
    return


@app.cell
def _(config, db, q):
    problem = None
    daily, live, back = [], [], []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            daily = [k for k in q.horizons() if q.is_daily(k)]
            # Every scored daily forecast, split into live (in the ledger) and backtest (not in it).
            _rows = [dict(r) for r in _conn.execute(
                "SELECT f.model, f.horizon_bars AS h, substr(f.issued_at, 1, 10) AS day, e.status, "
                "e.pnl_gbp / e.stake_gbp AS ret, e.baseline_long_pnl_gbp / e.stake_gbp AS long_ret, "
                "p.forecast_id IS NOT NULL AS live, coalesce(p.assigned, 0) AS assigned, p.recorded_at "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "LEFT JOIN paper_trades p ON p.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade')")]
            live = [r for r in _rows if r["live"]]
            back = [r for r in _rows if not r["live"]]
        except Exception as exc:
            problem = ("No ledger in this database yet (it arrives with schema v6 on the first nightly run)."
                       if "paper_trades" in str(exc) else f"Could not read the database: {exc}")
        finally:
            _conn.close()
        if problem is None and not daily:
            problem = "No daily forecasts yet."
    return back, daily, live, problem


@app.cell
def _(daily, mo, problem, q):
    if problem:
        hold = None
        pick = mo.callout(mo.md(problem), kind="warn")
    else:
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in daily}, value=q.horizon_label(daily[0]), label="Hold")
        pick = hold
    pick
    return (hold,)


@app.cell
def _(config, hold, mo, problem, q):
    # What is in the ledger for this hold length, per model and as suggestions.
    if problem:
        summary = mo.md("")
    else:
        _by = q.ledger_by_model(hold.value)
        _sugg = q.ledger_suggestions(hold.value, limit=20)
        if not _by:
            summary = mo.callout(mo.md(
                "**The ledger is empty for this hold.** It fills from the first nightly run after the ledger was "
                "installed (version 0.22). Until then every number on the dashboard is a backtest."), kind="warn")
        else:
            _first = min(r["first_at"] for r in _by)
            _lines = ["| Model | Recorded | Trades | Scored | Hit rate | Net per trade | Total (£) | Always-long (£) |",
                      "|---|---|---|---|---|---|---|---|"]
            for _r in _by:
                _hit = "n/a" if _r["hit"] is None else f"{_r['hit']:.0%}"
                _ret = "n/a" if _r["mean_ret"] is None else f"{_r['mean_ret'] * 1e4:+.1f} bps"
                _tot = "n/a" if _r["total_pnl"] is None else f"{_r['total_pnl']:+.2f}"
                _lng = "n/a" if _r["long_pnl"] is None else f"{_r['long_pnl']:+.2f}"
                _lines.append(f"| {_r['model']} | {_r['recorded']} | {_r['trades'] or 0} | {_r['scored'] or 0} | {_hit} | "
                              f"{_ret} | {_tot} | {_lng} |")
            _s = ["| Recorded | Stock | Model | Call | Outcome | P&L (£) |", "|---|---|---|---|---|---|"]
            for _r in _sugg:
                _out = ("pending" if _r["status"] is None else
                        f"{_r['actual_return']:+.2%}" if _r["actual_return"] is not None else _r["status"])
                _pnl = "" if _r["pnl_gbp"] is None else f"{_r['pnl_gbp']:+.2f}"
                _s.append(f"| {_r['recorded_at'][:10]} | {_r['symbol']} | {_r['model']} | {_r['direction']} | "
                          f"{_out} | {_pnl} |")
            summary = mo.vstack([
                mo.md(f"## In the ledger: {q.horizon_label(hold.value)}, since {_first[:10]}"),
                mo.md("\n".join(_lines)),
                mo.md(f"Every model's forecast is recorded, not just the suggestion, so models can be compared on the "
                      f"same live days. Money is at the £{config.STAKE_GBP:.0f} stake after costs."),
                mo.md("**The suggestions themselves** (the assigned model's trades, newest first)\n\n" + "\n".join(_s))
                if len(_s) > 2 else mo.md("No suggestions recorded yet (no stock had an assigned model)."),
            ])
    summary
    return


@app.cell
def _(back, explore, hold, live, mo, np, problem, q):
    # Live against backtest, per model: the gap is the honest measure of how much the backtest flatters.
    if problem:
        gap = mo.md("")
    elif not live:
        gap = mo.callout(mo.md("**No live forecast has been scored yet.** The first ones mature a hold length after "
                               "the first nightly run; until then there is nothing to compare with the backtest."),
                         kind="info")
    else:
        _h = q.parse_horizon(hold.value)[1]

        def _ci(rows):
            _days = {}
            for r in rows:
                _days.setdefault(r["day"], []).append(r["ret"] * 1e4)
            _series = np.array([np.mean(v) for _, v in sorted(_days.items())])
            return explore.block_bootstrap_ci(_series, block=_h) if len(_series) >= 5 else None

        _lines = ["| Model | Backtest trades | Backtest net (bps) | Live trades | Live net (bps), 95% range |",
                  "|---|---|---|---|---|"]
        for _m in sorted({r["model"] for r in live if r["h"] == _h}):
            _b = [r for r in back if r["model"] == _m and r["h"] == _h and r["status"] == "scored"]
            _l = [r for r in live if r["model"] == _m and r["h"] == _h and r["status"] == "scored"]
            _bm = f"{np.mean([r['ret'] for r in _b]) * 1e4:+.1f}" if _b else "n/a"
            _ci_l = _ci(_l)
            _lm = ("n/a" if not _l else f"{np.mean([r['ret'] for r in _l]) * 1e4:+.1f}" if _ci_l is None else
                   f"{_ci_l[0]:+.1f} ({_ci_l[1]:+.1f} to {_ci_l[2]:+.1f})")
            _lines.append(f"| {_m} | {len(_b)} | {_bm} | {len(_l)} | {_lm} |")
        _assigned = [r for r in live if r["h"] == _h and r["assigned"] and r["status"] == "scored"]
        _days = len({r["day"] for r in _assigned})
        gap = mo.vstack([
            mo.md("## Live against backtest"),
            mo.md("\n".join(_lines)),
            mo.md("A live figure well below the backtest figure for the same model is the usual sign that the "
                  "backtest was flattered by the choice of model. The 95% range (blocks of the hold length) shows "
                  "how little a few weeks of live trades can pin down."),
            mo.callout(mo.md(
                f"**Scored suggestions so far: {len(_assigned)}**, on {_days} issue day(s). At "
                f"{_h}-day holds, neighbouring trades share {_h - 1} day(s) of price, so that is roughly "
                f"{max(_days // max(_h, 1), 0)} independent outcomes per stock. Far too few to conclude anything "
                "until it runs into the hundreds."), kind="info"),
        ])
    gap
    return


@app.cell
def _(mo):
    mo.md("""
    ## What the ledger does and does not tell you

    **It tells you**

    - What was suggested, when, and how it turned out, with no way to revise it after the fact.
    - How each model does on days it had not been tuned on, side by side on the same days.
    - Whether the backtest's ranking holds up live (the gap above).

    **It does not tell you**

    - *That a model has an edge*, until there are hundreds of scored trades. A good first month is mostly luck.
    - *What a real trade would have made.* Every trade opens exactly at the close the forecast was made from and
      closes exactly at the target close. Real orders fill later, at a spread, and the £10 stake and 10 bps cost
      are assumptions. Overnight gaps, missed fills and currency moves (the stake is in pounds, the stock is not)
      are not modelled.
    - *How the strategy does overall.* Trades overlap in time and stocks move together, so the P&L column is not
      a portfolio return and cannot be summed into one.
    - *Anything about stocks outside the watchlist,* which was itself picked by hand, after the fact.
    - *Days the Pi was off.* A catch-up run fills in the missed nights' forecasts, but only the forecasts from the
      newest close go in the ledger: the filled-in ones were made after the fact, so they count as backtest rows.
    """)
    return


if __name__ == "__main__":
    app.run()
