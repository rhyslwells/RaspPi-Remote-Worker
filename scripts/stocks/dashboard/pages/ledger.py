"""Ledger: the live paper-trade record. Only forecasts a nightly or on-demand run recorded when they were
made, never backtest rows, so this is the honest out-of-sample test of each model and of the suggestions."""

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, html

from stocks.collector import config
from stocks.dashboard import charts, components, queries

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


def _interval(r) -> str:
    return "" if r["edge_lo"] is None else f" ({_signed(r['edge_lo'])} to {_signed(r['edge_hi'])})"


def _sells(r) -> str:
    return "none" if not r["sells"] else f"{_signed(r['sell_mean'], 1)} x {r['sells']}"


def _tests(r):
    return (dbc.Badge("meets the four tests", color="success") if r["verdict"] else
            html.Span([dbc.Badge("not yet", color="secondary", className="me-1"),
                       html.Span("; ".join(r["failures"]), className="small text-muted")]))


def _headline_card(r):
    """One hold length on a phone: what it earned, then the edge and what the edge is measured against."""
    return components.row_card(
        [html.Strong(queries.horizon_label(f"1d:{r['hold']}")),
         html.Span(_signed(r["followed"]), className=f"fc-big {components.money_class(r['followed'])}".strip())],
        [html.Div(f"Edge over a random timer {_signed(r['edge'])}{_interval(r)}"),
         html.Div(f"In the market {100 * r['exposure']:.0f}% of days · {r['independent']} independent trades"),
         html.Div(f"Buy-and-hold {_signed(r['buy_hold'])} · random timer {_signed(r['matched'])}"),
         html.Div(f"Total {components.money(r['followed_gbp'])} · sells {_sells(r)}")],
        _tests(r))


def _headline_table(results):
    head = html.Thead(html.Tr([html.Th(h) for h in (
        "Hold", "In the market", "Followed", "Buy-and-hold", "Random timer, same exposure",
        "Edge over the random timer (80%)", "Followed, total", "Independent trades", "Sells", "Tests")]))
    body = []
    for r in results:
        body.append(html.Tr([
            html.Td(queries.horizon_label(f"1d:{r['hold']}")), html.Td(f"{100 * r['exposure']:.0f}%"),
            html.Td(_signed(r["followed"])), html.Td(_signed(r["buy_hold"])), html.Td(_signed(r["matched"])),
            html.Td(_signed(r["edge"]) + _interval(r)), html.Td(components.money(r["followed_gbp"])),
            html.Td(r["independent"]), html.Td(_sells(r)), html.Td(_tests(r))]))
    return components.cards_or_table(
        [_headline_card(r) for r in results],
        dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True))


def _headline_chart(results):
    """The one number that matters, drawn: the edge over a random timer at each hold length, with its
    80% interval. Right of the line is timing skill, left of it is worse than trading at random."""
    labels = [queries.horizon_label(f"1d:{r['hold']}") for r in results]
    values = [None if r["edge"] is None else 100 * r["edge"] for r in results]
    los = [None if r["edge_lo"] is None else 100 * r["edge_lo"] for r in results]
    his = [None if r["edge_hi"] is None else 100 * r["edge_hi"] for r in results]
    thin = [r["independent"] < config.HEADLINE_MIN_TRADES for r in results]
    hover = [f"<b>{lab}</b><br>Edge {_signed(r['edge'])}{_interval(r)}<br>"
             f"Followed {_signed(r['followed'])} · random timer {_signed(r['matched'])}<br>"
             f"{r['independent']} independent trades, in the market {100 * r['exposure']:.0f}% of days"
             for lab, r in zip(labels, results)]
    fig = charts.signed_bars(labels, values, [_signed(r["edge"]) for r in results], hover, thin)
    charts.error_bars(fig, values, los, his)
    fig = components.style(fig, 90 + 46 * len(results), "")
    fig.update_layout(xaxis_title="edge over a random timer (% of the stake, per suggestion)",
                      hovermode="closest", margin=dict(l=10, r=10, t=10, b=44))
    described = "; ".join(f"{lab} {_signed(r['edge'])}{_interval(r)}" for lab, r in zip(labels, results))
    return components.chart(fig, "Edge over a random timer at each hold length, with its 80% interval: "
                            + described + ". A hatched bar rests on too few independent trades to judge.")


def _headline_section():
    parts = [html.H5("The headline: following the suggestions against cash and a random timer"),
             components.info(HEADLINE_ABOUT, "How to read the headline"),
             html.P("Per suggestion, as a share of the stake, after costs; a hold earns 0.", className="small text-muted")]
    for source, title in (("replay", "Walk-forward replay of the champion rule"), ("live", "Live: the nightly run's own")):
        results = queries.headline_measure(source)
        parts.append(html.H6(title, className="mt-2"))
        if not results:
            parts.append(components.empty("No scored suggestions yet." if source == "live" else
                                          "No replay yet: run forecast.py replay."))
            continue
        parts.append(_headline_chart(results))
        parts.append(components.collapsed(_headline_table(results),
                                          "Show the numbers behind it, and the four tests"))
    return html.Div(parts, className="mb-4")


