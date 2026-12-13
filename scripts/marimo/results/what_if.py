# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/results/what_if.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/results/what_if.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path) through the dashboard's own
# queries, so the figures match the What if page.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="What if I had followed it",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config
    from stocks.dashboard import queries as q
    from utils import notebook_ui as ui

    return config, go, mo, q, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: what if I had followed it

    Replays every scored forecast as a trade of a chosen stake, for one model and stock, against
    always-long and naive. It answers "what would £10 a trade have made?" and also what the path was
    like on the way: the worst drop from a peak and the worst single trade. Read only.
    """)
    return


@app.cell
def _(config, q):
    problem = None
    holds, syms, models = [], [], []
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        holds = q.horizons()
        _with = q.latest_forecast_dates()  # only stocks that have forecasts
        syms = [s["yahoo"] for s in q.symbols() if s["yahoo"] in _with]
        models = q.models()
        if not holds or not syms:
            problem = "No daily forecasts yet. Run a backtest first."
    return holds, models, problem, syms


@app.cell
def _(config, holds, mo, models, problem, q, syms):
    # Built here, shown in the controls row below the page's answer.
    if problem:
        hold = stock = model = stake = window = None
    else:
        hold = mo.ui.dropdown({q.horizon_label(k): k for k in holds}, value=q.horizon_label(holds[0]),
                              label="Hold")
        stock = mo.ui.dropdown(["All stocks", *syms], value="All stocks", label="Stock")
        model = mo.ui.dropdown(models, value=models[-1], label="Model")
        stake = mo.ui.number(1, 1000, step=1, value=config.STAKE_GBP, label="Stake per trade (£)")
        window = mo.ui.dropdown({"All history": None, "Last 30 days": 30, "Last 60 days": 60,
                                 "Last 120 days": 120}, value="All history", label="Window")
    return hold, model, stake, stock, window


@app.cell
def _(hold, model, problem, q, stake, stock, window):
    # One replay, shared by the answer above the controls and the section below them.
    sim = None
    if not problem:
        _sym = None if stock.value == "All stocks" else stock.value
        sim = q.stake_simulation(_sym, model.value, hold.value, float(stake.value), window.value)
    return (sim,)


@app.cell
def _(mo, problem, sim, ui):
    # The page's own question: would following it have beaten doing nothing?
    if problem or not sim:
        answer = mo.md("")
    else:
        _rule = "£0, the cash stance"
        if sim["net"] > 0:
            answer = ui.answer("good", f"Following it would have made {ui.gbp(sim['net'])} over "
                                      f"{sim['n_trades']} trades, against £0 for doing nothing", _rule)
        elif sim["net"] < 0:
            answer = ui.answer("bad", f"Following it would have lost {ui.gbp(sim['net'])} over "
                                     f"{sim['n_trades']} trades: cash would have done better", _rule)
        else:
            answer = ui.answer("unknown", "Nothing scored for this choice yet", _rule)
    answer
    return


@app.cell
def _(ui):
    ui.about(
        """
        **The question.** Put a number on it: if you had taken every one of these forecasts as a trade of a
        fixed stake, what would the account have done, and what would it have felt like on the way?

        **What a replay is.** Every scored forecast becomes a trade: open at the exact close the forecast was
        made from, close at the target day's close, pay the cost once. A no-trade call stakes nothing and
        earns nothing. The curves add those up in order, so the line is the running total, not a portfolio
        value - trades overlap in time, so at any moment more than one stake is at risk.

        **What you can decide from this page**

        - *A curve that climbs steadily and ends above always-long:* the model is worth more than simply
          owning the stock over the same period, which is the strong version of the claim.
        - *A profitable end but a deep drop on the way:* the number flatters it. You have to be able to sit
          through the drawdown for the end point to mean anything.
        - *A curve that only separates in the last stretch:* the profit rests on a handful of recent trades,
          not on the model.

        **What it does not tell you**

        - *That this would happen again.* The model was ranked on these same days, and this page re-uses
          that ranking. Treat a profit here as the ceiling, and the *ledger* notebook as the floor.
        - *A portfolio return.* Overlapping trades mean the total staked is not money you ever needed at
          once, and the stocks move together, so the curves cannot be added across stocks.
        - *Real fills.* No spread beyond the flat cost, no gaps, no slippage, and the stake is in pounds
          while the stock is not.
        """
    )
    return


@app.cell
def _(hold, mo, model, problem, stake, stock, ui, window):
    ui.missing(problem) if problem else mo.vstack([
        mo.hstack([hold, stock, model], justify="start", gap=1),
        mo.hstack([stake, window], justify="start", gap=1),
    ], gap=0.4)
    return


@app.cell
def _(go, mo, problem, sim, ui):
    if problem:
        out = mo.md("")
    elif not sim:
        out = ui.missing("Nothing scored for this choice. Try another model, stock or hold length.")
    else:
        _fig = go.Figure()
        # The rule is the first series; every yardstick is grey, so a yardstick is never mistaken for it.
        for _i, (_name, _curve) in enumerate(sim["curves"].items()):
            _first = _i == 0
            _fig.add_trace(go.Scatter(
                x=_curve.index, y=_curve.values, mode="lines", name=_name,
                line={"color": ui.PALETTE[0] if _first else ui.BASELINE, "width": 2 if _first else 1.5,
                      "dash": None if _first else "dot"}))
        _fig.add_hline(y=0, line_dash="dot", line_color=ui.AXIS)
        _fig.update_layout(yaxis_title="cumulative net £")
        _win = sim["wins"] / sim["n_trades"] if sim["n_trades"] else 0
        _stats = mo.hstack([
            mo.stat(ui.gbp(sim["net"]), label="Net after costs"),
            mo.stat(ui.gbp(sim["always_long"]), label="Always-long"),
            mo.stat(ui.gbp(sim["naive"]), label="Naive"),
            mo.stat(f"£{sim['max_drawdown']:.2f}", label="Worst drop from a peak"),
        ], justify="start", wrap=True)
        out = ui.section(
            f"£{sim['stake']:.0f} a trade, {sim['first'][:10]} to {sim['last'][:10]}",
            mo.vstack([
                _stats,
                mo.md(f"{sim['n_trades']} trades placed ({_win:.0%} won), {sim['n_no_trade']} no-trade days. "
                      f"Best trade {ui.gbp(sim['best'])}, worst {ui.gbp(sim['worst'])}. Total staked "
                      f"£{sim['staked']:.0f} (trades overlap, so not all at once)."),
                ui.figure(_fig, height=380),
            ], gap=0.4),
            verdict=ui.badge("good" if sim["net"] > sim["always_long"] else "warn",
                             f"{ui.gbp(sim['net'])} against {ui.gbp(sim['always_long'])} for owning the stock "
                             f"throughout", "always-long, the capability yardstick"),
            how_to_read=(
                "The solid line is the rule; the dotted grey lines are the yardsticks - always-long (owning "
                "the stock over the same windows) and naive (tomorrow equals today). Everything is cumulative "
                "pounds after costs, starting at zero, so the dotted zero line is the cash stance: doing "
                "nothing.\n\n"
                "**Worst drop from a peak** is the drawdown: the largest fall from a running high to the low "
                "that followed it. It is the number that decides whether a curve is followable - a profit you "
                "would have abandoned halfway is not a profit you would have had."),
            good=("A line that rises in many small steps, finishes above zero and above always-long, and "
                  "whose worst drop is small next to the final total. Steady beats large: it is the shape "
                  "that survives being measured on different days."),
            bad=("A line below zero, or one that finishes high only after a drawdown as big as the gain. "
                 "Also bad: a flat line that jumps once - that is a single trade carrying everything, and it "
                 "will not repeat."),
            unclear=("A short window, or few trades placed. With a handful of trades the end point is mostly "
                     "noise and the drawdown is undersampled, so neither number means much. The trade count "
                     "beside the stats is the thing to check first."),
        )
    out
    return


@app.cell
def _(ui):
    ui.foot(
        """
        Read from `data/stocks.db`, read-only, through the dashboard's own
        `scripts/stocks/dashboard/queries.py:stake_simulation`, so every figure matches the What if page.
        Nothing is written.

        The replay uses the stored scores: each trade's return is the one already recorded in
        `forecast_evals`, scaled to the stake chosen here, with the cost applied once per trade. The model
        shown was ranked on the same days it is being scored on, which is why this page is a ceiling and the
        *ledger* notebook, which only contains forecasts written down before the outcome, is the floor.
        """,
        terms=("drawdown", "no-trade", "bps", "champion", "walk-forward"),
        see_also=("results/headline", "results/ledger", "models/leaderboard"),
    )
    return


if __name__ == "__main__":
    app.run()
