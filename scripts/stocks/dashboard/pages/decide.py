"""Decide: pick a stock, a model and a horizon; see the latest forecast, what a stake would do at
its low, middle and high outcome, the bigger-picture price trend and the recent calls. How well
the model has done overall lives on Models; replaying a stake over the past on What if."""

from datetime import datetime

import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, dcc, html
from dash.exceptions import PreventUpdate

from stocks.collector import config
from stocks.dashboard import charts, components, decision, queries

dash.register_page(__name__, path="/decide", name="Decide", order=1)

TRENDS = [("30 days", 30), ("90 days", 90), ("6 months", 180), ("1 year", 365)]

ABOUT = (
    "**What this page is.** One stock at a time: what its model says now, what a stake would make at the "
    "model's low, middle and high outcome, the price history behind it, and the calls it has made recently.\n\n"
    "**How to use it.** Set the stock, model and hold length in the choices above (on a phone they are behind "
    "the button). *Winner (auto)* uses whichever model has earned that stock for that hold length, which is "
    "what the Suggestions page follows; naming a model overrides it and shows that model's forecasts even if "
    "it has no record here. The coloured card at the top is a verdict on the *evidence* behind the forecast, "
    "not a promise about the trade.\n\n"
    "**What is not here.** Ranking every model is the Models page, replaying a stake over past forecasts is "
    "What if, and the words used here are on the FAQ page. None of it is financial advice."
)

HISTORY_ABOUT = (
    "**What this is.** The last 20 forecasts for this stock, model and hold length, newest first, including "
    "ones whose target day has not arrived yet (pending).\n\n"
    "**The columns.** *Call* is what the model said (long, short or no trade) and the model that said it. "
    "*Predicted* is its middle forecast and *Band* its 10th to 90th percentile range. *Actual* is the close on "
    "the target day. *Result* is whether the direction was right, which is not the same as making money. "
    "*Net P&L* is a single stake's outcome after costs.\n\n"
    "**Why.** On the days this forecast was the suggestion, *Why* opens the reason in a few lines: the move "
    "the model expected and its range, the chance of a rise, how much closer than naive its forecasts have "
    f"been, and what it has made per trade over the last {config.CHAMPION_STOCK_WINDOW_DAYS} days against "
    "always-long. *Walk-forward replay* under it means the row was rebuilt from what was known that day "
    "rather than recorded live.\n\n"
    "**How to read it.** A run of hits means little: daily moves are close to random and twenty forecasts is "
    "noise. Neighbouring rows overlap in time as well, so they are not independent tries."
)


