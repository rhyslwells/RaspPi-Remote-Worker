"""What if: replay a model's scored forecasts as trades of a stake you choose, over a time frame you choose."""

import dash
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, dcc, html

from stocks.collector import config
from stocks.dashboard import components, queries

dash.register_page(__name__, path="/what-if", name="What if", order=2)

ALL = "ALL"
FRAMES = [("Last day", 1), ("Last 3 days", 3), ("Last week", 7), ("Last 2 weeks", 14),
          ("Last month", 30), ("Last 3 months", 90), ("Last year", 365), ("All stored history", 0)]


def _control(label, child):
    return html.Div([html.Label(label, htmlFor=child.id, id=f"{child.id}-label", className="small text-muted me-2 mb-0"), child],
                    className="ctl d-flex align-items-center mb-2 me-4")


def layout(**_query):  # Dash passes the URL query string as keyword arguments; from_link reads it
    syms = queries.symbols()
    stock_opts = [{"label": "All stocks", "value": ALL}] + [
        {"label": f"{s['ticker']} ({s['exchange']})", "value": s["yahoo"],
         "search": f"{s['ticker']} {s['yahoo']}"} for s in syms]
    return html.Div(
        [
            html.Div(
                [
                    _control("Stock", dcc.Dropdown(id="w-sym", options=stock_opts, value=ALL, clearable=False,
                                                   persistence=True, persistence_type="local",
                                                   className="control-box",
                                                   maxHeight=components.DROPDOWN_HEIGHT)),
                    components.model_select("w-model", auto=True),
                    components.horizon_select("w-horizon"),
                    _control("Stake per trade (£)", dbc.Input(id="w-stake", type="number", min=1, step=1,
                                                              value=config.STAKE_GBP, debounce=True, persistence=True,
                                                              persistence_type="local", style={"width": "7rem"})),
                    _control("Time frame", dcc.Dropdown(id="w-frame", options=[{"label": name, "value": d}
                                                                              for name, d in FRAMES],
                                                       value=90, clearable=False, persistence=True,
                                                       persistence_type="local", className="control-box",
                                                       maxHeight=components.DROPDOWN_HEIGHT)),
                ],
                className="d-flex flex-wrap align-items-center",
            ),
            html.Div(id="w-body"),
        ]
    )


@dash.callback(
    Output("w-body", "children"),
    Input("w-sym", "value"), Input("w-model", "value"), Input("w-horizon", "value"),
    Input("w-stake", "value"), Input("w-frame", "value"), Input("latest", "data"),
)
def body(sym, model, horizon, stake, frame, _marker):
    if not horizon:
        return components.empty("No forecasts in the database yet, so there is nothing to replay. "
                                "Run stocks_forecast (run or backtest) to create forecasts.")
    model, auto = queries.resolve_model(model, horizon, None if sym == ALL else sym)
    if not model:
        return components.empty("No model chosen.") if not auto else html.Div(components.model_note(None, True, horizon))
    if not stake or stake <= 0:
        return components.empty("Enter a stake above zero.")
    sim = queries.stake_simulation(None if sym == ALL else sym, model, horizon, float(stake), frame or None)
    label = next((name for name, d in FRAMES if d == (frame or 0)), "this period").lower()
    if not sim:
        return components.empty(f"No scored forecasts for {model} in {label}. Try a longer time frame.")

    net, staked = sim["net"], sim["staked"]
    colour = "var(--bs-success-text-emphasis)" if net > 0 else "var(--bs-danger-text-emphasis)" if net < 0 else ""
    wins, n = sim["wins"], sim["n_trades"]
    tiles = [
        components.tile("Net result", components.money(net), f"after {config.COST_BPS / 100:g}% cost", colour),
        components.tile("Return on staked", components.pct(net / staked, 2) if staked else "n/a",
                        f"£{staked:,.0f} staked in total"),
        components.tile("Trades", str(n), f"{sim['n_no_trade']} no-trade calls skipped"),
        components.tile("Winning trades", f"{wins} of {n}" if n else "n/a",
                        components.pct(wins / n, 0) if n else ""),
        components.tile("Best / worst trade", f"{components.money(sim['best'])} / {components.money(sim['worst'])}"
                        if n else "n/a"),
        components.tile("Worst dip", components.money(-sim["max_drawdown"]), "peak to trough"),
    ]
    compare = [
        components.tile(f"{model}", components.money(net), "this model"),
        components.tile("Always long", components.money(sim["always_long"]),
                        "buying every window"),
        components.tile("Naive", components.money(sim["naive"]) if sim["naive"] is not None else "n/a",
                        "baseline model"),
    ]
    fig = go.Figure()
    for name, series in sim["curves"].items():
        fig.add_trace(go.Scatter(x=series.index, y=series.values, mode="lines", name=name,
                                 line=dict(dash="solid" if name == model else "dot")))
    fig = components.style(fig, 340, "cumulative net P&L (£)")
    components.now_line(fig, pd.Timestamp.now(tz="UTC"))
    where = "all stocks" if sym == ALL else queries.symbol_info(sym)["ticker"]
    first, last = sim["first"].replace("T", " ")[:16], sim["last"].replace("T", " ")[:16]
    return html.Div(
        [
            components.model_note(model, auto, horizon),
            html.H5(f"If you had staked £{stake:,.0f} on every {model} call for {where}, {label}", className="mt-2"),
            components.too_few(sim["n_scored"]),
            dbc.Row(tiles),
            html.H5("Against the alternatives", className="mt-2"),
            dbc.Row(compare),
            components.chart(fig, f"Cumulative net profit or loss over time for {where}: "
                             + "; ".join(f"{name} ends at {components.money(series.iloc[-1])}"
                                         for name, series in sim["curves"].items() if len(series)) + "."),
            components.info(
                f"Replays {sim['n_scored']} scored forecasts with targets from {first} to {last} (UTC), each as a "
                f"separate £{stake:,.0f} trade held to its target time, long or short as the model called it, "
                f"net of {config.COST_BPS / 100:g}% cost. No-trade calls stake nothing. Results scale in direct "
                "proportion to the stake. " + components.OVERLAP_NOTE + " If forecasts overlap, several trades "
                "are open at once, so the money tied up at any moment can exceed one stake. This is a "
                "simulation of the past, not a prediction.",
                "About this calculation",
            ),
        ]
    )
