"""Models: leaderboard of every model for a horizon, and how one model did per stock."""

import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, html

from stocks.collector import config
from stocks.dashboard import charts, components, queries

dash.register_page(__name__, path="/models", name="Models", order=3)


def layout(**_query):  # Dash passes the URL query string as keyword arguments; from_link reads it
    return html.Div(
        [
            html.Div([components.horizon_select("m-horizon"), components.model_select("m-model")],
                     className="d-flex flex-wrap align-items-center"),
            components.status_line("md-status"),
            html.Div(id="md-body"),
        ]
    )


def _hit(r) -> str:
    return (f"{components.pct(r['hit_rate'], 0)} ({components.pct(r['hit_lo'], 0)} to {components.pct(r['hit_hi'], 0)})"
            if r["hit_rate"] is not None else "n/a")


def _judge(few):
    return dbc.Badge("too few", color="warning") if few else dbc.Badge("ok", color="success")


def _card(r, first_key):
    """One leaderboard row on a phone: net per trade first, then what it rests on."""
    few = r["n_scored"] < config.MIN_SAMPLE
    return components.row_card(
        [html.Strong(r[first_key]),
         html.Span(components.money(r["mean_pnl"], 3) + " / trade",
                   className=f"fc-big {components.money_class(r['mean_pnl'])}".strip())],
        [html.Div(f"{r['n_scored']} scored · hit rate {_hit(r)}"),
         html.Div(f"Total {components.money(r['total_pnl'])} · always-long "
                  f"{components.money(r['mean_long'], 3)} / trade"),
         html.Div(f"No-trade {components.pct(r['no_trade_share'], 0)} · band cover "
                  f"{components.pct(r['coverage'], 0)}")],
        _judge(few))


def _table(rows, first_col, first_key):
    head = html.Thead(html.Tr([html.Th(h) for h in (
        first_col, "Scored", "Hit rate (95% range)", "Net P&L / trade", "Total net P&L",
        "Always-long / window", "No-trade", "Band cover", "Judge?")]))
    body = []
    for r in rows:
        few = r["n_scored"] < config.MIN_SAMPLE
        body.append(html.Tr([
            html.Td(r[first_key]), html.Td(str(r["n_scored"])), html.Td(_hit(r)),
            html.Td(components.money(r["mean_pnl"], 3)), html.Td(components.money(r["total_pnl"])),
            html.Td(components.money(r["mean_long"], 3)), html.Td(components.pct(r["no_trade_share"], 0)),
            html.Td(components.pct(r["coverage"], 0)), html.Td(_judge(few)),
        ], className="text-muted" if few else ""))
    return components.cards_or_table(
        [_card(r, first_key) for r in rows],
        dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True))


def _band_chart(rows):
    """How often the real price landed inside each model's band, against the 80% it aims for."""
    names = [r["model"] for r in rows]
    values = [100 * r["coverage"] for r in rows]
    hover = [f"<b>{r['model']}</b><br>{r['coverage']:.0%} of outcomes inside the band (aim 80%)<br>"
             f"pinball skill vs naive {r['skill']:+.1%} · ahead on {r['stocks_ahead']} of {r['stocks']} stocks<br>"
             f"{r['n']} forecasts" for r in rows]
    fig = go.Figure(go.Bar(
        x=values, y=names, orientation="h", marker_color=charts.UP,
        text=[f"{v:.0f}%" for v in values], textposition="outside", cliponaxis=False,
        hovertext=hover, hovertemplate="%{hovertext}<extra></extra>"))
    fig.add_vline(x=80, line_dash="dot", line_color=charts.REFERENCE, annotation_text="aim 80%",
                  annotation_position="top")
    fig.update_yaxes(autorange="reversed")
    fig = components.style(fig, 110 + 38 * len(rows), "")
    fig.update_layout(xaxis_title="outcomes inside the band (%)", hovermode="closest",
                      margin=dict(l=10, r=10, t=24, b=44))
    fig.update_xaxes(range=[0, max(100, max(values) * 1.15)])
    return components.chart(fig, "How often the real price landed inside each model's band, against the 80% "
                            "it aims for: " + "; ".join(f"{n} {v:.0f}%" for n, v in zip(names, values)) + ".")