def layout(**_query):  # Dash passes the URL query string as keyword arguments; from_link reads it
    return html.Div(
        [
            components.controls_panel("dc", [
                components.ticker_select(), components.model_select(auto=True), components.horizon_select(),
                html.Div(
                    [html.Label("Stake (£)", htmlFor="dc-stake", id="dc-stake-label", className="small text-muted me-2 mb-0"),
                     dbc.Input(id="dc-stake", type="number", min=1, step=1, value=config.STAKE_GBP, debounce=True,
                               persistence=True, persistence_type="local", style={"width": "7rem"})],
                    className="ctl d-flex align-items-center mb-2 ms-md-4",
                ),
                html.Div(
                    [html.Label("Trend window", htmlFor="dc-trend", id="dc-trend-label", className="small text-muted me-2 mb-0"),
                     dcc.Dropdown(id="dc-trend", options=[{"label": name, "value": d} for name, d in TRENDS],
                                  value=90, clearable=False, persistence=True, persistence_type="local",
                                  className="control-box", maxHeight=components.DROPDOWN_HEIGHT)],
                    className="ctl d-flex align-items-center mb-2 ms-md-4",
                ),
            ]),
            components.info(ABOUT, "What this page is for"),
            components.status_line("dc-status"),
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


def _add_forecast(fig, fc, x0, x1, hover: str):
    """Draw a forecast on a price chart: the dotted median line from the entry (x0) to the target (x1),
    and the q10 to q90 range as an error bar on the target when the forecast has one."""
    colour = {"long": charts.UP, "short": charts.DOWN}.get(fc["direction"], charts.REFERENCE)
    fig.add_trace(go.Scatter(x=[x0, x1], y=[fc["last_close"], fc["pred_close"]], mode="lines+markers",
                             name="Forecast (median, q10 to q90)", line=dict(color=colour, dash="dot"),
                             marker=dict(size=[4, 10]), hovertemplate=hover))
    if fc["q10"] is not None and fc["q90"] is not None:
        fig.add_trace(go.Scatter(
            x=[x1], y=[fc["pred_close"]], mode="markers", showlegend=False, hoverinfo="skip",
            marker=dict(size=1, color=colour),
            error_y=dict(type="data", symmetric=False, array=[fc["q90"] - fc["pred_close"]],
                         arrayminus=[fc["pred_close"] - fc["q10"]], color=colour, thickness=2, width=8)))


def _date_ticks(dates, count: int = 4):
    """
    Evenly spaced tick values on a category axis of ISO dates, with short labels ("08 Sep"; the heading says
    how far back the chart goes). Plotly's own choice, "2026-09-08", is about 75px wide, so four of them touch
    at phone width and overlap at 320px.
    """
    last = len(dates) - 1
    picks = sorted({round(i * last / (count - 1)) for i in range(count)})
    values = [dates[i] for i in picks]
    return values, [datetime.strptime(v, "%Y-%m-%d").strftime("%d %b") for v in values]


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
                             line=dict(color=charts.SERIES[0], width=2)))
    fig.add_trace(go.Scatter(x=df["date"], y=df["ma"], mode="lines", name="5-day average",
                             line=dict(color=charts.SERIES[1], width=2)))
    fig.add_trace(go.Scatter(x=df["date"], y=df["fitted"], mode="lines", name="Fitted trend",
                             line=dict(color=charts.REFERENCE, dash="dot", width=2)))
    tick_vals, tick_text = _date_ticks(list(df["date"]))
    fig.update_xaxes(type="category", tickmode="array", tickvals=tick_vals, ticktext=tick_text, tickangle=0)
    until = None
    if fc is not None:
        d0 = queries.to_local(fc["issued_at"], info["tz"]).date().isoformat()
        until = queries.to_local(fc["target_ts"], info["tz"]).date().isoformat()
        _add_forecast(fig, fc, d0, until, "%{x}: %{y:.2f}<extra></extra>")
    components.now_line(fig, df["date"].iloc[-1], until)
    fig = components.style(fig, 300, info["currency"] or "price")
    up = t["change"] >= 0
    tiles = [
        components.tile(f"Change over {t['n']} sessions", f"{t['change'] * 100:+.1f}%",
                        f"{t['first']:,.2f} to {t['last']:,.2f}", "var(--bs-success-text-emphasis)" if up else "var(--bs-danger-text-emphasis)"),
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
                        "happened, to give the forecast context. It is not a forecast, and trends "
                        "fitted to a few weeks of data often reverse." + (
                            " The dotted line runs from the close when the forecast was issued to the model's median "
                            "at the target date; the bar is its 10th to 90th percentile range." if fc is not None else ""),
                        "About this section"),
        dbc.Row(tiles),
        components.chart(fig, f"Daily closing price for {info['ticker']} over the last {days} days: "
                              f"{t['change'] * 100:+.1f}% from {t['first']:,.2f} to {t['last']:,.2f}, with a 5-day "
                              "average and a fitted trend line."
                              + (f" The forecast runs from {fc['last_close']:,.2f} to {fc['pred_close']:,.2f}."
                                 if fc is not None else "")),
    ]


