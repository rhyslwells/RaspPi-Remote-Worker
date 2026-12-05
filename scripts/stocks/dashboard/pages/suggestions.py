"""Suggestions: upcoming trade ideas across every stock, best expected profit first."""

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, dcc, html
from dash.exceptions import PreventUpdate

from stocks.collector import config
from stocks.dashboard import components, decision, queries

dash.register_page(__name__, path="/", name="Suggestions", order=0)

CONFIDENCE = [("Any confidence", 0), ("55% or more", 0.55), ("60% or more", 0.6), ("70% or more", 0.7)]


def _control(label, child):
    return html.Div([html.Label(label, htmlFor=child.id, id=f"{child.id}-label", className="small text-muted me-2 mb-0"), child],
                    className="ctl d-flex align-items-center mb-2 me-md-4")


def layout(**_query):  # Dash passes the URL query string as keyword arguments; from_link reads it
    return html.Div(
        [
            components.controls_panel("s", [
                # A new persistence key, so an earlier remembered pick does not hide the 1 week default.
                components.horizon_select("s-horizon", default="1d:5", persistence="week-v1"),
                _control("Stake per trade (£)", dbc.Input(id="s-stake", type="number", min=1, step=1, value=config.STAKE_GBP,
                                                          debounce=True, persistence=True,
                                                          persistence_type="local", style={"width": "7rem"})),
                _control("Show", dcc.Dropdown(id="s-conf", options=[{"label": name, "value": v} for name, v in CONFIDENCE],
                                              value=0, clearable=False, persistence=True,
                                              persistence_type="local", className="control-box")),
            ]),
            html.Div(id="s-body"),
        ]
    )


components.register_panel_toggle("s")


@dash.callback(Output("s-toggle", "children"), Input("s-horizon", "value"),
               Input("s-stake", "value"), Input("s-conf", "value"))
def panel_summary(horizon, stake, min_conf):
    """The phone button names the current choices, so the page reads without opening it."""
    conf = next((name for name, v in CONFIDENCE if v == (min_conf or 0)), None)
    parts = [queries.horizon_label(horizon) if horizon else None, f"£{stake:g}" if stake else None,
             conf if min_conf else None]
    return " · ".join(str(p) for p in parts if p) + "  ▾"


def _side(idea):
    return "Long (buy)" if idea["sign"] == 1 else "Short (sell)"


def _when(local, daily):
    return f"{local:%a %d %b}" if daily else f"{local:%a %H:%M}"


@dash.callback(
    Output("s-horizon", "value"),
    Input("url", "search"), prevent_initial_call=False,
)
def from_link(search):
    """Deep link, e.g. /?horizon=1d:5. Unknown values keep your choices. Suggestions always use the winner."""
    link = components.parse_link(search)
    if not link:
        raise PreventUpdate
    return link["horizon"] if link.get("horizon") in queries.horizons() else dash.no_update


def _hold_reasons(result: dict, horizon: str):
    """Why each hold is a hold, from the stored suggestion (closed by default)."""
    holds = {*result["no_trade"], *result["fallback"]}
    if not holds:
        return None
    reasons = queries.latest_reasons(horizon)
    names = {s["ticker"]: s["yahoo"] for s in queries.symbols()}
    lines = [f"- **{t}**: {reasons[names[t]]}" for t in sorted(holds) if names.get(t) in reasons]
    return components.info("\n".join(lines), "Why these are holds") if lines else None