def _band_card(r):
    return components.row_card(
        [html.Strong(r["model"]), html.Span(f"{r['coverage']:.0%} in the band", className="fc-big")],
        [html.Div(f"Pinball skill vs naive {r['skill']:+.1%}"),
         html.Div(f"Ahead on {r['stocks_ahead']} of {r['stocks']} stocks"),
         html.Div(f"{r['n']} forecasts")])


def _band_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in ("Model", "Forecasts", "In the band (aim 80%)", "Pinball skill vs naive",
                                                    "Stocks ahead")]))
    body = [html.Tr([html.Td(r["model"]), html.Td(r["n"]), html.Td(f"{r['coverage']:.0%}"),
                     html.Td(f"{r['skill']:+.1%}"), html.Td(f"{r['stocks_ahead']} of {r['stocks']}")]) for r in rows]
    return components.cards_or_table(
        [_band_card(r) for r in rows],
        dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True))


def _pct(v):
    return "n/a" if v is None else f"{v:+.1%}"


def _p(v):
    return "" if v is None else f"{v:.3f}"


def _skill_chart(rows):
    """Every stock against every model in one grid: blue is closer to the truth than naive, red is worse.
    A star marks the pairs where the lead over naive and over drift is unlikely to be luck."""
    models_ = sorted({r["model"] for r in rows})
    stocks = sorted({r["ticker"] for r in rows})
    by_pair = {(r["ticker"], r["model"]): r for r in rows}
    z, text, hover = [], [], []
    for t in stocks:
        z.append([None if (r := by_pair.get((t, m))) is None or r["skill"] is None else 100 * r["skill"]
                  for m in models_])
        text.append([("" if (r := by_pair.get((t, m))) is None or r["skill"] is None
                      else f"{100 * r['skill']:+.1f}" + ("*" if r["real"] else "")) for m in models_])
        hover.append([("" if (r := by_pair.get((t, m))) is None else
                       f"<b>{t} · {m}</b><br>vs naive {_pct(r['skill'])} (p {_p(r['p']) or 'n/a'})<br>"
                       f"vs drift {_pct(r['skill_drift'])} (p {_p(r['p_drift']) or 'n/a'})<br>"
                       f"vs seasonal {_pct(r['skill_seas'])} · {r['n_err']} forecasts<br>"
                       + ("counts as real skill" if r["real"] else "not clear of luck")) for m in models_])
    biggest = max((abs(v) for row in z for v in row if v is not None), default=1.0)
    fig = go.Figure(go.Heatmap(
        z=z, x=models_, y=stocks, text=text, texttemplate="%{text}", customdata=hover,
        hovertemplate="%{customdata}<extra></extra>", colorscale=charts.DIVERGING,
        zmid=0, zmin=-biggest, zmax=biggest, showscale=False, xgap=2, ygap=2,
        textfont=dict(color=charts.INK, size=11)))
    fig = components.style(fig, 120 + 34 * len(stocks), "")
    fig.update_layout(margin=dict(l=10, r=10, t=10, b=10), hovermode="closest")
    fig.update_xaxes(side="top", nticks=len(models_) + 1, tickangle=0)
    fig.update_yaxes(autorange="reversed")
    best = max(rows, key=lambda r: r["skill"] if r["skill"] is not None else -9)
    return components.chart(fig, f"Skill against naive for every stock and model, as a percentage. The best "
                            f"is {best['ticker']} with {best['model']} at {_pct(best['skill'])}. "
                            f"{sum(1 for r in rows if r['real'])} of {len(rows)} pairs count as real skill.")


def _skill_card(r):
    return components.row_card(
        [html.Span([html.Strong(r["ticker"]), html.Span(f" {r['model']}", className="text-muted ms-1")]),
         dbc.Badge("real" if r["real"] else "not proven", color="success" if r["real"] else "secondary")],
        [html.Div(f"vs naive {_pct(r['skill'])}" + (f" (p {_p(r['p'])})" if r["p"] is not None else "")),
         html.Div(f"vs drift {_pct(r['skill_drift'])}"
                  + (f" (p {_p(r['p_drift'])})" if r["p_drift"] is not None else "")),
         html.Div(f"vs seasonal {_pct(r['skill_seas'])}"),
         html.Div(f"{r['n_err']} forecasts")])


