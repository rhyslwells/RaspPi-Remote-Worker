"""Vintages: what a model said on an earlier day, what it says now, and which was closer to what happened.
Three views (compare two vintages, overlay the recent ones, one target date over time) on the stored forecast
paths; prices only, no trade suggestions. The scoring maths is in dashboard/vintages.py."""

from datetime import date, timedelta

import dash
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, dcc, html

from stocks.collector import config
from stocks.dashboard import components, queries, vintages

dash.register_page(__name__, path="/vintages", name="Vintages", order=4)

VIEWS = [{"label": "Compare two", "value": "compare"}, {"label": "Overlay recent", "value": "overlay"},
         {"label": "One target date", "value": "target"}]
RECENT = [3, 5, 7, 10, 14]
COLOURS = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf", "#8c564b", "#e377c2", "#7f7f7f",
           "#bcbd22", "#393b79", "#637939", "#8c6d31", "#843c39"]  # one per vintage (the most the page draws is 14)


INTRO = ("What retraining does to a forecast: how the line a model draws changes as new prices arrive. "
         "This is the machinery behind the Suggestions page, so a model that redraws its path every night is "
         "telling you how much to trust the call it makes tonight.")

CHOICES_HELP = """
A **vintage** is one forecast path: the line a model drew over the next 21 trading days, as it stood on one day.
Each is named by the day it was **issued** (the model had seen prices up to that close), with the day the model
was **trained** in brackets. A model can issue every day without being retrained.

- **Stock** and **Model.** *Winner (auto)* is the stock's assigned model, or if that has no stored vintages yet,
  the real model with the newest ones; a line under the choices says which. Pick a model to override it.
- **View.** *Compare two* draws the older and newer vintage below and scores them against each other.
  *Overlay recent* draws the last few together to show how much daily forecasts move.
  *One target date* follows the predicted price for a single future day as each new vintage is issued.
- **Older vintage** and **Newer vintage** (Compare two). Start on the latest and the one before; pick any two days,
  for example two weeks ago against now. The same one twice draws it alone.
- **Last** (Overlay recent). How many of the newest vintages to draw.
- **Target date** (One target date). Days that at least two vintages predicted, with how many did.

A box is greyed out when the chosen view does not use it.
"""

# Which choices each view uses (v-a, v-b, v-recent, v-target).
USES = {"compare": (True, True, False, False), "overlay": (False, False, True, False),
        "target": (False, False, False, True)}


def _control(label: str, component_id: str, **dropdown) -> html.Div:
    return html.Div(
        [html.Label(label, htmlFor=component_id, id=f"{component_id}-label", className="small text-muted me-2 mb-0"),
         dcc.Dropdown(id=component_id, clearable=False, className="control-box",
                      maxHeight=components.DROPDOWN_HEIGHT, **dropdown)],
        className="ctl d-flex align-items-center mb-2 me-4")


def layout(**_query):  # Dash passes the URL query string as keyword arguments
    return html.Div([
        components.controls_panel("vt", [
            components.ticker_select("v-sym"), components.model_select("v-model", auto=True),
            _control("View", "v-view", options=VIEWS, value="compare", persistence=True, persistence_type="local"),
            _control("Older vintage", "v-a", options=[]), _control("Newer vintage", "v-b", options=[]),
            _control("Last", "v-recent", options=[{"label": f"{n} vintages", "value": n} for n in RECENT], value=7),
            _control("Target date", "v-target", options=[]),
        ]),
        html.P(INTRO, className="small text-muted mb-2"),
        components.info(CHOICES_HELP, "What the choices do"),
        components.status_line("vt-status"),
        html.Div(id="vt-body"),
    ])


components.register_panel_toggle("vt")


def _day(issued_at: str) -> str:
    return issued_at[:10]


def _rgba(hexcolour: str, alpha: float) -> str:
    h = hexcolour.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def _rate(v, digits=2):
    return "n/a" if v is None else f"{v * 100:.{digits}f}%"


@dash.callback(Output("v-a", "disabled"), Output("v-b", "disabled"), Output("v-recent", "disabled"),
               Output("v-target", "disabled"), Input("v-view", "value"))
def unused_choices(view):
    """Grey out the boxes the chosen view does not use."""
    return tuple(not used for used in USES.get(view, USES["compare"]))


