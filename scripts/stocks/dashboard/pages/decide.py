"""Decide: pick a stock, a model and a horizon; see its latest forecast, what it would have
done on a stake, and how that model's past forecasts for this stock actually scored."""

import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, html

from stocks.collector import config
from stocks.dashboard import components, queries

dash.register_page(__name__, path="/", name="Decide", order=0)


def layout():
    return html.Div(
        [
            html.Div(
                [components.ticker_select(), components.model_select(), components.horizon_select()],
                className="d-flex flex-wrap align-items-center",
            ),
            html.Div(id="dc-body"),
        ]
    )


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
    return components.style(fig, 360, info["currency"] or "price")


def _scenario_table(fc):
    rows = queries.scenarios(fc)
    if not rows:
        return components.empty("This forecast has no q10/q90 band.")
    head = html.Thead(html.Tr([html.Th(h) for h in
                               ("Outcome", "Price", "Move", f"Long £{config.STAKE_GBP:g}", f"Short £{config.STAKE_GBP:g}")]))
    body = html.Tbody([
        html.Tr([
            html.Td(r["case"]), html.Td(f"{r['price']:,.2f}"), html.Td(f"{r['move'] * 100:+.2f}%"),
            html.Td(components.money(r["long"]), className="text-success" if r["long"] > 0 else "text-danger"),
            html.Td(components.money(r["short"]), className="text-success" if r["short"] > 0 else "text-danger"),
        ]) for r in rows
    ])
    return dbc.Table([head, body], size="sm", className="mb-1")


def _history_table(rows):
    if not rows:
        return components.empty("No forecasts yet.")
    head = html.Thead(html.Tr([html.Th(h) for h in
                               ("Issued (UTC)", "Call", "Predicted", "Band", "Actual", "Result", "Net P&L")]))
    body = []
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
        body.append(html.Tr([html.Td(r["issued_at"].replace("T", " ")[:16]), html.Td(r["direction"]),
                             html.Td(f"{r['pred_close']:,.2f}"), html.Td(band), html.Td(actual),
                             html.Td(result), html.Td(pnl)]))
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True)


@dash.callback(
    Output("dc-body", "children"),
    Input("sym", "value"), Input("model", "value"), Input("horizon", "value"), Input("latest", "data"),
)
def body(sym, model, horizon, _marker):
    if sym and not (model and horizon):
        # Bars exist but no forecasts yet: still show the price chart.
        return html.Div([
            components.empty("No forecasts in the database yet; they start with the forecaster. "
                             "Run python debug_stocks.py --demo to see the forecast panels filled."),
            html.H5(f"{queries.symbol_info(sym)['ticker']}: recent prices"),
            dash.dcc.Graph(figure=_chart(sym, None), config={"displayModeBar": False}),
        ])
    if not sym:
        return components.empty("No tickers in the database yet. Run the collector.")
    info = queries.symbol_info(sym)
    fc = queries.latest_forecast(sym, model, horizon)
    rec = queries.track_record(sym, model, horizon)
    v = queries.verdict(fc, rec)

    verdict_card = dbc.Alert(
        [html.H4(v["label"], className="alert-heading mb-1"), html.Div(v["why"])], color=v["colour"],
    )
    tiles = []
    if fc:
        move = (fc["pred_close"] / fc["last_close"] - 1) * 100
        tiles += [
            components.tile("Last close", f"{fc['last_close']:,.2f}", info["currency"]),
            components.tile(f"Median at +{queries.horizon_label(horizon)}", f"{fc['pred_close']:,.2f}", f"{move:+.2f}%"),
            components.tile("Band q10 to q90",
                            f"{fc['q10']:,.2f} to {fc['q90']:,.2f}" if fc["q10"] is not None else "n/a"),
            components.tile("Chance it rises", components.pct(fc["p_up"], 0)),
            components.tile("Issued (UTC)", fc["issued_at"].replace("T", " ")[:16], f"v: {fc['model_version'] or 'n/a'}"),
        ]

    track = [
        components.tile("Scored forecasts", str(rec["n_scored"]), f"{rec['n_no_trade']} no-trade"),
        components.tile("Hit rate", components.pct(rec["hit_rate"], 0),
                        f"95% range {components.pct(rec['hit_lo'], 0)} to {components.pct(rec['hit_hi'], 0)}"
                        if rec["hit_lo"] is not None else "no trades yet"),
        components.tile("Net P&L per trade", components.money(rec["mean_pnl"], 3),
                        f"total {components.money(rec['total_pnl'])}"),
        components.tile("Always-long per window", components.money(rec["mean_long"], 3), "same windows"),
        components.tile("Band coverage", components.pct(rec["coverage"], 0), "expect about 80%"),
    ]

    curves = queries.equity_curves(sym, model, horizon)
    fig = go.Figure()
    for name, series in curves.items():
        fig.add_trace(go.Scatter(x=series.index, y=series.values, mode="lines", name=name,
                                 line=dict(dash="dot" if name != model else "solid")))
    fig = components.style(fig, 300, "cumulative net P&L (£)")

    return html.Div(
        [
            verdict_card,
            dbc.Row(tiles) if tiles else None,
            html.H5(f"{info['ticker']}: recent prices and the forecast"),
            components.info(
                "The line is the last three sessions of 5-minute closes. The dotted line runs from the "
                "price when the forecast was issued to the model's median at the target time; the bar is "
                "the model's 10th to 90th percentile range. A wide band means the model is unsure."
            ),
            dash.dcc.Graph(figure=_chart(sym, fc), config={"displayModeBar": False}),
            html.H5(f"If you had staked £{config.STAKE_GBP:g}", className="mt-3") if fc else None,
            components.info(
                f"Net of an assumed trading cost of {config.COST_BPS:g} basis points. Long profits when the price "
                "rises, short when it falls. This is the model's own range of outcomes, not a promise."
            ) if fc else None,
            _scenario_table(fc) if fc else None,
            html.H5(f"How {model} has done on {info['ticker']}", className="mt-4"),
            components.too_few(rec["n_scored"]),
            dbc.Row(track),
            components.info(components.OVERLAP_NOTE + " Hit rate excludes no-trade calls. P&L is a simulated trade "
                            "held to the target time.", "About these numbers"),
            dash.dcc.Graph(figure=fig, config={"displayModeBar": False}) if curves else
            components.empty("Nothing scored yet for this combination."),
            html.H5("Recent forecasts", className="mt-3"),
            _history_table(queries.recent_forecasts(sym, model, horizon, 20)),
        ]
    )
