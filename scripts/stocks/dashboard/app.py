#!/usr/bin/env python3
"""
Stocks dashboard (Dash). Read-only: it only ever opens stocks.db with mode=ro.

Local test:
    python debug_stocks.py          (from the repo root; hot reload, demo data if no real data)

On the Pi it is meant to be served by gunicorn (``stocks.dashboard.app:server``),
never by the development server below. The service itself is not set up yet.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import dash_bootstrap_components as dbc  # noqa: E402
from dash import Dash, Input, Output, State, dcc, html, no_update, page_container, page_registry  # noqa: E402
from dash.exceptions import PreventUpdate  # noqa: E402

from stocks.collector import db  # noqa: E402
from stocks.dashboard import components, queries  # noqa: E402

HERE = Path(__file__).resolve().parent

app = Dash(
    __name__,
    use_pages=True,
    pages_folder=str(HERE / "pages"),
    assets_folder=str(HERE / "assets"),
    external_stylesheets=[dbc.themes.FLATLY],
    title="Stocks",
    suppress_callback_exceptions=True,
    meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1"}],
)
server = app.server  # gunicorn entry point


def _navbar():
    links = [
        dbc.NavLink(p["name"], href=p["path"], active="exact")
        for p in sorted(page_registry.values(), key=lambda p: p["order"])
    ]
    return dbc.Navbar(
        dbc.Container(
            [
                dbc.NavbarBrand("Stocks", href="/"),
                dbc.Nav(links, navbar=True, className="me-auto flex-wrap"),
                html.Div(
                    [
                        html.Span(id="freshness", className="me-3 small"),
                        dbc.Switch(
                            id="dark-mode", label="Dark mode", value=False, persistence=True,
                            persistence_type="local", className="mb-0",
                        ),
                    ],
                    className="d-flex align-items-center flex-wrap gap-2",
                ),
            ],
            fluid=True, className="flex-wrap",
        ),
        color=None, className="border-bottom mb-3 bg-body-tertiary",
    )


def _demo_banner():
    if "demo" in Path(db.DB_PATH).name:
        return dbc.Alert("DEMO DATA: synthetic prices and forecasts, for testing the page only.",
                         color="info", className="py-1 text-center")
    return None


def serve_layout():
    if not queries.database_available():
        body = dbc.Alert(
            f"No database found at {db.DB_PATH}. Run the collector or seed_demo.py.", color="warning"
        )
    else:
        body = page_container
    return html.Div(
        [
            dcc.Location(id="url"),
            dcc.Store(id="latest"),
            dcc.Store(id="theme-applied"),
            dcc.Interval(id="tick", interval=60_000),
            _navbar(),
            dbc.Container([_demo_banner(), body], fluid=True),
            dbc.Container(html.Div(components.DISCLAIMER, className="footer"), fluid=True),
        ]
    )


app.layout = serve_layout


app.clientside_callback(
    """
    function (dark) {
        document.documentElement.setAttribute("data-bs-theme", dark ? "dark" : "light");
        return dark ? "dark" : "light";
    }
    """,
    Output("theme-applied", "data"),
    Input("dark-mode", "value"),
)


@app.callback(Output("latest", "data"), Input("tick", "n_intervals"), State("latest", "data"))
def poll_marker(_n, current):
    """Cheap check every minute; panels refresh only when the marker changes."""
    if not queries.database_available():
        raise PreventUpdate
    marker = queries.data_marker()
    return no_update if marker == current else marker


@app.callback(Output("freshness", "children"), Input("tick", "n_intervals"), Input("latest", "data"))
def freshness_badge(_n, _marker):
    if not queries.database_available():
        return ""
    age = queries.minutes_since(queries.freshness()["bar"])
    if age is None:
        return dbc.Badge("no bars", color="secondary")
    if age < 24 * 60:
        return dbc.Badge(f"last bar {age / 60:.0f} h ago" if age >= 90 else f"last bar {age:.0f} min ago",
                         color="success")
    # Weekends and holidays are normal, so only call it stale after a long gap.
    return dbc.Badge(f"last bar {age / 1440:.0f} d ago", color="warning" if age < 4 * 1440 else "danger")


if __name__ == "__main__":
    # Development server for local testing only (never on the Pi).
    app.run(debug="--debug" in sys.argv, host="127.0.0.1", port=8052)
