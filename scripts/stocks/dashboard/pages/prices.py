"""Prices: the collected bars for one stock (works as soon as the collector has run)."""

import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, dcc, html
from plotly.subplots import make_subplots

from stocks.dashboard import components, queries

dash.register_page(__name__, path="/prices", name="Prices", order=2)


def layout():
    return html.Div(
        [
            html.Div(
                [
                    components.ticker_select("p-sym"),
                    html.Div(
                        [html.Label("Days", className="small text-muted me-2 mb-0"),
                         dcc.Dropdown(id="p-days", options=[{"label": f"{d} days", "value": d} for d in (2, 5, 10, 30)],
                                      value=5, clearable=False, className="control-box")],
                        className="d-flex align-items-center mb-2",
                    ),
                ],
                className="d-flex flex-wrap align-items-center",
            ),
            html.Div(id="pr-body"),
        ]
    )


@dash.callback(Output("pr-body", "children"), Input("p-sym", "value"), Input("p-days", "value"), Input("latest", "data"))
def body(sym, days, _marker):
    if not sym:
        return components.empty("No tickers in the database yet. Run the collector.")
    info = queries.symbol_info(sym)
    bars = queries.bars_5m(sym, days or 5)
    if bars.empty:
        return components.empty(f"No 5-minute bars for {sym} in the last {days} days.")
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.75, 0.25], vertical_spacing=0.03)
    fig.add_trace(go.Candlestick(x=bars["local"], open=bars["open"], high=bars["high"], low=bars["low"],
                                 close=bars["close"], name="5m", showlegend=False), row=1, col=1)
    fig.add_trace(go.Bar(x=bars["local"], y=bars["volume"], name="Volume", marker_color="#90a4ae",
                         showlegend=False), row=2, col=1)
    fig.update_layout(xaxis_rangeslider_visible=False)
    components.hide_gaps(fig, info["exchange"])
    components.style(fig, 520)
    last = bars.iloc[-1]
    first_day = bars[bars["local"].dt.date == bars["local"].dt.date.iloc[-1]]
    day_move = (last["close"] / first_day.iloc[0]["open"] - 1) * 100
    tiles = [
        components.tile("Last close", f"{last['close']:,.2f}", f"{info['currency']} at {last['local']:%a %H:%M} local"),
        components.tile("Latest session", f"{day_move:+.2f}%", "open to last bar"),
        components.tile("Bars shown", str(len(bars)), f"{info['exchange']}, {info['tz']}"),
    ]
    return html.Div([
        dbc.Row(tiles),
        components.info("5-minute candles in exchange local time, weekends and overnight gaps removed. "
                        "Prices are raw as Yahoo returns them; London lines are in pence (GBp).", "About this chart"),
        dcc.Graph(figure=fig, config={"displayModeBar": False}),
    ])
