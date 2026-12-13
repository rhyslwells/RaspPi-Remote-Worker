# How to run this notebook (from the repo root; needs the notebooks and stocks extras):
#
#   Edit it:   uv run --extra notebooks --extra stocks marimo edit scripts/marimo/models/agreement.py
#   Run it:    uv run --extra notebooks --extra stocks marimo run scripts/marimo/models/agreement.py
#
# Reads data/stocks.db read-only (STOCKS_DB overrides the path): scored daily forecasts, compared
# model against model on the same stock and day. Baselines excluded. Writes nothing.
#
# Built on the app-mode spine: scripts/utils/notebook_ui.py, house style in docs/notebooks.md.

import marimo

__generated_with = "0.26.0"
app = marimo.App(
    width="medium",
    app_title="Do the models agree",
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
    # Stocks: do the models agree, and does it matter

    On each stock and day every model makes a call - long, short or no trade. This page asks three
    things of those calls: how often two models say the same thing, whether a day when most of them
    agree is a better day to trade, and whether a simple vote of all of them beats the best single
    model. The uncomfortable possibility it is built to expose: several models that always agree are
    really one model wearing different names. Read only.
    """)
    return


@app.cell
def _(BASELINES, config, db, pd, q):
    problem = None
    calls = pd.DataFrame()
    if not q.database_available():
        problem = f"No stock data yet: {config.DB_PATH.name} does not exist."
    else:
        _conn = db.connect_ro()
        try:
            calls = pd.DataFrame([dict(r) for r in _conn.execute(
                "SELECT f.symbol, f.model, f.horizon_bars AS h, f.issued_at AS day, f.direction, "
                "e.actual_return, e.cost_bps "
                "FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id "
                "WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade') "
                "AND e.actual_return IS NOT NULL")])
        finally:
            _conn.close()
        if not calls.empty:
            calls = calls[~calls["model"].isin(BASELINES)]
        if calls.empty:
            problem = "No scored forecasts from real models yet. Run a backtest first."
    return calls, problem


@app.cell
def _(calls, mo, problem, q):
    if problem:
        hold = None
        pick = mo.callout(mo.md(problem), kind="warn")
    else:
        _hs = sorted(calls["h"].unique())
        hold = mo.ui.dropdown({q.horizon_label(f"1d:{h}"): int(h) for h in _hs},
                              value=q.horizon_label(f"1d:{_hs[0]}"), label="Hold")
        pick = hold
    pick
    return (hold,)


@app.cell
def _(calls, hold, np, pd, problem):
    # Pairwise agreement: share of stock-days on which two models made the same call.
    wide = pd.DataFrame()
    agree_m = np.zeros((0, 0))
    if not problem:
        _d = calls[calls["h"] == hold.value]
        wide = _d.pivot_table(index=["symbol", "day"], columns="model", values="direction",
                              aggfunc="first")
        # Models with only a few forecasts (AutoGluon is fitted on fewer days) would force almost
        # every stock-day to be dropped, so only models with at least half the most-covered
        # model's rows stay.
        wide = wide[[c for c in wide.columns
                     if wide[c].notna().sum() >= 0.5 * wide.notna().sum().max()]].dropna()
        _names = list(wide.columns)
        agree_m = np.array([[float((wide[a] == wide[b]).mean()) for b in _names] for a in _names])
    return agree_m, wide


@app.cell
def _(agree_m, mo, np, problem, ui, wide):
    # The page's own question: are these really different models?
    if problem or wide.empty or agree_m.size == 0:
        answer = mo.md("")
    else:
        _rule = "no pair of models agreeing on more than 90% of stock-days"
        _n = agree_m.shape[0]
        _off = agree_m[~np.eye(_n, dtype=bool)] if _n > 1 else np.array([])
        _names = list(wide.columns)
        _twins = [(_names[_i], _names[_j], agree_m[_i, _j])
                  for _i in range(_n) for _j in range(_i + 1, _n) if agree_m[_i, _j] > 0.9]
        if _n < 2:
            answer = ui.answer("unknown", "Only one model has enough coverage at this hold, so there "
                                          "is nothing to compare", _rule)
        elif _twins:
            _worst = max(_twins, key=lambda t: t[2])
            answer = ui.answer("bad", f"{len(_twins)} pair(s) agree on more than 90% of days - "
                                      f"{_worst[0]} and {_worst[1]} on {_worst[2]:.0%} - so the "
                                      f"field has fewer real opinions than it has models", _rule)
        else:
            answer = ui.answer("good", f"No pair agrees on more than 90% of days (the closest is "
                                       f"{_off.max():.0%}), so the {_n} models are genuinely seeing "
                                       f"different things", _rule)
    answer
    return


@app.cell
def _(config, ui):
    ui.about(
        f"""
        **The question.** Are these different models, and is their agreement worth anything?

        **The decision it informs.** Whether a vote across models deserves to exist as a suggestion
        rule, and whether "the models agree today" should raise or lower confidence in a suggestion.

        **Why near-identical models matter.** Models built on the same features and fitted on the same
        history tend to make the same call. Averaging five of those is not diversification: it is one
        opinion with a smaller standard error, which *feels* more reliable while being exactly as
        wrong. Agreement above about 90% on a pair is the warning sign, and it also means the
        leaderboard is ranking near-copies against each other.

        **What a useful level of agreement looks like.** Somewhere near the base rate - about 0.4 to
        0.5 for a three-way choice of long, short or no trade. Models that disagree often are seeing
        different things, and a vote between them can be worth more than any one of them.

        **The honest trap in the second chart.** Bucketing days by how much the models agreed and then
        measuring profit is a test with a built-in bias: the high-agreement bucket is usually the
        smallest, so it has the widest natural swings, and picking it out *because* it looks best is
        how a rule gets fitted to noise. The day counts are shown on the markers for exactly this
        reason. A pattern worth acting on has to rise steadily across the buckets, not spike in one.

        **The limit to keep in mind.** All stocks and all real models are pooled, and net here is
        after the {config.COST_BPS:.0f} bps cost but carries no interval. Treat this page as a
        structural check on the field of models, not as a measurement of a trading rule.
        """
    )
    return


@app.cell
def _(agree_m, go, mo, np, problem, ui, wide):
    # A heat map is already the right form for a pairwise matrix; it keeps its figure and gains
    # the spine, the guard and a computed verdict.
    if problem or wide.empty:
        pairs = mo.md("")
    elif agree_m.shape[0] < 2:
        pairs = ui.scatter_guard(agree_m.shape[0], "models with enough coverage at this hold")
    else:
        _names = list(wide.columns)
        _n = len(_names)
        _fig = go.Figure(go.Heatmap(
            z=agree_m, x=_names, y=_names, zmin=0, zmax=1,
            colorscale=[(0.0, "rgba(128,128,128,0.15)"), (1.0, ui.PALETTE[0])],
            text=np.round(agree_m, 2), texttemplate="%{text}", textfont={"size": 11},
            colorbar={"title": "share", "thickness": 12},
            hovertemplate="<b>%{y}</b> and <b>%{x}</b><br>same call on %{z:.0%} of "
                          "stock-days<extra></extra>"))
        _fig.update_layout(yaxis={"autorange": "reversed"})
        _twins = [(_names[_i], _names[_j], agree_m[_i, _j])
                  for _i in range(_n) for _j in range(_i + 1, _n) if agree_m[_i, _j] > 0.9]
        _off = agree_m[~np.eye(_n, dtype=bool)]
        if _twins:
            _verdict = ui.badge("bad", f"{len(_twins)} pair(s) above 90%: "
                                       + "; ".join(f"{a} and {b} on {v:.0%}" for a, b, v in _twins),
                                "no pair above 90%")
        else:
            _verdict = ui.badge("good", f"The closest pair agrees on {_off.max():.0%} of days, under "
                                        f"the 90% that would mean duplicate models", "no pair above 90%")
        pairs = ui.section(
            f"How often two models make the same call ({len(wide)} stock-days, {_n} models)",
            ui.figure(_fig, height=120 + 38 * _n, legend=False),
            verdict=_verdict,
            how_to_read=(
                "Each cell is the share of stock-days on which those two models made the same call. "
                "The diagonal is always 1.00 - a model agrees with itself - so read the "
                "**off-diagonal** cells only. Darker is more agreement.\n\n"
                "Around 0.4 to 0.5 is roughly what two independent models would score by chance on a "
                "three-way choice, so that is the healthy middle, not a failure. A cell near 1.00 "
                "means those two models are interchangeable, and the field has fewer real opinions "
                "than it appears to."),
            good=("A mid-tone grid with no near-black cells off the diagonal. The models disagree "
                  "often enough to be independent sources, which is the precondition for a vote "
                  "between them being worth more than any one of them - and it means the "
                  "leaderboard is comparing genuinely different approaches."),
            bad=("A dark block of cells off the diagonal. Those models are one model under several "
                 "names: averaging them narrows the spread without adding information, and their "
                 "agreement on any given day is not corroboration. If a block like that appears, "
                 "the honest response is to drop all but one of them rather than to trust their "
                 "consensus."),
            unclear=("Very pale cells everywhere, or a low stock-day count in the heading. Agreement "
                     "near zero usually means the models are mostly declining to trade on different "
                     "days rather than genuinely contradicting each other, which this chart cannot "
                     "tell apart from real disagreement."),
        )
    pairs
    return


@app.cell
def _(calls, go, hold, mo, np, pd, problem, ui, wide):
    # Conversion: the bucketed bar chart becomes a line with the day count as marker size, because
    # the question is whether net RISES with agreement, and how much evidence sits under each point.
    if problem or wide.empty:
        consensus = mo.md("")
    else:
        _votes = pd.DataFrame({
            "long": (wide == "long").sum(axis=1), "short": (wide == "short").sum(axis=1),
        })
        _n = wide.shape[1]
        _out = (calls[calls["h"] == hold.value].drop_duplicates(["symbol", "day"])
                .set_index(["symbol", "day"]))
        _votes = _votes.join(_out[["actual_return", "cost_bps"]])
        _votes["side"] = np.where(_votes["long"] > _votes["short"], 1,
                                  np.where(_votes["short"] > _votes["long"], -1, 0))
        _votes["agree"] = _votes[["long", "short"]].max(axis=1) / _n
        _t = _votes[_votes["side"] != 0].copy()
        _t["net_bps"] = _t["side"] * _t["actual_return"] * 1e4 - _t["cost_bps"]
        _t["bucket"] = pd.cut(_t["agree"], [0, 0.5, 0.7, 0.9, 1.0],
                              labels=["up to 50%", "50-70%", "70-90%", "90-100%"])
        _g = _t.groupby("bucket", observed=True).agg(days=("net_bps", "size"),
                                                     net=("net_bps", "mean"))
        if _g.empty:
            consensus = ui.missing("No days have a clear majority call at this hold.")
        else:
            _labels = [str(i) for i in _g.index]
            # Marker area carries the day count, so a point standing on 9 days cannot be mistaken
            # for one standing on 900. sqrt keeps area, not radius, proportional to the count.
            _sizes = 10 + 26 * np.sqrt(_g["days"] / _g["days"].max())
            _fig = go.Figure(go.Scatter(
                x=_labels, y=_g["net"], mode="lines+markers", showlegend=False,
                line=dict(color=ui.PALETTE[0], width=2),
                marker=dict(size=_sizes, color=ui.PALETTE[0], line=dict(width=0)),
                customdata=_g["days"],
                hovertemplate=("agreement %{x}<br>%{y:+.1f} bps a trade"
                               "<br>over %{customdata:.0f} days<extra></extra>")))
            _fig.add_hline(y=0, line_color=ui.BASELINE, line_dash="dot")
            _vote = float(_t["net_bps"].mean())
            _fig.add_hline(y=_vote, line_color=ui.BASELINE,
                           annotation_text="the vote overall", annotation_position="top left")
            _fig.update_layout(xaxis_title="share of models agreeing with the majority",
                               yaxis_title="net per trade, bps after costs")
            # Does net rise monotonically with agreement? That is the only shape worth acting on.
            _nets = list(_g["net"])
            _rising = all(_nets[_i] <= _nets[_i + 1] for _i in range(len(_nets) - 1))
            _thin = int((_g["days"] < 20).sum())
            if len(_nets) < 3:
                _verdict = ui.badge("unknown", f"Only {len(_nets)} agreement band(s) have days in "
                                               f"them, too few to see a trend",
                                    "net rising across at least three bands")
            elif _rising and _nets[-1] > 0:
                _verdict = ui.badge("good", f"Net rises with agreement across all {len(_nets)} bands, "
                                            f"ending at {_nets[-1]:+.1f} bps",
                                    "net rising across every band")
            elif _thin:
                _verdict = ui.badge("warn", f"No steady rise, and {_thin} of {len(_nets)} bands rest "
                                            f"on fewer than 20 days: agreement is not a usable signal "
                                            f"here", "net rising across every band, 20+ days a band")
            else:
                _verdict = ui.badge("warn", "Net does not rise steadily with agreement, so a day when "
                                            "the models agree is not a better day to trade",
                                    "net rising across every band")
            consensus = ui.section(
                "Is a day with strong agreement a better day?",
                ui.figure(_fig, height=360, legend=False),
                verdict=_verdict,
                how_to_read=(
                    "Days are bucketed by how large the majority was, weakest on the left. The line "
                    "is net per trade for a majority vote of all "
                    f"{_n} models; the dotted line is break-even and the solid one is what the vote "
                    "returned overall.\n\n"
                    "**Marker size is the number of days in the bucket** - area, not radius, so it is "
                    "honest about the ratio. That is the most important thing on the chart: the "
                    "high-agreement bucket is usually the smallest, and a big number standing on a "
                    "tiny marker is noise wearing a result. Look for a line that climbs left to "
                    "right on markers of comparable size."),
                good=("A line climbing steadily from left to right, with the right-hand markers no "
                      "smaller than the rest and the end above break-even. That would mean consensus "
                      "genuinely carries information, and a sensible rule follows: trade when the "
                      "models agree, stand aside when they do not."),
                bad=("A flat or falling line, or - more insidiously - a line that is flat across the "
                     "three well-populated buckets and then leaps up on a tiny final marker. The "
                     "first says agreement is worthless; the second is how a rule gets fitted to a "
                     "handful of lucky days, and it is the single easiest mistake to make on this "
                     "whole page."),
                unclear=("Markers of wildly different sizes, or fewer than three buckets with days "
                         "in them. There is no trend to read from two points, and comparing a "
                         "900-day bucket with a 9-day one is not a comparison at all."),
                numbers=mo.md("\n".join(
                    ["| Agreement | Days | Net per trade (bps) |", "|---|---|---|"]
                    + [f"| {i} | {int(r.days)} | {r.net:+.1f} |" for i, r in _g.iterrows()]
                    + ["", f"The majority vote of all {_n} models averages **{_vote:+.1f} bps** per "
                           f"trade over {len(_t)} days. The best single model is on the *leaderboard* "
                           f"page: if the vote does not beat it, the vote is not worth running."])),
            )
    consensus
    return


@app.cell
def _(config, ui):
    ui.foot(
        f"""
        `data/stocks.db`, read-only: daily forecasts with a scored or no-trade eval and a known
        actual return, joined to `forecast_evals`, with the baselines removed. A model is included at a
        hold only if it has at least half as many forecasts as the best-covered model, and then the
        stock-days are reduced to those every included model called - otherwise one thinly covered
        model would empty the comparison.

        Costs {config.COST_BPS:.0f} bps a trade. The vote is an unweighted majority of the included
        models' calls, with ties counted as no trade. No window is applied; no intervals are shown.
        """,
        terms=("no-trade", "bps", "independent trades", "edge", "hit rate"),
        see_also=("models/leaderboard", "forecasts/price_forecasts", "models/long_short"),
    )
    return


if __name__ == "__main__":
    app.run()