def _trade_plan(fc, stake, info, horizon):
    """The forecast as a trade: buy now, sell by the target time, how likely and how much."""
    idea = decision.trade_idea(fc, stake)
    tz = info["tz"]
    t_in, t_out = queries.to_local(fc["issued_at"], tz), queries.to_local(fc["target_ts"], tz)
    when_in, when_out = f"{t_in:%a %d %b}", f"{t_out:%a %d %b}"
    cur = info["currency"]
    expired = queries.minutes_since(fc["target_ts"])
    stale = (components.note(f"This forecast's target ({when_out}) has passed. "
                             "Wait for the next forecast before acting.", "secondary", "py-2")
             if expired is not None and expired > 0 else None)
    if idea is None:
        move = (fc["pred_close"] / fc["last_close"] - 1) * 100
        return html.Div([
            stale,
            components.note([html.H5("No trade suggested", className="alert-heading mb-1"),
                             html.Div(f"The median move to {when_out} is {move:+.2f}%, inside the "
                                      f"{config.DIRECTION_THRESHOLD_BPS / 100:g}% threshold, so the model sees nothing "
                                      f"worth the {config.COST_BPS / 100:g}% cost of trading.")], "secondary"),
        ])
    close = "sell" if idea["sign"] == 1 else "buy back"
    conf = components.pct(idea["p_win"], 0)
    day = fc["issued_at"][:10]
    rows = idea["cases"]
    head = html.Thead(html.Tr([html.Th(h) for h in
                               ("If it goes", f"Price at {when_out}", "Move", f"Profit on £{stake:g}")]))
    body = html.Tbody([
        html.Tr([html.Td(r["case"]), html.Td(queries.price_text(r["price"], cur, day)), html.Td(f"{r['move'] * 100:+.2f}%"),
                 html.Td(components.money(r["pnl"]), className="text-success-emphasis" if r["pnl"] > 0 else "text-danger-emphasis")])
        for r in rows
    ])
    steps = dbc.Row([
        components.tile(f"1. {idea['action']} now", queries.price_text(idea["entry"], cur, day), when_in),
        components.tile(f"2. {close.capitalize()} by", when_out, f"hold {queries.horizon_label(horizon)}"),
        components.tile("Chance of a gain", conf, "price on the right side of entry"),
        components.tile("Expected profit", components.money(rows[1]["pnl"]) if len(rows) > 1 else "n/a",
                        f"on £{stake:g}, after {components.money(-idea['cost'])[1:]} cost"),
    ])
    return html.Div([
        stale,
        steps,
        dbc.Table([head, body], size="sm", className="mb-1"),
    ])


