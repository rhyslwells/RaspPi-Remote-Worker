"""Decide: pick a stock, a model and a horizon; see the latest forecast, what a stake would do at
its low, middle and high outcome, the bigger-picture price trend and the recent calls. How well
the model has done overall lives on Models; replaying a stake over the past on What if."""

import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, dcc, html
from dash.exceptions import PreventUpdate

from stocks.collector import config
from stocks.dashboard import components, queries

dash.register_page(__name__, path="/decide", name="Decide", order=1)

TRENDS = [("30 days", 30), ("90 days", 90), ("6 months", 180), ("1 year", 365)]


def _when(dt, daily):
    return f"{dt:%a %d %b}" if daily else f"{dt:%a %H:%M}"


def layout(**_query):  # Dash passes the URL query string as keyword arguments; from_link reads it
    return html.Div(
        [
            components.controls_panel("dc", [
                components.ticker_select(), components.model_select(auto=True), components.horizon_select(),
                html.Div(
                    [html.Label("Stake (£)", className="small text-muted me-2 mb-0"),
                     dbc.Input(id="dc-stake", type="number", min=1, step=1, value=config.STAKE_GBP, debounce=True,
                               persistence=True, persistence_type="local", style={"width": "7rem"})],
                    className="ctl d-flex align-items-center mb-2 ms-md-4",
                ),
                html.Div(
                    [html.Label("Trend window", className="small text-muted me-2 mb-0"),
                     dcc.Dropdown(id="dc-trend", options=[{"label": l, "value": d} for l, d in TRENDS],
                                  value=90, clearable=False, persistence=True, persistence_type="local",
                                  className="control-box")],
                    className="ctl d-flex align-items-center mb-2 ms-md-4",
                ),
            ]),
            html.Div(id="dc-body"),
        ]
    )


components.register_panel_toggle("dc")


@dash.callback(Output("dc-toggle", "children"), Input("sym", "value"), Input("model", "value"),
               Input("horizon", "value"), Input("dc-stake", "value"))
def panel_summary(sym, model, horizon, stake):
    """The phone button names the current choices, so the page reads without opening it."""
    if not sym:
        return "Choose a stock"
    parts = [queries.symbol_info(sym)["ticker"], components.model_label(model), queries.horizon_label(horizon) if horizon else None,
             f"£{stake:g}" if stake else None]
    return " · ".join(str(p) for p in parts if p) + "  ▾"


def _chart(sym: str, fc):
    info = queries.symbol_info(sym)
    bars = queries.bars_5m(sym, 5)
    if bars.empty:
        return components.style(go.Figure())
    # Show the last three sessions.
    days = sorted(bars["local"].dt.date.unique())[-3:]
    bars = bars[bars["local"].dt.date.isin(days)]
    fig = go.Figure(go.Scatter(x=bars["local"], y=bars["close"], mode="lines", name="Close",
                               line=dict(color="#5c6bc0", width=1.5),
                               hovertemplate="%{x|%a %H:%M}: %{y:.2f}<extra></extra>"))
    if fc:
        t0 = queries.to_local(fc["issued_at"], info["tz"])
        t1 = queries.to_local(fc["target_ts"], info["tz"])
        colour = {"long": "#2e7d32", "short": "#d32f2f"}.get(fc["direction"], "#78909c")
        err = None
        if fc["q10"] is not None and fc["q90"] is not None:
            err = dict(type="data", symmetric=False, array=[fc["q90"] - fc["pred_close"]],
                       arrayminus=[fc["pred_close"] - fc["q10"]], color=colour, thickness=2, width=8)
        fig.add_trace(go.Scatter(x=[t0, t1], y=[fc["last_close"], fc["pred_close"]], mode="lines+markers",
                                 name="Forecast (median, q10 to q90)", line=dict(color=colour, dash="dot"),
                                 marker=dict(size=[4, 10]), error_y=None,
                                 hovertemplate="%{x|%a %H:%M}: %{y:.2f}<extra></extra>"))
        if err:
            fig.add_trace(go.Scatter(x=[t1], y=[fc["pred_close"]], mode="markers", showlegend=False,
                                     marker=dict(size=1, color=colour), error_y=err, hoverinfo="skip"))
    components.hide_gaps(fig, info["exchange"])
    components.now_line(fig, bars["local"].iloc[-1],
                        queries.to_local(fc["target_ts"], info["tz"]) if fc else None)
    return components.style(fig, 360, info["currency"] or "price")


