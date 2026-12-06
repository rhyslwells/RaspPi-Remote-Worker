#!/usr/bin/env python3
"""
Stocks dashboard (Dash). Read-only: it only ever opens stocks.db with mode=ro.

Local test:
    python tools/dev.py stocks     (from the repo root; hot reload)

On the Pi it is meant to be served by gunicorn (``stocks.dashboard.app:server``),
never by the development server below. The service itself is not set up yet.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import dash_bootstrap_components as dbc  # noqa: E402
from dash import Dash, Input, Output, State, ctx, dcc, html, no_update, page_container, page_registry  # noqa: E402
from dash.exceptions import PreventUpdate  # noqa: E402

from stocks.collector import db  # noqa: E402
from stocks.dashboard import queries  # noqa: E402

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

# Dash's page template has a bare <html>; screen readers need the page language (WCAG 3.1.1).
# tests/ checks this still matches after a Dash upgrade.
app.index_string = app.index_string.replace("<html>", '<html lang="en">', 1)


def _navbar():
    links = [
        dbc.NavLink(p["name"], href=p["path"], active="exact")
        for p in sorted(page_registry.values(), key=lambda p: p["order"])
    ]
    # Phone: brand, freshness badge and a menu button on one line; links and dark mode drop down.
    return dbc.Navbar(
        dbc.Container(
            [
                dbc.NavbarBrand("Stocks", href="/", className="me-auto"),
                html.Span(id="freshness", className="me-2 small d-md-none"),
                dbc.NavbarToggler(id="nav-toggler", n_clicks=0),
                dbc.Collapse(
                    [
                        dbc.Nav(links, navbar=True, className="me-auto"),
                        html.Div(
                            [
                                html.Span(id="freshness-wide", className="me-3 small d-none d-md-inline"),
                                dbc.Switch(
                                    id="dark-mode", label="Dark mode", value=True, persistence=True,
                                    persistence_type="local", className="mb-0",
                                ),
                            ],
                            className="d-flex align-items-center gap-2 py-2 py-md-0",
                        ),
                    ],
                    id="nav-collapse", is_open=False, navbar=True,
                ),
            ],
            fluid=True,
        ),
        expand="md", color=None, className="border-bottom mb-3 bg-body-tertiary",
    )


def serve_layout():
    if not queries.database_available():
        body = dbc.Alert(
            f"No database found at {db.DB_PATH}. Run the collector (python scripts/stocks/collect.py backfill).", color="warning"
        )
    else:
        body = page_container
    return html.Div(
        [
            dcc.Location(id="url"),
            dcc.Store(id="latest"),
            dcc.Store(id="theme-applied"),
            dcc.Interval(id="tick", interval=60_000),
            html.A("Skip to content", href="#main-content", className="visually-hidden-focusable d-inline-block p-2"),
            _navbar(),
            html.Main(dbc.Container(body, fluid=True), id="main-content"),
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


@app.callback(Output("nav-collapse", "is_open"), Input("nav-toggler", "n_clicks"), Input("url", "pathname"),
              State("nav-collapse", "is_open"), prevent_initial_call=True)
def toggle_menu(_n, _path, is_open):
    """The phone menu button toggles it; choosing a page closes it."""
    return (not is_open) if ctx.triggered_id == "nav-toggler" else False


@app.callback(Output("freshness", "children"), Output("freshness-wide", "children"),
              Input("tick", "n_intervals"), Input("latest", "data"))
def freshness_badge(_n, _marker):
    """Same badge in two places: beside the brand on a phone, in the menu row on a wide screen."""
    if not queries.database_available():
        return "", ""
    age = queries.minutes_since(queries.freshness()["bar"])
    if age is None:
        badge = dbc.Badge("no bars", color="secondary")
    elif age < 24 * 60:
        badge = dbc.Badge(f"last bar {age / 60:.0f} h ago" if age >= 90 else f"last bar {age:.0f} min ago",
                          color="success")
    else:
        # Weekends and holidays are normal, so only call it stale after a long gap.
        badge = dbc.Badge(f"last bar {age / 1440:.0f} d ago", color="warning" if age < 4 * 1440 else "danger")
    return badge, badge


if __name__ == "__main__":
    # Development server for local testing only (never on the Pi).
    app.run(debug="--debug" in sys.argv, host="127.0.0.1", port=8052)
