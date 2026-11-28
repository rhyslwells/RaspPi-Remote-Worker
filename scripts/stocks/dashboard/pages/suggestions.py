"""Suggestions: upcoming trade ideas across every stock, best expected profit first."""

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, dcc, html
from dash.exceptions import PreventUpdate

from stocks.collector import config
from stocks.dashboard import components, queries

dash.register_page(__name__, path="/suggestions", name="Suggestions", order=1)

CONFIDENCE = [("Any confidence", 0), ("55% or more", 0.55), ("60% or more", 0.6), ("70% or more", 0.7)]


def _control(label, child):
    return html.Div([html.Label(label, className="small text-muted me-2 mb-0"), child],
                    className="ctl d-flex align-items-center mb-2 me-4")


def layout():
    return html.Div(
        [
            html.Div(
                [
                    components.model_select("s-model"),
                    components.horizon_select("s-horizon"),
                    _control("Stake per trade (£)", dbc.Input(id="s-stake", type="number", min=1, step=1, value=100,
                                                              debounce=True, persistence=True,
                                                              persistence_type="local", style={"width": "7rem"})),
                    _control("Show", dcc.Dropdown(id="s-conf", options=[{"label": l, "value": v} for l, v in CONFIDENCE],
                                                  value=0, clearable=False, persistence=True,
                                                  persistence_type="local", className="control-box")),
                ],
                className="d-flex flex-wrap align-items-center",
            ),
            html.Div(id="s-body"),
        ]
    )


def _when(local, daily):
    return f"{local:%a %d %b}" if daily else f"{local:%a %H:%M}"


@dash.callback(
    Output("s-model", "value"), Output("s-horizon", "value"),
    Input("url", "search"), prevent_initial_call=False,
)
def from_link(search):
    """Deep link, e.g. /suggestions?horizon=1d:5&model=naive. Unknown values keep your choices."""
    link = components.parse_link(search)
    if not link:
        raise PreventUpdate
    return (link["model"] if link.get("model") in queries.models() else dash.no_update,
            link["horizon"] if link.get("horizon") in queries.horizons() else dash.no_update)