def _trend_section(sym: str, days: int, fc=None):
    """Longer-term context from the daily bars: what the price has been doing, not a forecast."""
    days = days or 30
    info = queries.symbol_info(sym)
    t = queries.trend(sym, days)
    head = html.H5(f"{info['ticker']}: the bigger picture, last {days} days"
                   + (" and the forecast" if fc is not None else ""), className="mt-4")
    if not t:
        return [head, components.empty("Not enough daily bars stored yet for this window.")]
    df = t["df"]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["date"], y=df["close"], mode="lines", name="Daily close",
                             line=dict(color="#5c6bc0", width=1.5)))
    fig.add_trace(go.Scatter(x=df["date"], y=df["ma"], mode="lines", name="5-day average",
                             line=dict(color="#ff9800", width=1.5)))
    fig.add_trace(go.Scatter(x=df["date"], y=df["fitted"], mode="lines", name="Fitted trend",
                             line=dict(color="#78909c", dash="dot")))
    fig.update_xaxes(type="category", nticks=8)
    until = None
    if fc is not None:
        d0 = queries.to_local(fc["issued_at"], info["tz"]).date().isoformat()
        until = queries.to_local(fc["target_ts"], info["tz"]).date().isoformat()
        colour = {"long": "#2e7d32", "short": "#d32f2f"}.get(fc["direction"], "#78909c")
        fig.add_trace(go.Scatter(x=[d0, until], y=[fc["last_close"], fc["pred_close"]], mode="lines+markers",
                                 name="Forecast (median, q10 to q90)", line=dict(color=colour, dash="dot"),
                                 marker=dict(size=[4, 10]), hovertemplate="%{x}: %{y:.2f}<extra></extra>"))
        if fc["q10"] is not None and fc["q90"] is not None:
            fig.add_trace(go.Scatter(
                x=[until], y=[fc["pred_close"]], mode="markers", showlegend=False, hoverinfo="skip",
                marker=dict(size=1, color=colour),
                error_y=dict(type="data", symmetric=False, array=[fc["q90"] - fc["pred_close"]],
                             arrayminus=[fc["pred_close"] - fc["q10"]], color=colour, thickness=2, width=8)))
    components.now_line(fig, df["date"].iloc[-1], until)
    fig = components.style(fig, 300, info["currency"] or "price")
    up = t["change"] >= 0
    tiles = [
        components.tile(f"Change over {t['n']} sessions", f"{t['change'] * 100:+.1f}%",
                        f"{t['first']:,.2f} to {t['last']:,.2f}", "var(--bs-success)" if up else "var(--bs-danger)"),
        components.tile("Fitted trend", f"{t['trend_per_day'] * 100:+.2f}% / session",
                        f"about {((1 + t['trend_per_day']) ** 21 - 1) * 100:+.1f}% a month if it persisted"),
        components.tile("Where in the range", components.pct(t["range_pos"], 0),
                        f"low {t['low']:,.2f}, high {t['high']:,.2f}"),
        components.tile("Typical daily swing", components.pct(t["vol"], 1) if t["vol"] is not None else "n/a",
                        "std dev of daily moves"),
    ]
    return [
        head,
        components.info("Daily closes over the chosen window, with a 5-day moving average and a straight-line "
                        "(constant % per session) trend fitted to them. This describes what has already "
                        "happened, to give the 5-minute forecasts context. It is not a forecast, and trends "
                        "fitted to a few weeks of data often reverse." + (
                            " The dotted line runs from the close when the forecast was issued to the model's median "
                            "at the target date; the bar is its 10th to 90th percentile range." if fc is not None else ""),
                        "About this section"),
        dbc.Row(tiles),
        dcc.Graph(figure=fig, config={"displayModeBar": False}),
    ]


