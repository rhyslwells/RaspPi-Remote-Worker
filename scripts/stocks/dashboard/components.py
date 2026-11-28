"""Small shared UI pieces: stat tiles, selectors, empty-state message, chart defaults."""

import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import dcc, html

from stocks.collector import config
from stocks.dashboard import queries

DISCLAIMER = (
    "An experiment, not financial advice. Forecasts are model output with no guarantee, "
    "simulated trades ignore slippage, tax and your own circumstances, and past results do not "
    "predict future ones."
)
OVERLAP_NOTE = (
    "Forecasts issued closer together than their horizon overlap, so the effective number of "
    "independent samples is smaller than the count shown."
)


def _select(component_id: str, label: str, options, value, className="") -> html.Div:
    return html.Div(
        [
            html.Label(label, className="small text-muted me-2 mb-0"),
            dcc.Dropdown(
                id=component_id, options=options, value=value, clearable=False, searchable=True,
                persistence=True, persistence_type="local", className="control-box",
            ),
        ],
        className=f"ctl d-flex align-items-center {className}".strip(),
    )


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


def model_select(component_id: str = "model"):
    names = queries.models()
    options = [{"label": m, "value": m} for m in names]
    h = default_horizon()
    default = (queries.best_model(h) if h else None) or next(
        (m for m in names if m != "naive"), names[0] if names else None)
    return _select(component_id, "Model", options, default, "mb-2 me-4")


def horizon_select(component_id: str = "horizon"):
    hs = queries.horizons()
    options = [{"label": queries.horizon_label(h), "value": h} for h in hs]
    return _select(component_id, "Hold for", options, default_horizon(), "mb-2")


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
    return fig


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
                       font=dict(size=11, color="#78909c"))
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
    return dbc.Alert(
        f"Too few to judge: {n} scored forecasts (at least {config.MIN_SAMPLE} wanted). "
        "Treat every figure below as noise.",
        color="warning", className="py-2",
    )