def resolve(sym, model):
    """(model to draw or None, is_auto, one line saying which model it is and why). "Winner (auto)" is the stock's
    assigned model, or failing that the model with the newest stored vintages, so the page opens on something."""
    if model != queries.AUTO_MODEL:
        return model, False, None
    pick = queries.vintage_auto(sym)
    if pick["why"] == "assigned":
        hold = queries.horizon_label("1d:" + str(pick["hold"]))
        line = (f"{pick['model']} is this stock's assigned model for {hold}, so that is the one shown. "
                "Pick another model to see its vintages instead.")
    elif pick["why"] == "available":
        line = (f"No assigned model has stored vintages for this stock yet, so this shows {pick['model']}, the model "
                "with the newest ones. Pick another model to see its vintages instead.")
    else:
        line = None
    return pick["model"], True, line


@dash.callback(Output("vt-toggle", "children"), Input("v-sym", "value"), Input("v-model", "value"),
               Input("v-view", "value"))
def panel_summary(sym, model, view):
    """The phone button names the current choices, so the page reads without opening it."""
    if not sym:
        return "Choose a stock"
    shown, is_auto, _ = resolve(sym, model)
    name = f"{shown} (winner)" if is_auto and shown else components.model_label(model)
    label = next((v["label"] for v in VIEWS if v["value"] == view), "")
    return " · ".join(p for p in (queries.symbol_info(sym)["ticker"], name, label) if p)


@dash.callback(Output("v-a", "options"), Output("v-a", "value"), Output("v-b", "options"), Output("v-b", "value"),
               Output("v-target", "options"), Output("v-target", "value"),
               Input("v-sym", "value"), Input("v-model", "value"))
def choices(sym, model):
    """The vintages (and target dates) stored for this stock and model. Defaults: the latest vintage against the
    one before, and the target date that the most vintages predicted."""
    model = resolve(sym, model)[0] if sym else None
    if not (sym and model):
        return [], None, [], None, [], None
    days = queries.vintage_days(sym, model)
    options = [{"label": f"{_day(d['issued_at'])} (trained {_day(d['trained_at'])[5:]})", "value": d["issued_at"]}
               for d in days]
    newest = days[0]["issued_at"] if days else None
    older = days[1]["issued_at"] if len(days) > 1 else newest
    targets = queries.vintage_target_dates(sym, model)
    top = max(targets, key=lambda t: (t["n"], t["target_date"]))["target_date"] if targets else None
    return (options, older, options, newest,
            [{"label": f"{t['target_date']} ({t['n']} vintages)", "value": t["target_date"]} for t in targets], top)


def _issued_for(view, sym, model, a, b, recent) -> list:
    """The issued_at values the chosen view draws, oldest first."""
    if view == "overlay":
        return sorted(d["issued_at"] for d in queries.vintage_days(sym, model, int(recent or 7)))
    return sorted({x for x in (a, b) if x})


def _paths_chart(scored: pd.DataFrame, closes: dict, currency: str) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=list(closes), y=list(closes.values()), mode="lines", name="Actual close",
                             line=dict(color="#263238", width=2.5)))
    for k, (issued, g) in enumerate(scored.groupby("issued_at")):
        colour = COLOURS[k % len(COLOURS)]
        p = vintages.band_path(g)
        name = f"Issued {_day(issued)}"
        fig.add_trace(go.Scatter(x=p["target_date"], y=p["q90"], mode="lines", line=dict(width=0), showlegend=False,
                                 hoverinfo="skip", legendgroup=issued))
        fig.add_trace(go.Scatter(x=p["target_date"], y=p["q10"], mode="lines", line=dict(width=0), fill="tonexty",
                                 fillcolor=_rgba(colour, 0.12), showlegend=False, hoverinfo="skip",
                                 legendgroup=issued))
        fig.add_trace(go.Scatter(x=p["target_date"], y=p["pred_close"], mode="lines", name=name, legendgroup=issued,
                                 line=dict(color=colour, width=1.8, dash="dot"),
                                 hovertemplate="%{x}: %{y:,.2f}<extra>" + name + "</extra>"))
        fig.add_trace(go.Scatter(x=[p["target_date"].iloc[0]], y=[p["pred_close"].iloc[0]], mode="markers",
                                 marker=dict(color=colour, size=9, symbol="diamond"), showlegend=False,
                                 legendgroup=issued, hovertemplate=name + ": %{y:,.2f}<extra></extra>"))
    fig = components.style(fig, 420, currency or "price")
    fig.update_layout(hovermode="closest", legend=dict(orientation="h", y=-0.25))
    return fig