@dash.callback(
    Output("s-body", "children"),
    Input("s-horizon", "value"), Input("s-stake", "value"),
    Input("s-conf", "value"), Input("latest", "data"),
)
def body(horizon, stake, min_conf, _marker):
    if not horizon:
        return components.empty("No forecasts in the database yet, so there are no suggestions. "
                                "Run stocks_forecast (run or backtest) to create forecasts.")
    stake = float(stake) if stake and stake > 0 else float(config.STAKE_GBP)
    daily = queries.is_daily(horizon)
    result = queries.suggestions(None, horizon, stake)  # each stock uses its own assigned model
    records = {}  # the stock's record for its model, in the window the assignment was made on

    def _rec(symbol, m):
        if (symbol, m) not in records:
            records[(symbol, m)] = queries.track_record(symbol, m, horizon, config.CHAMPION_STOCK_WINDOW_DAYS)
        return records[(symbol, m)]

    trades = [t for t in result["trades"] if (t["idea"]["p_win"] or 0) >= (min_conf or 0)]
    assigned = len(queries.stock_champions(horizon))
    # Background on how models are chosen: closed by default, one tap to read.
    note = components.info(
        f"Each stock uses its own best model for a {queries.horizon_label(horizon)} hold, re-ranked after every "
        "forecaster run (a stock with no assigned model uses the overall winner; with neither it shows naive, a hold, "
        "labelled as the fallback; see Assignments on the Models page).\n\n"
        f"{assigned} of {len(queries.symbols())} stocks have an assigned model for this hold length. Evidence "
        f"counts each stock's scored trades over the last {config.CHAMPION_STOCK_WINDOW_DAYS} days (at least "
        f"{config.CHAMPION_STOCK_MIN_SAMPLE} to be proven). Prices are in pounds, converted at the exchange "
        "rate on the day the forecast was issued.", "How models are chosen")
    coverage = None
    unassigned = (html.Div(["No model beat naive after costs, so naive (hold) is shown for: ",
                            ", ".join(result["fallback"])], className="small text-muted mt-2")
                  if result["fallback"] else None)
    if not result["trades"] and not result["no_trade"]:
        return html.Div([note, components.empty(
            "No upcoming forecasts from an assigned model for this hold length. A model has to earn the title on "
            "a stock (see Models), and forecasts have to still be ahead of their target time. New ones appear "
            "when the forecaster next runs."), unassigned])

    head = html.Thead(html.Tr([html.Th(h) for h in (
        "#", "Stock", "Model", "Action", "Entry", "Sell by", "Chance of gain", "Expected move",
        f"Expected profit (£{stake:g})", "Worst to best case", "Evidence")]))
    body_rows, cards = [], []
    for i, t in enumerate(trades, 1):
        fc, sym, idea = t["fc"], t["sym"], t["idea"]
        cases = idea["cases"]
        exp = t["expected"]
        move = (fc["pred_close"] / fc["last_close"] - 1) * 100
        rec = _rec(fc["symbol"], fc["model"])
        v = decision.verdict(fc, rec, config.CHAMPION_STOCK_MIN_SAMPLE)
        evidence = f"{v['label'].split(': ')[-1]} ({rec['n_trades']} trades)"
        entry = queries.price_text(idea["entry"], sym["currency"], fc["issued_at"][:10])
        cards.append(dbc.Card(dbc.CardBody([
            html.Div([html.Span([html.Strong(sym["ticker"]),
                                 html.Span(f" {sym['exchange']}", className="text-muted small ms-1"),
                                 dbc.Badge(_side(idea), color="secondary", className="ms-2")]),
                      html.Span(components.money(exp), className="fc-big "
                                + ("text-success-emphasis" if (exp or 0) > 0 else "text-danger-emphasis"))], className="fc-head"),
            html.Div([
                html.Div(f"{idea['action']} at {entry}"),
                html.Div(f"{'Sell' if idea['sign'] == 1 else 'Buy back'} by "
                         f"{_when(queries.to_local(fc['target_ts'], sym['tz']), daily)} · {fc['model']}"),
                html.Div(f"{components.pct(idea['p_win'], 0)} chance of gain"),
                html.Div(f"Expected move {move:+.2f}%"
                         + (f" ({components.money(cases[2]['pnl'])} to {components.money(cases[0]['pnl'])})"
                            if len(cases) == 3 else "")),
            ], className="fc-lines"),
            html.Div([dbc.Badge(evidence, color=v["colour"]),
                      dcc.Link("Details ›", href=f"/decide?symbol={sym['yahoo']}&horizon={horizon}",
                               className="small fc-link")], className="fc-foot"),
        ]), className="mb-2 fc-card"))
        body_rows.append(html.Tr([
            html.Td(str(i)),
            html.Td([html.Strong(sym["ticker"]), html.Span(f" {sym['exchange']}", className="text-muted small")]),
            html.Td(fc["model"]),
            html.Td(dbc.Badge(_side(idea), color="secondary")),
            html.Td(entry),
            html.Td(_when(queries.to_local(fc["target_ts"], sym["tz"]), daily)),
            html.Td(components.pct(idea["p_win"], 0)),
            html.Td(f"{move:+.2f}%"),
            html.Td(components.money(exp), className="text-success-emphasis" if (exp or 0) > 0 else "text-danger-emphasis"),
            html.Td(f"{components.money(cases[2]['pnl'])} to {components.money(cases[0]['pnl'])}"
                    if len(cases) == 3 else ""),
            html.Td(dbc.Badge(evidence, color=v["colour"])),
        ]))
    table = (html.Div([
        html.Div(cards, className="d-md-none"),  # phone: one card per idea
        html.Div(dbc.Table([head, html.Tbody(body_rows)], size="sm", responsive=True, hover=True),
                 className="d-none d-md-block"),
    ]) if body_rows else components.empty(
        "No suggestions meet that confidence level." if result["trades"] else
        f"No trades at this hold length: every stock is a hold. A model's expected move has to be bigger than "
        f"{config.DIRECTION_THRESHOLD_BPS / 100:g}% before a trade could cover its costs."))
    skipped = len(result["trades"]) - len(trades)
    return html.Div([
        note,
        coverage,
        html.H5(f"Upcoming trade ideas ({len(trades)})", className="mt-3"),
        components.info(
            "Each stock's latest forecast that has not reached its target time yet, as a trade: open at the price "
            "when it was issued, close by the date shown. Best expected profit first, after a trading cost of "
            f"{config.COST_BPS / 100:g}% of the stake (spread and fees). **Long** means buy now and sell at the "
            "target time, so you gain if the price rises. **Short** means sell first (borrow the shares) and buy "
            "back at the target time, so you gain if the price falls; many brokers and ISAs do not allow it, so "
            "treat shorts as a signal to avoid or sell, not always a trade you can place. "
            "Chance of gain is the model's own probability, not a guarantee. "
            "Evidence is the assigned model's record on that stock over the last "
            f"{config.CHAMPION_STOCK_WINDOW_DAYS} days, and how many scored trades it rests on (see Models). "
            "Prices are in pounds. "
            "Open Decide for one stock's chart and detail.", "How to read this"),
        table,
        html.Div(f"{skipped} idea(s) hidden by the confidence filter.", className="small text-muted")
        if skipped else None,
        html.Div(["No trade suggested: ", ", ".join(result["no_trade"])], className="small text-muted mt-2")
        if result["no_trade"] else None,
        _hold_reasons(result, horizon),
        unassigned,
    ])