def _reason(r):
    """Why a forecast was the suggestion, as a closed detail: a few short lines, and for a hold what a buy
    would have made. None when the forecast was never the suggestion."""
    bullets = decision.reason_bullets(r)
    if not bullets:
        return None
    items = [html.Li(b) for b in bullets]
    if r["action"] == "hold" and r["status"] == "no_trade" and r.get("buy_would_have") is not None:
        items.append(html.Li(f"a buy: {components.money(r['buy_would_have'])}", className="fw-bold"))
    tag = dcc.Link("walk-forward replay", href="/faq") if r.get("source") == "replay" else "live"
    return html.Details([html.Summary(f"Why {r['action']}"),
                         html.Ul(items, className="fc-why"),
                         html.Div(tag, className="text-muted")], className="small mt-1")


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
                                     className="text-success-emphasis" if r["direction_hit"] else "text-danger-emphasis"))
            pnl = components.money(r["pnl_gbp"]) if r["pnl_gbp"] is not None else ""
        band = f"{r['q10']:,.2f} to {r['q90']:,.2f}" if r["q10"] is not None else ""
        cards.append(dbc.Card(dbc.CardBody([
            html.Div([html.Span(r["issued_at"][:10], className="small text-muted"),
                      html.Span(result)], className="fc-head"),
            html.Div([html.Strong(r["direction"].capitalize()), html.Span(f" · {r['model']}", className="text-muted"),
                      html.Span(f" predicted {r['pred_close']:,.2f}"
                                + ("" if actual == "pending" else f", actual {actual}"))]),
            html.Div(f"band {band}", className="small text-muted") if band else None,
            html.Div(pnl, className="fw-bold " + ("text-success-emphasis" if r.get("pnl_gbp") and r["pnl_gbp"] > 0
                                                  else "text-danger-emphasis")) if pnl else None,
            _reason(r),
        ], className="py-2"), className="mb-2 fc-card"))
        body.append(html.Tr([html.Td(r["issued_at"].replace("T", " ")[:16]),
                             html.Td([f"{r['direction']} ", html.Span(r["model"], className="text-muted small"),
                                      _reason(r)]),
                             html.Td(f"{r['pred_close']:,.2f}"), html.Td(band), html.Td(actual),
                             html.Td(result), html.Td(pnl)]))
    return components.cards_or_table(cards, dbc.Table([head, html.Tbody(body)], size="sm", responsive=True))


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
    Output("dc-body", "children"), Output("dc-status", "children"),
    Input("sym", "value"), Input("model", "value"), Input("horizon", "value"),
    Input("dc-stake", "value"), Input("dc-trend", "value"), Input("latest", "data"),
)
def body(sym, model, horizon, stake, trend_days, _marker):
    """The page body, and the one sentence for the hidden status line (the verdict, when there is one)."""
    stake = float(stake) if stake and stake > 0 else float(config.STAKE_GBP)
    model, auto = queries.resolve_model(model, horizon, sym)
    if sym and not (model and horizon):
        # Bars exist but no forecasts (or no winning model) yet: still show the price chart.
        return html.Div([
            components.model_note(None, True, horizon, sym) if auto and horizon else
            components.empty("No forecasts in the database yet; they start with the forecaster. "
                             "Run stocks_forecast (run or backtest) to create forecasts."),
            *_trend_section(sym, trend_days),
        ]), "No forecast to show for this choice."
    if not sym:
        return components.empty("No tickers in the database yet. Run the collector."), ""
    info = queries.symbol_info(sym)
    fc = queries.latest_forecast(sym, model, horizon)
    rec = queries.track_record(sym, model, horizon)
    v = decision.verdict(fc, rec)

    verdict_card = components.note(
        [html.H4(v["label"], className="alert-heading mb-1"), html.Div(v["why"]),
         html.Div(["Full track record and ranking of every model: ", dcc.Link("Models", href="/models"),
                   ". Replay a stake over past forecasts: ", dcc.Link("What if", href="/what-if"), "."],
                  className="small mt-2")],
        v["colour"],
    )
    # The entry price, median, band and chance of a gain are all in the trade idea above, so the only
    # thing left to say about the forecast itself is when it was issued and by which model version.
    issued = (html.Div(f"Forecast issued {fc['issued_at'].replace('T', ' ')[:16]} UTC · model version "
                       f"{fc['model_version'] or 'n/a'}", className="small text-muted mb-2") if fc else None)

    return html.Div(
        [
            components.model_note(model, auto, horizon, sym),
            verdict_card,
            # The answer first: what to do, when, how likely and for how much.
            html.H5(f"Trade idea for £{stake:g}") if fc else None,
            components.info(
                f"A buy (or short sale) at the price when the forecast was issued, closed at the target time. "
                f"Profits are net of an assumed {config.COST_BPS / 100:g}% trading cost. The chance of a gain is the "
                "model's own probability, not a guarantee, and it is only as good as the track record on Models. "
                "The cases come from the model's median and its 10th to 90th percentile band. See the FAQ for terms.",
                "About this idea") if fc else None,
            _trade_plan(fc, stake, info, horizon) if fc else None,
            issued,
            # Then the evidence: the daily chart with the forecast on it.
            *_trend_section(sym, trend_days, fc),
            html.H5("Recent forecasts", className="mt-3"),
            components.info(HISTORY_ABOUT, "How to read this"),
            _history_table(queries.recent_forecasts(sym, model, horizon, 20, auto=auto)),
        ]
    ), f"{info['ticker']}: {v['label']}. {v['why']}"
