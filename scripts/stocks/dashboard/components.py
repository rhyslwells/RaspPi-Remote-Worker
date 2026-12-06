"""Small shared UI pieces: stat tiles, selectors, empty-state message, chart defaults."""

import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, State, dcc, html

from stocks.collector import config
from stocks.dashboard import queries

OVERLAP_NOTE = (
    "Forecasts issued closer together than their horizon overlap, so the effective number of "
    "independent samples is smaller than the count shown."
)


def _select(component_id: str, label: str, options, value, className="", persistence=True,
            placeholder=None) -> html.Div:
    # Nothing to choose from: show a greyed-out box saying so, and ignore any stale remembered pick.
    empty = not options
    return html.Div(
        [
            html.Label(label, htmlFor=component_id, id=f"{component_id}-label", className="small text-muted me-2 mb-0"),
            dcc.Dropdown(
                id=component_id, options=options, value=value, clearable=False, searchable=True,
                persistence=False if empty else persistence, persistence_type="local",
                className="control-box", disabled=empty, placeholder=placeholder or "Select...",
            ),
        ],
        className=f"ctl d-flex align-items-center {className}".strip(),
    )


def controls_panel(prefix: str, children, summary: str = "Change choices") -> html.Div:
    """
    The selectors of a page. On a phone they sit behind a one-line button that shows the current
    choices (set the button's text with a callback on ``{prefix}-toggle``), so the answer is on
    the first screen; from the md breakpoint up they are always shown (see style.css).
    """
    return html.Div(
        [
            dbc.Button(summary, id=f"{prefix}-toggle", n_clicks=0, color="light",
                       className="w-100 text-start border mb-2 d-md-none ctl-toggle"),  # aria-expanded: assets/a11y.js
            dbc.Collapse(html.Div(children, className="d-flex flex-wrap align-items-center"),
                         id=f"{prefix}-collapse", is_open=False, className="ctl-panel"),
        ]
    )


def register_panel_toggle(prefix: str) -> None:
    """Open or close the panel made by controls_panel(prefix, ...)."""
    @dash.callback(Output(f"{prefix}-collapse", "is_open"), Input(f"{prefix}-toggle", "n_clicks"),
                   State(f"{prefix}-collapse", "is_open"), prevent_initial_call=True)
    def _toggle(_n, is_open):
        return not is_open


def parse_link(search) -> dict:
    """Query string of a deep link as a dict of the first value of each key (?symbol=AAPL&horizon=1d:5)."""
    from urllib.parse import parse_qs
    return {k: v[0] for k, v in parse_qs((search or "").lstrip("?")).items() if v}


def match_symbol(text):
    """A watchlist symbol from either its Yahoo code (SHEL.L) or its short ticker (SHEL); None if unknown."""
    if not text:
        return None
    wanted = text.strip().upper()
    for s in queries.symbols():
        if wanted in (s["yahoo"].upper(), s["ticker"].upper()):
            return s["yahoo"]
    return None


def ticker_select(component_id: str = "sym"):
    syms = queries.symbols()
    options = [{"label": f"{s['ticker']} ({s['exchange']})", "value": s["yahoo"],
                "search": f"{s['ticker']} {s['yahoo']} {s['exchange']}"} for s in syms]
    return _select(component_id, "Stock", options, options[0]["value"] if options else None, "mb-2 me-4")


def default_horizon():
    """A couple of days ahead if there is one (this is about holding, not day trading)."""
    hs = queries.horizons()
    return "1d:2" if "1d:2" in hs else (hs[0] if hs else None)