def _lead_chart(scored: pd.DataFrame) -> go.Figure:
    lead = vintages.lead_errors(scored)
    fig = go.Figure()
    for k, issued in enumerate(lead.columns):
        s = lead[issued].dropna()
        if s.empty:
            continue
        fig.add_trace(go.Scatter(x=s.index, y=s.values * 100, mode="lines+markers", name=f"Issued {_day(issued)}",
                                 line=dict(color=COLOURS[k % len(COLOURS)]),
                                 hovertemplate="%{x} days ahead: %{y:.2f}%<extra></extra>"))
    fig = components.style(fig, 300, "average error (%)")
    fig.update_layout(hovermode="closest", xaxis_title="trading days ahead")
    fig.update_xaxes(nticks=None, dtick=2)
    return fig


def _summary_table(rows: list) -> dbc.Table:
    head = html.Thead(html.Tr([html.Th(h) for h in (
        "Issued", "Trained", "Points scored", "Average error", "Bias", "In band (aim 80%)", "Band width",
        "No-change error, same points", "Skill vs no change")]))
    body = []
    for r in rows:
        skill = "n/a" if r["skill"] is None else f"{r['skill']:+.0%}"
        body.append(html.Tr([
            html.Td(_day(r["issued_at"]) + ("" if r["source"] == "live" else " (rebuilt)")),
            html.Td(_day(r["trained_at"])), html.Td(str(r["n"])), html.Td(_rate(r["mae"])), html.Td(_rate(r["bias"])),
            html.Td(_rate(r["coverage"], 0)), html.Td(_rate(r["width"], 1)), html.Td(_rate(r["naive_mae"])),
            html.Td(dbc.Badge("too few", color="warning") if r["few"] else skill)],
            className="text-muted" if r["few"] else ""))
    return dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True,
                     className="mb-1")


def _target_view(sym: str, model: str, target: str, info: dict):
    paths = queries.vintage_for_target(sym, model, target)
    if paths.empty:
        return components.empty("No stored vintage predicted that date."), "No vintage for that date."
    actual = queries.closes_since(sym, target).get(target)
    fig = go.Figure()
    x = [_day(i) for i in paths["issued_at"]]
    fig.add_trace(go.Scatter(x=x, y=paths["q90"], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=x, y=paths["q10"], mode="lines", line=dict(width=0), fill="tonexty",
                             fillcolor=_rgba("#1f77b4", 0.15), name="q10 to q90 band", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=x, y=paths["pred_close"], mode="lines+markers", name="Predicted price",
                             line=dict(color="#1f77b4", width=2),
                             hovertemplate="issued %{x}: %{y:,.2f}<extra></extra>"))
    if actual is not None:
        fig.add_hline(y=actual, line=dict(color="#263238", width=2, dash="dash"),
                      annotation_text=f"Actual close {actual:,.2f}", annotation_position="top left")
    fig = components.style(fig, 360, info["currency"] or "price")
    fig.update_layout(hovermode="closest", xaxis_title="issue date")
    steps = ", ".join(f"{_day(i)} {p:,.2f}" for i, p in zip(paths["issued_at"], paths["pred_close"], strict=True))
    chart = components.chart(fig, f"Predicted price for {target} by issue date: {steps}"
                             + (f". Actual close {actual:,.2f}." if actual is not None else ". Not closed yet."))
    head = html.Thead(html.Tr([html.Th(h) for h in ("Issued", "Days ahead", "Trained", "Predicted", "Band",
                                                    "Error vs actual")]))
    body = []
    for _, r in paths.iterrows():
        err = "not closed yet" if actual is None else _rate(r["pred_close"] / actual - 1)
        body.append(html.Tr([html.Td(_day(r["issued_at"])), html.Td(str(r["step"])), html.Td(_day(r["trained_at"])),
                             html.Td(f"{r['pred_close']:,.2f}"), html.Td(f"{r['q10']:,.2f} to {r['q90']:,.2f}"),
                             html.Td(err)]))
    table = dbc.Table([head, html.Tbody(body)], size="sm", responsive=True, hover=True)
    note = (f"The actual close on {target} was {actual:,.2f}." if actual is not None
            else f"{target} has not closed yet, so nothing is scored.")
    return html.Div([
        html.H5(f"How the forecast for {target} changed", className="mt-3"),
        components.info(
            "Each point is one vintage's predicted price for the same day, plotted at its issue date; the shaded "
            "band is its q10 to q90 range. If the line settles as the date nears, retraining is converging; if it "
            "jumps about, the forecast is unstable. The dashed line is the actual close once the day has happened. "
            "Vintages issued closer to the date have seen more data, so they are expected to be nearer."),
        chart, html.P(note, className="small text-muted"), table]), f"{note} {len(paths)} vintages predicted it."


