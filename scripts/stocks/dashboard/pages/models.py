"""Models: leaderboard of every model for a horizon, and how one model did per stock."""

import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, html

from stocks.collector import config
from stocks.dashboard import components, queries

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


def _table(rows, first_col, first_key):
    head = html.Thead(html.Tr([html.Th(h) for h in (
        first_col, "Scored", "Hit rate (95% range)", "Net P&L / trade", "Total net P&L",
        "Always-long / window", "No-trade", "Band cover", "Judge?")]))
    body = []
    for r in rows:
        few = r["n_scored"] < config.MIN_SAMPLE
        hit = (f"{components.pct(r['hit_rate'], 0)} ({components.pct(r['hit_lo'], 0)} to {components.pct(r['hit_hi'], 0)})"
               if r["hit_rate"] is not None else "n/a")
        body.append(html.Tr([
            html.Td(r[first_key]), html.Td(str(r["n_scored"])), html.Td(hit),
            html.Td(components.money(r["mean_pnl"], 3)), html.Td(components.money(r["total_pnl"])),
            html.Td(components.money(r["mean_long"], 3)), html.Td(components.pct(r["no_trade_share"], 0)),
            html.Td(components.pct(r["coverage"], 0)),
            html.Td(dbc.Badge("too few", color="warning") if few else dbc.Badge("ok", color="success")),
        ], className="text-muted" if few else ""))
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True)


def _band_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in ("Model", "Forecasts", "In the band (aim 80%)", "Pinball skill vs naive",
                                                    "Stocks ahead")]))
    body = [html.Tr([html.Td(r["model"]), html.Td(r["n"]), html.Td(f"{r['coverage']:.0%}"),
                     html.Td(f"{r['skill']:+.1%}"), html.Td(f"{r['stocks_ahead']} of {r['stocks']}")]) for r in rows]
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True)


def _pct(v):
    return "n/a" if v is None else f"{v:+.1%}"


def _p(v):
    return "" if v is None else f"{v:.3f}"


def _skill_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in ("Stock", "Model", "Forecasts", "vs naive", "p", "vs drift", "p", "vs seasonal", "Real?")]))
    body = [html.Tr([html.Td(r["ticker"]), html.Td(r["model"]), html.Td(r["n_err"]),
                     html.Td(_pct(r["skill"])), html.Td(_p(r["p"])), html.Td(_pct(r["skill_drift"])),
                     html.Td(_p(r["p_drift"])), html.Td(_pct(r["skill_seas"])),
                     html.Td("yes" if r["real"] else "no")], className="" if r["real"] else "text-muted")
            for r in rows]
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True)


def _assigned_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in ("Stock", "Assigned model", "Since", "Trades", "Net per trade")]))
    body = [html.Tr([html.Td(r["ticker"]),
                     html.Td(r["model"] or html.Span("none yet (uses the overall winner)", className="text-muted")),
                     html.Td((r["since"] or "")[:10]), html.Td(r["n_trades"] if r["model"] else ""),
                     html.Td(components.pct(r["mean_pnl"], 2) if r["model"] else "")]) for r in rows]
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True)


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
        marker_color=["#2e7d32" if n == best else "#90a4ae" for n in names],
        hovertemplate="%{y}: £%{x:+.4f} per trade<extra></extra>"))
    longs = [r["mean_long"] for r in board if r["mean_long"] is not None]
    if longs:
        fig.add_vline(x=sum(longs) / len(longs), line_dash="dot", annotation_text="always long",
                      annotation_position="top")
    fig.update_yaxes(autorange="reversed")
    fig = components.style(fig, 90 + 40 * len(names), "")
    fig.update_layout(hovermode="closest", xaxis_title="net P&L per trade (£)", yaxis_title="")
    return html.Div([
        callout,
        html.H5(f"Leaderboard, {queries.horizon_label(horizon)}, all stocks"),
        components.chart(fig, "Net profit or loss per trade for each model, all stocks: "
                         + "; ".join(f"{n} {components.money(v, 4)}" for n, v in zip(names, vals))
                         + (f". The winner is {best}." if best else ".")),
        components.info(
            "Every model on the same forecast windows, best net P&L per trade first, over all stored history (the winner above is chosen from the recent window only). Rows with fewer than "
            f"{config.MIN_SAMPLE} scored forecasts are greyed and marked too few: a top rank there is usually luck. "
            "Trying many models and stocks guarantees some look good by chance, so treat the best row as a "
            "candidate to re-test on new forecasts, not a result. " + components.OVERLAP_NOTE, "How to read this"),
        _table(board, "Model", "model"),
        html.H5(f"{model} by stock", className="mt-4") if per else None,
        _table(per, "Stock", "symbol") if per else None,
        html.H5(f"Assigned model per stock, {queries.horizon_label(horizon)}", className="mt-4"),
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
        html.H5(f"Skill against naive, {queries.horizon_label(horizon)}", className="mt-4"),
        components.info(
            "How much closer each model's forecast was to the real return than three simple yardsticks, over the last "
            f"{config.CHAMPION_STOCK_WINDOW_DAYS} days: naive (no change), drift (the last 60 sessions' average pace "
            "carried forward, which a model that just leans long in a rising market cannot beat) and seasonal_naive. "
            "Skill of +5% means 5% less average error. p is a Diebold-Mariano test that the lead is not luck; "
            f"below {config.CHAMPION_SKILL_P:g} against naive and drift counts as real. Rows are ordered by the "
            "weakest of the three skills. Most rows should be grey: daily stock moves are close to "
            "random, and with many models and stocks a few look good by chance. " + components.OVERLAP_NOTE,
            "How to read this"),
        _skill_table(skill) if skill else components.empty("No scored forecasts in the window yet."),
        html.H5(f"Band quality, {queries.horizon_label(horizon)}", className="mt-4"),
        components.info(
            "Each forecast comes with a band (q10 to q90) that should hold about 80% of the real outcomes. Pinball "
            "skill scores the whole forecast (q10, median and q90) against naive's band on the same stock and day: "
            "above 0 is better than naive. Stocks ahead counts the stocks where that skill is positive. All stocks "
            f"together, over the last {config.CHAMPION_STOCK_WINDOW_DAYS} days.", "How to read this"),
        _band_table(bands) if bands else components.empty("No scored forecasts with a band in the window yet."),
    ]), status
