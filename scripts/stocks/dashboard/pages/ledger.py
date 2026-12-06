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


HEADLINE_ABOUT = (
    "**What this is.** The number every change to the champion rule is judged by: what following *every* "
    f"suggestion earned, as a share of the £{config.STAKE_GBP:g} stake after the {config.COST_BPS:g} bps cost. A hold "
    "earns nothing (cash). **Buy-and-hold** owns the stock over the same windows and pays no cost.\n\n"
    "**Why not just compare with buy-and-hold.** The default stance is cash, so the rule is in the market on a "
    "minority of days (the *In the market* column). In a rising market it cannot beat owning the stock all the time "
    "whatever its timing. So the test is the **edge over a random timer**: someone in the market as often as the "
    "rule, in the same buy and sell mix, who pays the same costs and knows nothing about when to trade. Being "
    "bullish in a rising market earns no edge; picking the right days does.\n\n"
    "**How to read it.** The interval is 80%, from the edge averaged over the stocks on each day with a standard "
    "error that allows for the overlap (a suggestion is issued every day, and a 5-day hold shares its window with "
    f"the next 4). *Independent* trades are buys and sells that could be taken one after another. The tests are the "
    f"first four of OBJECTIVE.md's *Done when*: above cash, above the random timer with the interval's lower end "
    f"above zero, {config.HEADLINE_MIN_TRADES}+ independent trades, and sells that earn on their own. The fifth, "
    "that luck alone crowns about one lucky pair in 50, is the placebo run (`tools/stocks_placebo.py`).\n\n"
    "**What it does not tell you.** The replay is the walk-forward champion rule on stored history: honest about "
    "what the rule would have picked, but not live. The live row is the only out-of-sample one, and it needs a few "
    "weeks of nights before it means anything. With only 1 to 2% of days in the market, a hold length has too "
    "little to judge."

)


def layout(**_query):
    return html.Div([
        components.horizon_select("lg-horizon"),
        components.info(ABOUT, "About the ledger"),
        html.Div(id="lg-body"),
    ])


def _signed(value, digits: int = 2) -> str:
    return "n/a" if value is None else f"{100 * value:+.{digits}f}%"


def _headline_table(results):
    head = html.Thead(html.Tr([html.Th(h) for h in (
        "Hold", "In the market", "Followed", "Buy-and-hold", "Random timer, same exposure",
        "Edge over the random timer (80%)", "Followed, total", "Independent trades", "Sells", "Tests")]))
    body = []
    for r in results:
        sells = "none" if not r["sells"] else f"{_signed(r['sell_mean'], 1)} x {r['sells']}"
        interval = "" if r["edge_lo"] is None else f" ({_signed(r['edge_lo'])} to {_signed(r['edge_hi'])})"
        tests = (dbc.Badge("meets the four tests", color="success") if r["verdict"] else
                 html.Span([dbc.Badge("not yet", color="secondary", className="me-1"),
                            html.Span("; ".join(r["failures"]), className="small text-muted")]))
        body.append(html.Tr([
            html.Td(queries.horizon_label(f"1d:{r['hold']}")), html.Td(f"{100 * r['exposure']:.0f}%"),
            html.Td(_signed(r["followed"])), html.Td(_signed(r["buy_hold"])), html.Td(_signed(r["matched"])),
            html.Td(_signed(r["edge"]) + interval), html.Td(components.money(r["followed_gbp"])),
            html.Td(r["independent"]), html.Td(sells), html.Td(tests)]))
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True)


def _headline_section():
    parts = [html.H5("The headline: following the suggestions against cash and a random timer"),
             components.info(HEADLINE_ABOUT, "How to read the headline"),
             html.P("Per suggestion, as a share of the stake, after costs; a hold earns 0.", className="small text-muted")]
    for source, title in (("replay", "Walk-forward replay of the champion rule"), ("live", "Live: the nightly run's own")):
        results = queries.headline_measure(source)
        parts.append(html.H6(title, className="mt-2"))
        parts.append(_headline_table(results) if results else
                     components.empty("No scored suggestions yet." if source == "live" else
                                      "No replay yet: run forecast.py replay."))
    return html.Div(parts, className="mb-4")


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
    headline = _headline_section()
    by_model = queries.ledger_by_model(horizon)
    if not by_model:
        return html.Div([headline, components.empty(
            "Nothing recorded yet. The ledger starts with the first live forecast run (the nightly timer, "
            "stocks_update or stocks_forecast run); backtests never add to it.")])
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
        headline,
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