def _trade_plan(fc, stake, info, horizon):
    """The forecast as a trade: buy now, sell by the target time, how likely and how much."""
    idea = queries.trade_idea(fc, stake)
    tz = info["tz"]
    t_in, t_out = queries.to_local(fc["issued_at"], tz), queries.to_local(fc["target_ts"], tz)
    daily = queries.is_daily(horizon)
    when_in, when_out = _when(t_in, daily), _when(t_out, daily)
    cur = info["currency"]
    expired = queries.minutes_since(fc["target_ts"])
    stale = (dbc.Alert(f"This forecast's target ({when_out}) has passed. "
                       "Wait for the next forecast before acting.", color="secondary", className="py-2")
             if expired is not None and expired > 0 else None)
    if idea is None:
        move = (fc["pred_close"] / fc["last_close"] - 1) * 100
        return html.Div([
            stale,
            dbc.Alert([html.H5("No trade suggested", className="alert-heading mb-1"),
                       html.Div(f"The median move to {when_out} is {move:+.2f}%, inside the "
                                f"{config.DIRECTION_THRESHOLD_BPS:g} bps threshold, so the model sees nothing worth "
                                f"the {config.COST_BPS:g} bps cost of trading.")], color="secondary"),
        ])
    verb = "buy" if idea["sign"] == 1 else "sell short"
    close = "sell" if idea["sign"] == 1 else "buy back"
    conf = components.pct(idea["p_win"], 0)
    entry_when = "close on " + when_in if daily else f"{t_in:%H:%M} price"
    day = fc["issued_at"][:10]
    entry = queries.price_text(idea["entry"], cur, day)
    sentence = (f"If you {verb} {info['ticker']} at {entry} (the {entry_when}), the model "
                f"gives a {conf} chance you can {close} it for a gain by {when_out}, "
                f"after holding for {queries.horizon_label(horizon)}.")
    rows = idea["cases"]
    head = html.Thead(html.Tr([html.Th(h) for h in
                               ("If it goes", f"Price at {when_out}", "Move", f"Profit on £{stake:g}")]))
    body = html.Tbody([
        html.Tr([html.Td(r["case"]), html.Td(queries.price_text(r["price"], cur, day)), html.Td(f"{r['move'] * 100:+.2f}%"),
                 html.Td(components.money(r["pnl"]), className="text-success" if r["pnl"] > 0 else "text-danger")])
        for r in rows
    ])
    steps = dbc.Row([
        components.tile(f"1. {idea['action']} now", queries.price_text(idea["entry"], cur, day),
                        f"{when_in}{'' if daily else ' local'}"),
        components.tile(f"2. {close.capitalize()} by", when_out, f"hold {queries.horizon_label(horizon)}"),
        components.tile("Chance of a gain", conf, "price on the right side of entry"),
        components.tile("Expected profit", components.money(rows[1]["pnl"]) if len(rows) > 1 else "n/a",
                        f"on £{stake:g}, after {components.money(-idea['cost'])[1:]} cost"),
    ])
    return html.Div([
        stale,
        html.P(sentence, className="lead"),
        steps,
        dbc.Table([head, body], size="sm", className="mb-1"),
    ])


def _history_table(rows):
    if not rows:
        return components.empty("No forecasts yet.")
    head = html.Thead(html.Tr([html.Th(h) for h in
                               ("Issued (UTC)", "Call", "Predicted", "Band", "Actual", "Result", "Net P&L")]))
    body, cards = [], []
    for r in rows:
        if r["status"] is None:
            actual, result, pnl = "pending", html.Span("pending", className="text-muted"), ""
        elif r["status"] == "skipped_no_bar":
            actual, result, pnl = "no bar", html.Span("skipped", className="text-muted"), ""
        else:
            actual = f"{r['actual_close']:,.2f}"
            result = ("no trade" if r["status"] == "no_trade"
                      else html.Span("hit" if r["direction_hit"] else "miss",
                                     className="text-success" if r["direction_hit"] else "text-danger"))
            pnl = components.money(r["pnl_gbp"]) if r["pnl_gbp"] is not None else ""
        band = f"{r['q10']:,.2f} to {r['q90']:,.2f}" if r["q10"] is not None else ""
        cards.append(dbc.Card(dbc.CardBody([
            html.Div([html.Span(r["issued_at"].replace("T", " ")[:16] + " UTC", className="small text-muted"),
                      html.Span(result)], className="fc-head"),
            html.Div([html.Strong(r["direction"].capitalize()),
                      html.Span(f" predicted {r['pred_close']:,.2f}"
                                + ("" if actual == "pending" else f", actual {actual}"))]),
            html.Div(f"band {band}", className="small text-muted") if band else None,
            html.Div(pnl, className="fw-bold " + ("text-success" if r.get("pnl_gbp") and r["pnl_gbp"] > 0
                                                  else "text-danger")) if pnl else None,
        ], className="py-2"), className="mb-2 fc-card"))
        body.append(html.Tr([html.Td(r["issued_at"].replace("T", " ")[:16]), html.Td(r["direction"]),
                             html.Td(f"{r['pred_close']:,.2f}"), html.Td(band), html.Td(actual),
                             html.Td(result), html.Td(pnl)]))
    return html.Div([
        html.Div(cards, className="d-md-none"),
        html.Div(dbc.Table([head, html.Tbody(body)], size="sm", responsive=True), className="d-none d-md-block"),
    ])


