"""Models: leaderboard of every model for a horizon, and how one model did per stock."""

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, html

from stocks.collector import config
from stocks.dashboard import components, queries

dash.register_page(__name__, path="/models", name="Models", order=1)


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
    return html.Div([
        html.H5(f"Leaderboard, {queries.horizon_label(horizon)}, all stocks"),
        components.info(
            "Every model on the same forecast windows, best net P&L per trade first. Rows with fewer than "
            f"{config.MIN_SAMPLE} scored forecasts are greyed and marked too few: a top rank there is usually luck. "
            "Trying many models and stocks guarantees some look good by chance, so treat the best row as a "
            "candidate to re-test on new forecasts, not a result. " + components.OVERLAP_NOTE, "How to read this"),
        _table(board, "Model", "model"),
        html.H5(f"{model} by stock", className="mt-4") if per else None,
        _table(per, "Stock", "symbol") if per else None,
    ])
