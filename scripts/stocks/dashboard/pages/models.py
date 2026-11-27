"""Models: leaderboard of every model for a horizon, and how one model did per stock."""

import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, dcc, html

from stocks.collector import config
from stocks.dashboard import components, queries

dash.register_page(__name__, path="/models", name="Models", order=2)


def layout():
    return html.Div(
        [
            html.Div([components.horizon_select("m-horizon"), components.model_select("m-model")],
                     className="d-flex flex-wrap align-items-center"),
            html.Div(id="md-body"),
        ]
    )


def _table(rows, first_col, first_key, flag=True):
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


@dash.callback(Output("md-body", "children"), Input("m-horizon", "value"), Input("m-model", "value"),
               Input("latest", "data"))
def body(horizon, model, _marker):
    if not horizon:
        return components.empty("No forecasts in the database yet.")
    board = queries.leaderboard(horizon)
    if not board:
        return components.empty("Forecasts exist but none are scored yet.")
    per = queries.per_symbol_table(model, horizon) if model else []
    best = queries.best_model(horizon)
    if best:
        row = next(r for r in board if r["model"] == best)
        callout = dbc.Alert(
            [html.H5(f"Best so far: {best}", className="alert-heading mb-1"),
             html.Div(f"{components.money(row['mean_pnl'], 3)} net per trade over {row['n_trades']} trades "
                      f"(hit rate {components.pct(row['hit_rate'], 0)}), against {components.money(row['mean_long'], 3)} "
                      "for always-long. Highest of the models with enough forecasts to judge; still a candidate "
                      "to re-test on new forecasts, not a result.")], color="success")
    else:
        callout = dbc.Alert(
            f"No model has {config.MIN_SAMPLE} scored trades yet, so none can be called best. "
            "The table is ordered by net P&L per trade but every row is still noise.", color="warning")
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
        dcc.Graph(figure=fig, config={"displayModeBar": False}),
        components.info(
            "Every model on the same forecast windows, best net P&L per trade first. Rows with fewer than "
            f"{config.MIN_SAMPLE} scored forecasts are greyed and marked too few: a top rank there is usually luck. "
            "Trying many models and stocks guarantees some look good by chance, so treat the best row as a "
            "candidate to re-test on new forecasts, not a result. " + components.OVERLAP_NOTE, "How to read this"),
        _table(board, "Model", "model"),
        html.H5(f"{model} by stock", className="mt-4") if per else None,
        _table(per, "Stock", "symbol") if per else None,
    ])