def model_select(component_id: str = "model", auto: bool = False):
    """
    The model dropdown. With ``auto`` the first (and default) choice is "Winner (auto)": the page uses
    whichever model currently ranks first for the hold length (see queries.champion); naming a model
    overrides that. Without it (the Models page) the default is the winner, else the first real model.
    """
    names = queries.models()
    options = [{"label": m, "value": m} for m in names]
    if not names:
        # No forecasts yet. The "Winner" value stays so the page logic is unchanged, but the box
        # says what is going on instead of looking broken.
        if auto:
            return _select(component_id, "Model", [{"label": "No forecasts yet", "value": queries.AUTO_MODEL}],
                           queries.AUTO_MODEL, "mb-2 me-4", persistence=False)
        return _select(component_id, "Model", [], None, "mb-2 me-4", placeholder="No forecasts yet")
    if auto:
        # A new persistence key, so a model picked back when this was a plain list does not stick.
        return _select(component_id, "Model",
                       [{"label": "Winner (auto)", "value": queries.AUTO_MODEL}] + options,
                       queries.AUTO_MODEL, "mb-2 me-4", persistence="winner-v1")
    h = default_horizon()
    default = (queries.best_model(h) if h else None) or next(
        (m for m in names if m != "naive"), names[0] if names else None)
    return _select(component_id, "Model", options, default, "mb-2 me-4")


def model_label(value) -> str:
    """Short text for a model dropdown value (the phone summary button)."""
    return "Winner" if value == queries.AUTO_MODEL else str(value)


def model_note(model, is_auto: bool, horizon: str, symbol=None):
    """One line saying which model the page is using and, for the winner, why."""
    mine = queries.stock_champions(horizon).get(symbol) if is_auto and horizon and symbol else None
    if mine:
        return html.Div([html.Strong(mine["model"]), f" is this stock's assigned model for {queries.horizon_label(horizon)}: "
                         f"{money(mine['mean_pnl'] * config.STAKE_GBP, 3)} net per £{config.STAKE_GBP:g} trade over "
                         f"{mine['n_trades']} trades in the last {config.CHAMPION_STOCK_WINDOW_DAYS} days, holding the "
                         f"title since {mine['since'][:10]}. ", dcc.Link("Compare models", href="/models")],
                        className="small text-muted mb-2")
    if is_auto and horizon and symbol:
        return html.Div(["No model has shown forecasting skill on this stock for ", queries.horizon_label(horizon),
                         f" (a model must be closer than naive and than a constant-drift forecast, p<={config.CHAMPION_SKILL_P:g}, then make money after costs "
                         f"over {config.CHAMPION_STOCK_MIN_SAMPLE}+ trades in the last "
                         f"{config.CHAMPION_STOCK_WINDOW_DAYS} days and beat always-long), so naive (a hold) is shown. Pick a model to see its forecasts anyway. ",
                         dcc.Link("Compare models", href="/models")], className="small text-muted mb-2")
    c = queries.champion(horizon) if is_auto and horizon else None
    if not is_auto:
        return html.Div([html.Strong(model), " (chosen by you). ", dcc.Link("Compare models", href="/models"), "."],
                        className="small text-muted mb-2")
    if not c:
        return note(
            [html.Strong("No winning model yet. "),
             f"A model has to score at least {config.MIN_SAMPLE} trades over the last {config.CHAMPION_WINDOW_DAYS} days, "
             "average a profit after costs and beat both always-long and naive before it is used here. "
             "Until then nothing is suggested; pick a model yourself to see its forecasts anyway. ",
             dcc.Link("Models", href="/models"), "."], "warning", "py-2")
    r = c["row"]
    bits = [html.Strong(c["model"]), f" is the winner for {queries.horizon_label(horizon)}: "
            f"{money(r['mean_pnl'], 3)} net per trade over {r['n_trades']} trades in the last {c['days']} days. "]
    if c["narrow"]:
        bits.append(f"Narrow lead over {c['runner_up']}, so this could change at the next look. ")
    bits.append(dcc.Link("Compare models", href="/models"))
    return html.Div(bits, className="small text-muted mb-2")


def horizon_select(component_id: str = "horizon", default=None, persistence=True):
    hs = queries.horizons()
    options = [{"label": queries.horizon_label(h), "value": h} for h in hs]
    value = default if default in hs else default_horizon()
    return _select(component_id, "Hold for", options, value, "mb-2", persistence=persistence,
                   placeholder="No forecasts yet")