@dash.callback(
    Output("s-body", "children"),
    Input("s-model", "value"), Input("s-horizon", "value"), Input("s-stake", "value"),
    Input("s-conf", "value"), Input("latest", "data"),
)
def body(model, horizon, stake, min_conf, _marker):
    if not (model and horizon):
        return components.empty("No forecasts in the database yet, so there are no suggestions. "
                                "Run python debug_stocks.py --demo to see this page filled.")
    stake = float(stake) if stake and stake > 0 else 100.0
    daily = queries.is_daily(horizon)
    result = queries.suggestions(model, horizon, stake)
    rec = queries.track_record(None, model, horizon)
    trades = [t for t in result["trades"] if (t["idea"]["p_win"] or 0) >= (min_conf or 0)]

    banner = dbc.Alert(
        [html.Strong(f"{model}, hold for {queries.horizon_label(horizon)}: "),
         f"{rec['n_trades']} scored trades so far across all stocks, hit rate {components.pct(rec['hit_rate'], 0)}, "
         f"net {components.money(rec['mean_pnl'], 3)} per £{config.STAKE_GBP:g} trade. ",
         "Enough to judge. " if rec["n_trades"] >= config.MIN_SAMPLE else
         f"Fewer than {config.MIN_SAMPLE} scored trades, so treat these as unproven. ",
         dcc.Link("Compare models", href="/models"), "."],
        color="success" if rec["n_trades"] >= config.MIN_SAMPLE and (rec["mean_pnl"] or 0) > 0 else "warning",
        className="py-2 mt-2",
    )
    if not result["trades"] and not result["no_trade"]:
        return html.Div([banner, components.empty(
            "No upcoming forecasts for this model and hold length: every forecast has already reached its "
            "target time or been scored. New ones appear when the forecaster next runs.")])

    head = html.Thead(html.Tr([html.Th(h) for h in (
        "#", "Stock", "Action", "Entry", "Sell by", "Chance of gain", "Expected move",
        f"Expected profit (£{stake:g})", "Worst to best case", "Evidence")]))
    body_rows, cards = [], []
    for i, t in enumerate(trades, 1):
        fc, sym, idea = t["fc"], t["sym"], t["idea"]
        cases = idea["cases"]
        exp = t["expected"]
        move = (fc["pred_close"] / fc["last_close"] - 1) * 100
        v = queries.verdict(fc, rec)
        cards.append(dbc.Card(dbc.CardBody([
            html.Div([html.Strong(sym["ticker"]), html.Span(f" {sym['exchange']}", className="text-muted small ms-1"),
                      dbc.Badge(idea["action"], color="success" if idea["sign"] == 1 else "danger", className="ms-2"),
                      html.Span(components.money(exp), className="float-end fw-bold "
                                + ("text-success" if (exp or 0) > 0 else "text-danger"))]),
            html.Div(f"{idea['action'].capitalize()} at {idea['entry']:,.2f} {sym['currency']}, "
                     f"sell by {_when(queries.to_local(fc['target_ts'], sym['tz']), daily)}"),
            html.Div(f"{components.pct(idea['p_win'], 0)} chance of gain, expected move {move:+.2f}%"
                     + (f", {components.money(cases[2]['pnl'])} to {components.money(cases[0]['pnl'])}"
                        if len(cases) == 3 else ""), className="small text-muted"),
            html.Div([dbc.Badge(v["label"].split(": ")[-1] if ": " in v["label"] else v["label"], color=v["colour"]),
                      dcc.Link("Open in Decide", href=f"/?symbol={sym['yahoo']}&model={model}&horizon={horizon}",
                               className="float-end small")], className="mt-1"),
        ]), className="mb-2"))
        body_rows.append(html.Tr([
            html.Td(str(i)),
            html.Td([html.Strong(sym["ticker"]), html.Span(f" {sym['exchange']}", className="text-muted small")]),
            html.Td(dbc.Badge(idea["action"], color="success" if idea["sign"] == 1 else "danger")),
            html.Td(f"{idea['entry']:,.2f} {sym['currency']}"),
            html.Td(_when(queries.to_local(fc["target_ts"], sym["tz"]), daily)),
            html.Td(components.pct(idea["p_win"], 0)),
            html.Td(f"{move:+.2f}%"),
            html.Td(components.money(exp), className="text-success" if (exp or 0) > 0 else "text-danger"),
            html.Td(f"{components.money(cases[2]['pnl'])} to {components.money(cases[0]['pnl'])}"
                    if len(cases) == 3 else ""),
            html.Td(dbc.Badge(v["label"].split(": ")[-1] if ": " in v["label"] else v["label"], color=v["colour"])),
        ]))
    table = (html.Div([
        html.Div(cards, className="d-md-none"),  # phone: one card per idea
        html.Div(dbc.Table([head, html.Tbody(body_rows)], size="sm", responsive=True, hover=True),
                 className="d-none d-md-block"),
    ]) if body_rows else components.empty("No suggestions meet that confidence level."))
    skipped = len(result["trades"]) - len(trades)
    return html.Div([
        banner,
        html.H5(f"Upcoming trade ideas ({len(trades)})", className="mt-3"),
        components.info(
            "Each stock's latest forecast that has not reached its target time yet, as a trade: open at the price "
            "when it was issued, close by the date shown. Best expected profit first, after "
            f"{config.COST_BPS:g} bps cost. Chance of gain is the model's own probability, not a guarantee. "
            "Evidence compares the model's overall track record with the always-long baseline (see Models). "
            "Open Decide for one stock's chart and detail.", "How to read this"),
        table,
        html.Div(f"{skipped} idea(s) hidden by the confidence filter.", className="small text-muted")
        if skipped else None,
        html.Div(["No trade suggested: ", ", ".join(result["no_trade"])], className="small text-muted mt-2")
        if result["no_trade"] else None,
    ])