def _skill_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in ("Stock", "Model", "Forecasts", "vs naive", "p", "vs drift", "p", "vs seasonal", "Real?")]))
    body = [html.Tr([html.Td(r["ticker"]), html.Td(r["model"]), html.Td(r["n_err"]),
                     html.Td(_pct(r["skill"])), html.Td(_p(r["p"])), html.Td(_pct(r["skill_drift"])),
                     html.Td(_p(r["p_drift"])), html.Td(_pct(r["skill_seas"])),
                     html.Td("yes" if r["real"] else "no")], className="" if r["real"] else "text-muted")
            for r in rows]
    return components.cards_or_table(
        [_skill_card(r) for r in rows],
        dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True))


def _assigned_card(r):
    if not r["model"]:
        return components.row_card(
            [html.Strong(r["ticker"]), html.Span("none yet", className="text-muted")],
            [html.Div("No model has earned this stock; it uses the overall winner.")])
    return components.row_card(
        [html.Strong(r["ticker"]), html.Span(r["model"], className="fc-big")],
        [html.Div(f"{components.pct(r['mean_pnl'], 2)} net per trade over {r['n_trades']} trades"),
         html.Div(f"Holding the title since {(r['since'] or '')[:10]}")])


def _assigned_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in ("Stock", "Assigned model", "Since", "Trades", "Net per trade")]))
    body = [html.Tr([html.Td(r["ticker"]),
                     html.Td(r["model"] or html.Span("none yet (uses the overall winner)", className="text-muted")),
                     html.Td((r["since"] or "")[:10]), html.Td(r["n_trades"] if r["model"] else ""),
                     html.Td(components.pct(r["mean_pnl"], 2) if r["model"] else "")]) for r in rows]
    return components.cards_or_table(
        [_assigned_card(r) for r in rows],
        dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True))


@dash.callback(Output("md-body", "children"), Output("md-status", "children"),
               Input("m-horizon", "value"), Input("m-model", "value"), Input("latest", "data"))