def _paths_view(view: str, sym: str, model: str, issued: list, info: dict):
    paths = queries.vintage_paths(sym, model, issued)
    if paths.empty:
        return _nothing_stored(sym, model, info), "No vintages."
    start = (date.fromisoformat(min(paths["issued_at"])[:10]) - timedelta(days=45)).isoformat()
    closes = queries.closes_since(sym, start)
    scored = vintages.score(paths, closes)
    dates = vintages.shared_dates(scored)
    rows = vintages.summary(scored, dates)
    said = vintages.verdict(rows) if view == "compare" else (
        f"{len(rows)} vintages overlaid; {len(dates)} target date{'s' if len(dates) != 1 else ''} covered by all of "
        "them and already closed.")
    first_gap = "" if dates else " Older vintages have closed days to score; the newest ones need a few more nights."
    return html.Div([
        html.H5(f"{info['ticker']}: forecast vintages against the actual price", className="mt-3"),
        components.info(
            "The dark line is the actual close. Each coloured dotted line is one vintage: the median path the model "
            "drew on its issue day (the diamond), with its q10 to q90 band shaded. As new closes arrive the dark "
            "line runs on into the forecast region, so every vintage still inside its horizon is checked live."),
        components.chart(_paths_chart(scored, closes, info["currency"]),
                         f"Actual closes for {info['ticker']} and {len(rows)} forecast vintages issued "
                         + ", ".join(_day(r["issued_at"]) for r in rows) + "."),
        html.H5("Which was closer", className="mt-4"),
        components.note(said + first_gap, "secondary", "py-2"),
        components.info(
            "Scored only on target dates that every vintage here predicted and that have closed "
            f"({len(dates)} so far). Average error is the mean of |forecast / actual - 1|; bias above 0 means it "
            "forecast too high; the no-change error is the same score for 'tomorrow equals the issue day's close' on "
            f"the same points, so a vintage only counts as good if its skill against it is above 0. Rows on fewer than "
            f"{config.VINTAGE_MIN_POINTS} points are greyed: a few days say little. 'Rebuilt' vintages were issued "
            "after the fact (a backtest or a catch-up), not on the day.", "How to read this table"),
        _summary_table(rows),
        html.H5("Error by lead time", className="mt-4"),
        components.info(
            "Average error at each number of trading days ahead, over each vintage's own closed days. Later vintages "
            "have seen more data and are usually better at short leads, which is expected and does not show the "
            "retrain helped. Compare the vintages at the same lead, not overall."),
        components.chart(_lead_chart(scored), "Average forecast error by trading days ahead for each vintage."),
    ]), said


@dash.callback(Output("vt-body", "children"), Output("vt-status", "children"),
               Input("v-sym", "value"), Input("v-model", "value"), Input("v-view", "value"), Input("v-a", "value"),
               Input("v-b", "value"), Input("v-recent", "value"), Input("v-target", "value"), Input("latest", "data"))
def body(sym, model, view, a, b, recent, target, _marker):
    """The page body, and one sentence for the hidden status line."""
    if not sym:
        return components.empty("No forecasts in the database yet."), ""
    shown, is_auto, line = resolve(sym, model)
    info = queries.symbol_info(sym)
    if not shown:  # Winner (auto) found no stored vintages for this stock at all
        return _nothing_stored(sym, None, info), "No vintages."
    if view == "target":
        if not target:
            children, said = components.empty("No target date has been predicted by two or more vintages yet."), ""
        else:
            children, said = _target_view(sym, shown, target, info)
    else:
        children, said = _paths_view(view, sym, shown, _issued_for(view, sym, shown, a, b, recent), info)
    return html.Div([html.Div(line, className="small text-muted mb-2") if line else None, children]), said


def _nothing_stored(sym: str, model, info: dict) -> html.Div:
    """The empty page: says what is missing, which models do have vintages for the stock, and how to fill it."""
    others = [m for m in queries.vintage_models(sym) if m != model]
    return html.Div([
        components.empty(f"No stored vintages for {info['ticker']}" + (f" and {model}" if model else "") + " yet."),
        html.P((f"Models with vintages for this stock: {', '.join(others)}. " if others else "")
               + "A vintage is saved each night by the forecast run (forecast.py run), so the first appears after "
               "its next run; forecast.py backtest and ag-backtest fill in earlier days.",
               className="small text-muted text-center"),
    ])
