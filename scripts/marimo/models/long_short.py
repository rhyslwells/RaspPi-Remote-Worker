# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/long_short.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/long_short.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): scored daily forecasts, split by the
# call's direction. Baselines are excluded. Writes nothing.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Long against short",
    css_file="../_theme.css",
)


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import pandas as pd
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir().parents[1]))
    from stocks.collector import config, db
    from stocks.dashboard import queries as q
    from stocks.forecaster.models import BASELINES
    from utils import notebook_ui as ui

    return BASELINES, config, db, go, mo, np, pd, q, ui


@app.cell
def _(mo):
    mo.md("""
    # Stocks: long calls against short calls

    A model that only makes money in one direction is the most common false positive there is: in a
    rising market, buy calls look clever and short calls look bad whatever the model knows. This splits
    each model's trades into long and short, so you can see which side its profit actually came from -
    and whether the short calls are usable at all, since many UK accounts, an ISA among them, cannot
    short. Read only.
    """)
    return


@app.cell
def _(config, db, pd, q):
    problem = None
    trades = pd.DataFrame()
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            trades = pd.DataFrame([dict(r) for r in _conn.execute(
                "SELECT f.symbol, f.model, f.horizon_bars AS h, f.direction, "
                "e.direction_hit AS hit, e.pnl_gbp / e.stake_gbp * 10000 AS net_bps, e.actual_return "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND e.status = 'scored'")])
        finally:
            _conn.close()
        if trades.empty:
            problem = "No scored trades yet. Run a backtest first."
    return problem, trades


@app.cell
def _(mo, problem, q, trades):
    if problem:
        hold = stock = None
        pick = mo.callout(mo.md(problem), kind="warn")
    else:
        _hs = sorted(trades["h"].unique())
        hold = mo.ui.dropdown({q.horizon_label(f"1d:{h}"): int(h) for h in _hs},
                              value=q.horizon_label(f"1d:{_hs[0]}"), label="Hold")
        stock = mo.ui.dropdown(["All stocks", *sorted(trades["symbol"].unique())],
                               value="All stocks", label="Stock")
        pick = mo.hstack([hold, stock], justify="start", wrap=True)
    pick
    return hold, stock


@app.cell
def _(BASELINES, hold, np, pd, problem, stock, trades):
    split = pd.DataFrame()
    if not problem:
        _d = trades[trades["h"] == hold.value]
        if stock.value != "All stocks":
            _d = _d[_d["symbol"] == stock.value]
        _rows = []
        for _m, _g in _d.groupby("model"):
            if _m in BASELINES:
                continue
            _row = {"model": _m}
            for _side in ("long", "short"):
                _s = _g[_g["direction"] == _side]
                _row[f"{_side}_n"] = len(_s)
                _row[f"{_side}_bps"] = float(_s["net_bps"].mean()) if len(_s) else np.nan
                _row[f"{_side}_hit"] = float(_s["hit"].mean()) if len(_s) else np.nan
            _rows.append(_row)
        split = pd.DataFrame(_rows)
    return (split,)


@app.cell
def _(mo, problem, split, ui):
    # The page's own question: is any model's profit coming from both sides, or just one?
    if problem or split.empty:
        answer = mo.md("")
    else:
        _rule = "at least 20 trades on both sides, and both sides positive"
        _fair = split[(split["long_n"] >= 20) & (split["short_n"] >= 20)]
        _both = _fair[(_fair["long_bps"] > 0) & (_fair["short_bps"] > 0)]
        _one = _fair[((_fair["long_bps"] > 0) & (_fair["short_bps"] <= 0))
                     | ((_fair["short_bps"] > 0) & (_fair["long_bps"] <= 0))]
        if _fair.empty:
            answer = ui.answer("unknown", "No model has 20 trades on both sides for this choice, so "
                                          "no comparison is fair yet. Widen it to all stocks, or a "
                                          "longer hold", _rule)
        elif not _both.empty:
            answer = ui.answer("good", f"{len(_both)} of {len(_fair)} models with a fair sample earn "
                                       f"on both sides: {', '.join(_both['model'])}", _rule)
        elif not _one.empty:
            answer = ui.answer("warn", f"No model earns on both sides: {len(_one)} of {len(_fair)} "
                                       f"with a fair sample earn on one side only, which is what a "
                                       f"market trend looks like rather than a forecasting edge",
                               _rule)
        else:
            answer = ui.answer("bad", f"None of the {len(_fair)} models with a fair sample is "
                                      f"positive on either side", _rule)
    answer
    return


@app.cell
def _(config, ui):
    ui.about(
        f"""
        **The question.** Where does a model's profit come from - being right about rises, being right
        about falls, or both?

        **The decision it informs.** Two things. Whether a model's record is believable at all, and
        whether it is usable in the account you actually have.

        **Why one-sided profit is the classic trap.** Over any period the market mostly rose, a model
        that leans long will show a profit on its long calls and a loss on its short calls - and so
        would a coin that was biased toward "buy". The long figure is then measuring the market's drift
        and the model's bias at the same time, with no way to separate them. A model that earns on
        **both** sides has made a claim the drift cannot explain, which is far stronger evidence from
        the same number of trades.

        **Why it matters practically.** A short-only edge is unusable in an ISA and most UK general
        accounts, so a model whose profit lives entirely on its short calls has an edge you cannot
        act on. Better to know that before following it.

        **How to read the counts.** The threshold here is 20 trades on a side before anything is said
        about it, which is low - it is a floor for saying anything at all, not a sample worth trusting.
        Overlapping trades share days of price movement, so the real independent sample is smaller
        than the count shown.

        **The limit to keep in mind.** Net is after the {config.COST_BPS:.0f} bps cost but there is no
        interval on these figures: with the sample split in two the ranges would be wider than the
        numbers. Treat the sides as a diagnostic of *where* profit came from, not as a measurement of
        how much.
        """
    )
    return


@app.cell
def _(go, mo, np, problem, split, ui):
    # Conversion: the grouped bar chart with angled labels and the seven-column table both become
    # one grouped dot plot, one row per model, so the two sides sit on a shared axis and the model
    # names read straight on a phone.
    if problem or split.empty:
        sides = ui.missing("No trades for this choice: try all stocks, or another hold.")
    else:
        _d = split.sort_values("long_bps").reset_index(drop=True)
        _labels = list(_d["model"])
        _fig = go.Figure()
        for _i, (_side, _name) in enumerate((("long", "long calls"), ("short", "short calls"))):
            _fig.add_trace(go.Scatter(
                x=_d[f"{_side}_bps"], y=_labels, mode="markers", name=_name,
                marker=dict(size=12, color=ui.PALETTE[_i],
                            symbol="circle" if _side == "long" else "diamond"),
                customdata=np.stack([_d[f"{_side}_n"],
                                     _d[f"{_side}_hit"].fillna(-1) * 100], axis=-1),
                hovertemplate=(f"<b>%{{y}}</b>, {_name}<br>%{{x:+.1f}} bps a trade"
                               "<br>%{customdata[0]:.0f} trades, hit rate "
                               "%{customdata[1]:.0f}%<extra></extra>")))
        _fig.add_vline(x=0, line_color=ui.BASELINE, line_dash="dot")
        _fig.update_layout(xaxis_title="net per trade, bps of stake after costs")

        _lines = ["| Model | Long trades | Long hit | Long net (bps) | Short trades | Short hit "
                  "| Short net (bps) |", "|---|---|---|---|---|---|---|"]

        def _f(value, fmt):
            return "n/a" if np.isnan(value) else format(value, fmt)

        for _r in split.sort_values("long_bps", ascending=False).itertuples():
            _lines.append(f"| {_r.model} | {_r.long_n} | {_f(_r.long_hit, '.0%')} | "
                          f"{_f(_r.long_bps, '+.1f')} | {_r.short_n} | {_f(_r.short_hit, '.0%')} | "
                          f"{_f(_r.short_bps, '+.1f')} |")

        _fair = split[(split["long_n"] >= 20) & (split["short_n"] >= 20)]
        _both = _fair[(_fair["long_bps"] > 0) & (_fair["short_bps"] > 0)]
        _short_only = _fair[(_fair["short_bps"] > 0) & (_fair["long_bps"] <= 0)]
        _long_only = _fair[(_fair["long_bps"] > 0) & (_fair["short_bps"] <= 0)]
        _neither = _fair[(_fair["long_bps"] <= 0) & (_fair["short_bps"] <= 0)]
        _rule_both = "both sides positive on 20+ trades each"
        if _fair.empty:
            _verdict = ui.badge("unknown", "No model has 20 trades on both sides for this choice",
                                "20 trades a side")
        elif not _both.empty:
            _verdict = ui.badge("good", f"{', '.join(_both['model'])} positive on both sides, which "
                                        f"market drift alone cannot produce", _rule_both)
        elif not _short_only.empty:
            _verdict = ui.badge("warn", f"{', '.join(_short_only['model'])} earn only on short calls, "
                                        f"which an ISA cannot act on", _rule_both)
        elif not _long_only.empty:
            # Count the sides exactly: "every model is long-only" is false the moment one of
            # them is losing on both, and the headline above would then disagree with this badge.
            _verdict = ui.badge("warn", f"{len(_long_only)} of {len(_fair)} models earn on long calls "
                                        f"only"
                                        + (f", and {len(_neither)} on neither side"
                                           if len(_neither) else "")
                                        + ": in a rising market that is what drift looks like",
                                _rule_both)
        else:
            _verdict = ui.badge("bad", f"None of the {len(_fair)} models with a fair sample is "
                                       f"positive on either side", _rule_both)
        sides = ui.section(
            "Net per trade, by direction",
            ui.figure(_fig, height=140 + 40 * len(_d)),
            verdict=_verdict,
            how_to_read=(
                "One row per model with two marks: a **circle for its long calls** and a **diamond "
                "for its short calls**, both in net bps per trade after costs. The dotted line is "
                "break-even. Baselines are left out, since they do not make calls.\n\n"
                "The gap between the two marks is the whole point. Marks close together, both right "
                "of the line, is a model with a two-sided claim. Marks far apart - one well right, "
                "one well left - is a model whose average is hiding that it only works one way, and "
                "the pooled figure on the leaderboard will be flattering it. Hover either mark for "
                "its trade count and hit rate; a side with fewer than 20 trades is excluded from "
                "every verdict on this page."),
            good=("Both marks right of the dotted line for the same model, each on a decent trade "
                  "count. That is the configuration no market trend can manufacture: the model made "
                  "money betting on falls *and* on rises, so its edge is about timing rather than "
                  "about having been pointed the right way during a rally."),
            bad=("Circles clustered right of the line and diamonds clustered left, across every "
                 "model. That pattern is the market, not the models: the window simply rose, long "
                 "calls were right by default, and nothing here is evidence of forecasting skill. "
                 "The other bad case is the mirror image - profit only on short calls - which may "
                 "be real but cannot be used in an ISA."),
            unclear=("Marks on both sides of the line but with trade counts in the tens, or one side "
                     "missing from a model entirely. Splitting an already small sample in two is the "
                     "most sample-hungry thing this repo does, so 'not yet' is the usual answer and "
                     "an honest one."),
            numbers=mo.md("\n".join(_lines)),
        )
    sides
    return


@app.cell
def _(mo, problem, split, ui):
    # The per-model reading, kept as prose: it is a list of statements about named models, which a
    # chart cannot say.
    if problem or split.empty:
        reading = mo.md("")
    else:
        _lines = []
        for _r in split.itertuples():
            if _r.long_n < 20 or _r.short_n < 20:
                continue
            if _r.long_bps > 0 >= _r.short_bps:
                _lines.append(f"- **{_r.model}** earns on long calls ({_r.long_bps:+.1f} bps) and "
                              f"loses on short calls ({_r.short_bps:+.1f} bps): treat it as "
                              f"long-only, and discount its pooled figure accordingly.")
            elif _r.short_bps > 0 >= _r.long_bps:
                _lines.append(f"- **{_r.model}** earns on short calls ({_r.short_bps:+.1f} bps) and "
                              f"loses on long calls ({_r.long_bps:+.1f} bps): a short-only edge, "
                              f"which cannot be used in an ISA.")
            elif _r.long_bps > 0 and _r.short_bps > 0:
                _lines.append(f"- **{_r.model}** earns on both sides ({_r.long_bps:+.1f} long, "
                              f"{_r.short_bps:+.1f} short): the strongest shape on this page.")
            else:
                _lines.append(f"- **{_r.model}** loses on both sides ({_r.long_bps:+.1f} long, "
                              f"{_r.short_bps:+.1f} short).")
        _excluded = sum(1 for _r in split.itertuples() if _r.long_n < 20 or _r.short_n < 20)
        _body = ("\n".join(_lines) if _lines else
                 "No model has 20 trades on both sides for this choice, so there is nothing fair to "
                 "say yet. Try all stocks, or a shorter hold, which issues more trades.")
        if _excluded and _lines:
            _body += (f"\n\n{_excluded} model(s) are left out for having fewer than 20 trades on one "
                      f"side.")
        reading = mo.accordion({"Model by model, in words": mo.md(_body)})
    reading
    return


@app.cell
def _(config, ui):
    ui.foot(
        f"""
        `data/stocks.db`, read-only: every daily forecast with a scored eval, joined to
        `forecast_evals` and split on `forecasts.direction`. No-trades are not in this page at all -
        a declined day has no direction to attribute - so the net figures here are per **placed**
        trade, which makes them larger than the per-forecast figures on the leaderboard.

        Baselines are excluded. Costs {config.COST_BPS:.0f} bps a trade. No window is applied: this is
        the full record at the chosen hold. There are deliberately no intervals here; see the note
        above on why.
        """,
        terms=("bps", "hit rate", "no-trade", "independent trades", "edge"),
        see_also=("models/leaderboard", "models/agreement", "results/headline"),
    )
    return


if __name__ == "__main__":
    app.run()