def body(horizon, model, _marker):
    """The page body, and the one sentence for the hidden status line (who is winning)."""
    if not horizon:
        return components.empty("No forecasts in the database yet."), ""
    board = queries.leaderboard(horizon)
    if not board:
        return components.empty("Forecasts exist but none are scored yet."), ""
    per = queries.per_symbol_table(model, horizon) if model else []
    skill = queries.skill_table(horizon)
    bands = queries.band_table(horizon)
    champ = queries.champion(horizon)
    best = champ["model"] if champ else None
    if champ:
        row = champ["row"]
        callout = components.note(
            [html.H5(f"Winner for {queries.horizon_label(horizon)}: {best}", className="alert-heading mb-1"),
             html.Div(f"Over the last {champ['days']} days: {components.money(row['mean_pnl'], 3)} net per trade over "
                      f"{row['n_trades']} trades (hit rate {components.pct(row['hit_rate'], 0)}), against "
                      f"{components.money(row['mean_long'], 3)} for always-long. This is the model Suggestions, Decide "
                      "and What if use when their Model box says Winner (auto). It is re-worked from the latest "
                      "scored forecasts every time, so it can change."
                      + (f" The lead over {champ['runner_up']} is narrow." if champ["narrow"] else ""))],
            "success")
        status = f"Winner for {queries.horizon_label(horizon)}: {best}."
    else:
        callout = components.note(
            f"No winner yet for {queries.horizon_label(horizon)}. To win, a model needs at least {config.MIN_SAMPLE} "
            f"scored trades in the last {config.CHAMPION_WINDOW_DAYS} days, a positive average after costs, and to beat "
            "both always-long and naive. Until one does, Suggestions shows nothing. The table below covers all stored "
            "history and is still mostly noise.", "warning")
        status = f"No winner yet for {queries.horizon_label(horizon)}."
    names = [r["model"] for r in board]
    vals = [r["mean_pnl"] or 0 for r in board]
    fig = go.Figure(go.Bar(
        x=vals, y=names, orientation="h",
        marker_color=[charts.UP if n == best else charts.REFERENCE for n in names],
        hovertemplate="%{y}: £%{x:+.4f} per trade<extra></extra>"))
    longs = [r["mean_long"] for r in board if r["mean_long"] is not None]
    if longs:
        fig.add_vline(x=sum(longs) / len(longs), line_dash="dot", line_color=charts.REFERENCE,
                      annotation_text="always long", annotation_position="top")
    fig.update_yaxes(autorange="reversed")
    fig = components.style(fig, 90 + 40 * len(names), "")
    fig.update_layout(hovermode="closest", xaxis_title="net P&L per trade (£)", yaxis_title="")
    return html.Div([
        callout,
        html.H5(f"Leaderboard, {queries.horizon_label(horizon)}, all stocks, all stored history"),
        components.chart(fig, "Net profit or loss per trade for each model, all stocks: "
                         + "; ".join(f"{n} {components.money(v, 4)}" for n, v in zip(names, vals))
                         + (f". The winner is {best}." if best else ".")),
        components.info(
            "Every model on the same forecast windows, best net P&L per trade first, over all stored history (the winner above is chosen from the recent window only). Rows with fewer than "
            f"{config.MIN_SAMPLE} scored forecasts are greyed and marked too few: a top rank there is usually luck. "
            "Trying many models and stocks guarantees some look good by chance, so treat the best row as a "
            "candidate to re-test on new forecasts, not a result. " + components.OVERLAP_NOTE, "How to read this"),
        components.collapsed(_table(board, "Model", "model")),
        html.H5(f"{model} by stock, all stored history", className="mt-4") if per else None,
        _table(per, "Stock", "symbol") if per else None,
        html.H5(f"Assigned model per stock, {queries.horizon_label(horizon)}, "
                f"last {config.CHAMPION_STOCK_WINDOW_DAYS} days", className="mt-4"),
        components.info(
            "Each stock gets its own best model: over the last "
            f"{config.CHAMPION_STOCK_WINDOW_DAYS} days its forecasts must be closer than naive's and than a constant-drift forecast (Diebold-Mariano "
            f"p<={config.CHAMPION_SKILL_P:g}) and than seasonal_naive's, and it must then pass the profit gate: at least "
            f"{config.CHAMPION_STOCK_MIN_SAMPLE} scored trades, a positive average after costs, and a lead over "
            "always-long and naive on that stock. Models are ranked by how much closer they are. It keeps the title "
            f"unless a challenger beats it by {config.CHAMPION_MARGIN:.0%}. The ranking is redone after every forecaster "
            "run and every change is logged. A stock with no assigned model gets naive's hold.",
            "How models are assigned"),
        _assigned_table(queries.champion_table(horizon)),
        html.H5(f"Skill against naive, {queries.horizon_label(horizon)}, "
                f"last {config.CHAMPION_STOCK_WINDOW_DAYS} days", className="mt-4"),
        components.info(
            "How much closer each model's forecast was to the real return than three simple yardsticks, over the last "
            f"{config.CHAMPION_STOCK_WINDOW_DAYS} days: naive (no change), drift (the last 60 sessions' average pace "
            "carried forward, which a model that just leans long in a rising market cannot beat) and seasonal_naive. "
            "Skill of +5% means 5% less average error. p is a Diebold-Mariano test that the lead is not luck; "
            f"below {config.CHAMPION_SKILL_P:g} against naive and drift counts as real. Rows are ordered by the "
            "weakest of the three skills, and a star in the grid marks the pairs that count as real. "
            "Most should not: daily stock moves are close to "
            "random, and with many models and stocks a few look good by chance. " + components.OVERLAP_NOTE,
            "How to read this"),
        html.Div([_skill_chart(skill), components.collapsed(_skill_table(skill))]) if skill
        else components.empty("No scored forecasts in the window yet."),
        html.H5(f"Band quality, {queries.horizon_label(horizon)}, "
                f"last {config.CHAMPION_STOCK_WINDOW_DAYS} days", className="mt-4"),
        components.info(
            "Each forecast comes with a band (q10 to q90) that should hold about 80% of the real outcomes. Pinball "
            "skill scores the whole forecast (q10, median and q90) against naive's band on the same stock and day: "
            "above 0 is better than naive. Stocks ahead counts the stocks where that skill is positive. All stocks "
            f"together, over the last {config.CHAMPION_STOCK_WINDOW_DAYS} days.", "How to read this"),
        html.Div([_band_chart(bands), components.collapsed(_band_table(bands))]) if bands
        else components.empty("No scored forecasts with a band in the window yet."),
    ]), status