def note(children, color: str = "secondary", className: str = "") -> html.Div:
    """
    A coloured callout. dbc.Alert always adds role="alert" (and has no role prop), so a callout that
    changes with a control would be announced as an error every time; this is the same look with no role.
    Pair it with a status_line so a changed result is announced once, politely.
    """
    return html.Div(children, className=f"alert alert-{color} {className}".strip())


def status_line(component_id: str) -> html.Div:
    """Invisible live region: a page callback fills it with one short sentence when the result changes."""
    return html.Div(id=component_id, role="status", className="visually-hidden")


def tile(label: str, value: str, sub: str = "", colour: str = "") -> dbc.Col:
    return dbc.Col(
        dbc.Card(
            dbc.CardBody(
                [
                    html.Div(label, className="tile-label"),
                    html.Div(value, className="tile-value", style={"color": colour} if colour else {}),
                    html.Div(sub, className="tile-sub"),
                ]
            ),
            className="h-100",
        ),
        xs=6, md=4, lg=True, className="mb-3",
    )


def empty(message: str) -> html.Div:
    return html.Div(message, className="text-muted p-4 text-center")


def info(markdown: str, summary: str = "About this chart") -> html.Details:
    return html.Details(
        [html.Summary(summary), dcc.Markdown(markdown, className="info-body")],
        className="info-box mb-2",
    )


def style(fig: go.Figure, height: int = 380, ytitle: str = "") -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=height,
        margin=dict(l=44, r=10, t=26, b=36),
        legend=dict(orientation="h", y=-0.2),
        yaxis_title=ytitle,
        hovermode="x unified",
        font=dict(size=12),
    )
    # Few, level date labels: Plotly rotates a crowded axis at phone width and the labels run into the legend.
    fig.update_xaxes(nticks=4, tickangle=0)
    return fig


def chart(fig: go.Figure, description: str) -> html.Div:
    """A chart plus a plain-text description of what it shows, for people who cannot see the picture."""
    return html.Div([dcc.Graph(figure=fig, config={"displayModeBar": False}),
                     html.P(description, className="visually-hidden")])


def now_line(fig: go.Figure, x, until=None) -> go.Figure:
    """
    Mark "now" on a time axis: a vertical line at ``x`` with the past to its left. When
    ``until`` is given, the stretch from now to there is tinted as forecast territory.
    Drawn with shapes in paper coordinates so it works on date and category axes.
    """
    if until is not None:
        fig.add_shape(type="rect", x0=x, x1=until, y0=0, y1=1, xref="x", yref="paper", layer="below",
                      fillcolor="rgba(120,144,156,0.12)", line_width=0)
    fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=1, xref="x", yref="paper",
                  line=dict(color="#78909c", width=1.5, dash="dash"))
    fig.add_annotation(x=x, y=1, xref="x", yref="paper", text="Now", showarrow=False, yanchor="bottom",
                       font=dict(size=11, color="#5f7480"))
    return fig


def hide_gaps(fig: go.Figure, exchange: str) -> go.Figure:
    """Remove weekends and the overnight gap from a time axis."""
    open_h, close_h = config.SESSIONS.get(exchange, (0, 24))
    breaks = [dict(bounds=["sat", "mon"])]
    if (open_h, close_h) != (0, 24):
        breaks.append(dict(pattern="hour", bounds=[close_h, open_h]))
    fig.update_xaxes(rangebreaks=breaks)
    return fig


def fmt(value, digits: int = 1, suffix: str = "") -> str:
    return "n/a" if value is None else f"{value:,.{digits}f}{suffix}"


def money(value, digits: int = 2) -> str:
    return "n/a" if value is None else f"{'-' if value < 0 else '+'}£{abs(value):,.{digits}f}"


def pct(value, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value * 100:.{digits}f}%"


def too_few(n: int):
    """Warning shown wherever a number rests on fewer scored forecasts than MIN_SAMPLE."""
    if n >= config.MIN_SAMPLE:
        return None
    return note(
        f"Too few to judge: {n} scored forecasts (at least {config.MIN_SAMPLE} wanted). "
        "Treat every figure below as noise.",
        "warning", "py-2",
    )