def _models_card(r):
    scored = r["scored"] or 0
    return components.row_card(
        [html.Strong(r["model"]),
         html.Span(components.money(r["total_pnl"]), className=f"fc-big {components.money_class(r['total_pnl'])}".strip())],
        [html.Div(f"{scored} scored trades · hit rate {components.pct(r['hit'], 0)}"),
         html.Div(f"Net per trade {components.pct(r['mean_ret'], 2)}"),
         html.Div(f"Always-long, same trades {components.money(r['long_pnl'])}"),
         html.Div(f"{r['recorded']} forecasts recorded")],
        dbc.Badge("too few to judge", color="secondary") if scored < config.CHAMPION_STOCK_MIN_SAMPLE else None)


def _models_chart(rows):
    """Total net by model, over every scored trade in the ledger."""
    names = [r["model"] for r in rows]
    values = [r["total_pnl"] for r in rows]
    thin = [(r["scored"] or 0) < config.CHAMPION_STOCK_MIN_SAMPLE for r in rows]
    hover = [f"<b>{r['model']}</b><br>{components.money(r['total_pnl'])} over {r['scored'] or 0} scored trades<br>"
             f"{components.pct(r['mean_ret'], 2)} per trade · always-long {components.money(r['long_pnl'])}"
             for r in rows]
    fig = charts.signed_bars(names, values, [components.money(v) for v in values], hover, thin)
    fig = components.style(fig, 80 + 40 * len(rows), "")
    fig.update_layout(xaxis_title=f"total net (£{config.STAKE_GBP:g} a trade, after costs)",
                      hovermode="closest", margin=dict(l=10, r=10, t=10, b=44))
    return components.chart(fig, "Total net profit or loss per model in the ledger: "
                            + "; ".join(f"{n} {components.money(v)}" for n, v in zip(names, values))
                            + ". A hatched bar has too few scored trades to judge.")


def _models_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in (
        "Model", "Recorded", "Scored trades", "Hit rate", "Net / trade", "Total net", "Always-long, same trades")]))
    body = [html.Tr([
        html.Td(r["model"]), html.Td(r["recorded"]), html.Td(r["scored"] or 0),
        html.Td(components.pct(r["hit"], 0)), html.Td(components.pct(r["mean_ret"], 2)),
        html.Td(components.money(r["total_pnl"])), html.Td(components.money(r["long_pnl"])),
    ], className="text-muted" if (r["scored"] or 0) < config.CHAMPION_STOCK_MIN_SAMPLE else "") for r in rows]
    return components.cards_or_table(
        [_models_card(r) for r in rows],
        dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True))


def _outcome(r):
    if r["status"] is None:
        return dbc.Badge("open", color="secondary")
    if r["status"] != "scored":
        return dbc.Badge(r["status"].replace("_", " "), color="light", text_color="dark")
    return dbc.Badge(components.money(r["pnl_gbp"]), color="success" if r["pnl_gbp"] > 0 else "danger")


def _call(r) -> str:
    return "Buy" if r["direction"] == "long" else "Sell short"


def _suggestions_card(r):
    return components.row_card(
        [html.Span([html.Strong(r["symbol"]),
                    dbc.Badge(_call(r), color="secondary", className="ms-2")]),
         html.Span(_outcome(r))],
        [html.Div(f"Entry {r['last_close']:,.2f} · target day {r['target_ts'][:10]}"),
         html.Div(r["model"]),
         html.Div(f"Recorded {r['recorded_at'][:16].replace('T', ' ')} UTC")])


def _suggestions_table(rows):
    head = html.Thead(html.Tr([html.Th(h) for h in (
        "Recorded (UTC)", "Stock", "Call", "Model", "Entry", "Target day", "Outcome")]))
    body = [html.Tr([
        html.Td(r["recorded_at"][:16].replace("T", " ")), html.Td(r["symbol"]),
        html.Td(_call(r)), html.Td(r["model"]),
        html.Td(f"{r['last_close']:,.2f}"), html.Td(r["target_ts"][:10]), html.Td(_outcome(r)),
    ]) for r in rows]
    return components.cards_or_table(
        [_suggestions_card(r) for r in rows],
        dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True))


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
    since = min(r["first_at"] for r in by_model)[:10]
    # "what following them made" is the headline table's "Followed, total" above, so it is not repeated here.
    tiles = dbc.Row([
        components.tile("Suggestions recorded", str(len(picks)), f"since {since}"),
        components.tile("Scored so far", str(len(scored)), f"{len(picks) - len(scored)} still open"),
    ])
    return html.Div([
        headline,
        tiles,
        html.H5("The suggestions", className="mt-3"),
        html.P("What the dashboard suggested (each stock's assigned model), newest first. Prices in the "
               "stock's own currency.", className="small text-muted"),
        _suggestions_table(picks) if picks else components.empty("No buy or sell suggestions recorded yet."),

        html.H5("Every model, live", className="mt-3"),
        html.P("Every scored trade in the ledger, whatever the hold length. A hatched bar (a grey row in the "
               f"numbers) rests on fewer than {config.CHAMPION_STOCK_MIN_SAMPLE} scored trades: too few to judge.",
               className="small text-muted"),
        _models_chart(by_model),
        components.collapsed(_models_table(by_model)),
    ])