@dash.callback(
    Output("sym", "value"), Output("model", "value"),
    Output("horizon", "value"),
    Input("url", "search"), prevent_initial_call=False,
)
def from_link(search):
    """Deep link, e.g. /decide?symbol=AAPL&horizon=1d:5&model=naive. Missing or unknown parts keep your choices."""
    link = components.parse_link(search)
    if not link:
        raise PreventUpdate
    sym = components.match_symbol(link.get("symbol"))
    return (sym or dash.no_update, link["model"] if link.get("model") in queries.models() else dash.no_update,
            link["horizon"] if link.get("horizon") in queries.horizons() else dash.no_update)


@dash.callback(
    Output("dc-body", "children"),
    Input("sym", "value"), Input("model", "value"), Input("horizon", "value"),
    Input("dc-stake", "value"), Input("dc-trend", "value"), Input("latest", "data"),
)
def body(sym, model, horizon, stake, trend_days, _marker):
    stake = float(stake) if stake and stake > 0 else float(config.STAKE_GBP)
    model, auto = queries.resolve_model(model, horizon, sym)
    if sym and not (model and horizon):
        # Bars exist but no forecasts (or no winning model) yet: still show the price chart.
        return html.Div([
            components.model_note(None, True, horizon, sym) if auto and horizon else
            components.empty("No forecasts in the database yet; they start with the forecaster. "
                             "Run stocks_forecast (run or backtest) to create forecasts."),
            *_trend_section(sym, trend_days),
        ])
    if not sym:
        return components.empty("No tickers in the database yet. Run the collector.")
    info = queries.symbol_info(sym)
    fc = queries.latest_forecast(sym, model, horizon)
    rec = queries.track_record(sym, model, horizon)
    v = queries.verdict(fc, rec)

    verdict_card = dbc.Alert(
        [html.H4(v["label"], className="alert-heading mb-1"), html.Div(v["why"]),
         html.Div(["Full track record and ranking of every model: ", dcc.Link("Models", href="/models"),
                   ". Replay a stake over past forecasts: ", dcc.Link("What if", href="/what-if"), "."],
                  className="small mt-2")],
        color=v["colour"],
    )
    tiles = []
    if fc:
        move = (fc["pred_close"] / fc["last_close"] - 1) * 100
        tiles += [
            components.tile("Last close", queries.price_text(fc["last_close"], info["currency"], fc["issued_at"][:10])),
            components.tile(f"Median at +{queries.horizon_label(horizon)}",
                            queries.price_text(fc["pred_close"], info["currency"], fc["issued_at"][:10]), f"{move:+.2f}%"),
            components.tile("Band q10 to q90",
                            f"{queries.gbp_price(fc['q10'], info['currency'], fc['issued_at'][:10]) or fc['q10']:,.2f} to "
                            f"{queries.gbp_price(fc['q90'], info['currency'], fc['issued_at'][:10]) or fc['q90']:,.2f}"
                            if fc["q10"] is not None else "n/a",
                            "pounds" if queries.gbp_rate(info["currency"]) else info["currency"]),
            components.tile("Chance it rises", components.pct(fc["p_up"], 0)),
            components.tile("Issued (UTC)", fc["issued_at"].replace("T", " ")[:16], f"v: {fc['model_version'] or 'n/a'}"),
        ]

    daily = queries.is_daily(horizon)
    chart = [
        html.H5(f"{info['ticker']}: recent prices and the forecast", className="mt-4"),
        components.info(
            "The line is the last three sessions of 5-minute closes. The dotted line runs from the "
            "price when the forecast was issued to the model's median at the target time; the bar is "
            "the model's 10th to 90th percentile range. A wide band means the model is unsure."
        ),
        dash.dcc.Graph(figure=_chart(sym, fc), config={"displayModeBar": False}),
    ]
    return html.Div(
        [
            components.model_note(model, auto, horizon, sym),
            verdict_card,
            # The answer first: what to do, when, how likely and for how much.
            html.H5(f"Trade idea for £{stake:g}") if fc else None,
            components.info(
                f"A buy (or short sale) at the price when the forecast was issued, closed at the target time. "
                f"Profits are net of an assumed {config.COST_BPS:g} bps trading cost. The chance of a gain is the "
                "model's own probability, not a guarantee, and it is only as good as the track record on Models. "
                "The cases come from the model's median and its 10th to 90th percentile band.",
                "About this idea") if fc else None,
            _trade_plan(fc, stake, info, horizon) if fc else None,
            # Then the evidence: the forecast numbers, the chart and the longer trend.
            html.H5("Forecast details", className="mt-4") if tiles else None,
            dbc.Row(tiles) if tiles else None,
            *(_trend_section(sym, trend_days, fc) if daily else chart + _trend_section(sym, trend_days)),
            html.H5("Recent forecasts", className="mt-3"),
            _history_table(queries.recent_forecasts(sym, model, horizon, 20)),
        ]
    )
