"""Ledger: the live paper-trade record. Only forecasts a nightly or on-demand run recorded when they were
made, never backtest rows, so this is the honest out-of-sample test of each model and of the suggestions."""

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, html

from stocks.collector import config
from stocks.dashboard import components, queries

dash.register_page(__name__, path="/ledger", name="Ledger", order=5)

ABOUT = (
    "**What this is.** Each night the forecast run records every forecast it makes from the newest close, for "
    "every model, before anyone knows the outcome. When a forecast's target day arrives it is scored as a "
    f"£{config.STAKE_GBP:g} trade after the {config.COST_BPS:g} bps cost, like the backtest.\n\n"
    "**Why it matters.** The Models page ranks models on backtests, which replay history. A backtest can flatter "
    "a model (it was chosen because it looked good on that history). The ledger cannot: it only grows one night "
    "at a time, so it is the test of whether the ranking holds up.\n\n"
    "**What it does not tell you.** A few weeks of trades is noise: wait for at least "
    f"{config.CHAMPION_STOCK_MIN_SAMPLE} scored trades before reading anything into it. Trades on consecutive days "
    "overlap, so they are not independent. It assumes you trade at the issue-day close, which a nightly run "
    "cannot do; the real entry is the next morning's price."
)


def layout(**_query):
    return html.Div([
        components.horizon_select("lg-horizon"),
        components.info(ABOUT, "About the ledger"),
        html.Div(id="lg-body"),
    ])


def _models_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in (
        "Model", "Recorded", "Scored trades", "Hit rate", "Net / trade", "Total net", "Always-long, same trades")]))
    body = [html.Tr([
        html.Td(r["model"]), html.Td(r["recorded"]), html.Td(r["scored"] or 0),
        html.Td(components.pct(r["hit"], 0)), html.Td(components.pct(r["mean_ret"], 2)),
        html.Td(components.money(r["total_pnl"])), html.Td(components.money(r["long_pnl"])),
    ], className="text-muted" if (r["scored"] or 0) < config.CHAMPION_STOCK_MIN_SAMPLE else "") for r in rows]
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True)


def _outcome(r):
    if r["status"] is None:
        return dbc.Badge("open", color="secondary")
    if r["status"] != "scored":
        return dbc.Badge(r["status"].replace("_", " "), color="light", text_color="dark")
    return dbc.Badge(components.money(r["pnl_gbp"]), color="success" if r["pnl_gbp"] > 0 else "danger")


def _suggestions_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in (
        "Recorded (UTC)", "Stock", "Call", "Model", "Entry", "Target day", "Outcome")]))
    body = [html.Tr([
        html.Td(r["recorded_at"][:16].replace("T", " ")), html.Td(r["symbol"]),
        html.Td("Buy" if r["direction"] == "long" else "Sell short"), html.Td(r["model"]),
        html.Td(f"{r['last_close']:,.2f}"), html.Td(r["target_ts"][:10]), html.Td(_outcome(r)),
    ]) for r in rows]
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True)


@dash.callback(Output("lg-body", "children"), Input("lg-horizon", "value"), Input("latest", "data"))
def body(horizon, _marker):
    if not horizon:
        return components.empty("No forecasts yet.")
    by_model = queries.ledger_by_model(horizon)
    if not by_model:
        return components.empty(
            "Nothing recorded yet. The ledger starts with the first live forecast run (the nightly timer, "
            "stocks_update or stocks_forecast run); backtests never add to it.")
    picks = queries.ledger_suggestions(horizon)
    scored = [r for r in picks if r["status"] == "scored"]
    total = sum(r["pnl_gbp"] for r in scored)
    since = min(r["first_at"] for r in by_model)[:10]
    tiles = dbc.Row([
        components.tile("Suggestions recorded", str(len(picks)), f"since {since}"),
        components.tile("Scored so far", str(len(scored))),
        components.tile("Following them made", components.money(total) if scored else "n/a",
                        f"£{config.STAKE_GBP:g} a trade, after costs"),
    ])
    return html.Div([
        tiles,
        html.H5("The suggestions", className="mt-3"),
        html.P("What the dashboard suggested (each stock's assigned model), newest first. Prices in the "
               "stock's own currency.", className="small text-muted"),
        _suggestions_table(picks) if picks else components.empty("No buy or sell suggestions recorded yet."),
        html.H5("Every model, live", className="mt-3"),
        html.P(f"Grey rows have fewer than {config.CHAMPION_STOCK_MIN_SAMPLE} scored trades: too few to judge.",
               className="small text-muted"),
        _models_table(by_model),
    ])
