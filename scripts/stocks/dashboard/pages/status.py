"""Status: collector health, bar coverage per stock, model versions, database size."""

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, html

from stocks.collector import config
from stocks.dashboard import components, queries

dash.register_page(__name__, path="/status", name="Status", order=6)

layout = html.Div([html.Div(id="st-body")])


def _t(headers, rows):
    """A diagnostics table: the full grid from the md breakpoint up, one card per row on a phone.

    Every table here is 4 to 10 columns of plain cells with no headline figure, so the phone version
    is the generic "header: value" card (components.cards_from_rows), titled by the first column.
    """
    table = dbc.Table([html.Thead(html.Tr([html.Th(h) for h in headers])),
                       html.Tbody([html.Tr([html.Td(c) for c in r]) for r in rows])],
                      size="sm", responsive=True)
    return components.cards_or_table(components.cards_from_rows(headers, rows), table)


@dash.callback(Output("st-body", "children"), Input("latest", "data"), Input("tick", "n_intervals"))
def body(_marker, _n):
    f = queries.freshness()
    info = queries.system_info()
    tiles = [
        components.tile("Last bar (UTC)", (f["bar"] or "never").replace("T", " ")[:16]),
        components.tile("Last forecast (UTC)", (f["forecast"] or "never").replace("T", " ")[:16]),
        components.tile("Database", components.fmt(info["db_mb"], 1, " MB")),
        components.tile("Disk free", components.fmt(info["disk_free_pct"], 0, "%")),
    ]
    # When each job last ran is the top of "Recent collector runs" below, so it is not tiled here too.
    fc_dates = queries.latest_forecast_dates()

    def _age(day):
        """Calendar days since a date string, as text, flagged when past the forecaster's stale limit."""
        if not day:
            return "none"
        days = queries.days_since(day)
        return f"{day[:10]} ({days} d ago)" + (" STALE" if days > config.STALE_BAR_DAYS else "")

    hourly = queries.hourly_coverage()
    health = queries.model_health()
    coverage = queries.bar_coverage()
    cover = [[c["ticker"], c["exchange"], c["n"], (c["first_ts"] or "")[:10], _age(c["last_ts"]),
              hourly.get(c["yahoo"], {}).get("n", 0), _age((hourly.get(c["yahoo"], {}).get("last_ts") or "")[:10]),
              _age((health.get(c["yahoo"], {}).get("trained") or "")[:10]),
              _age(fc_dates.get(c["yahoo"])), _age((health.get(c["yahoo"], {}).get("suggested") or "")[:10])]
             for c in coverage]
    gaps = [c["ticker"] for c in coverage if c["last_ts"] and queries.days_since(c["last_ts"]) > config.CATCHUP_MAX_DAYS]
    gap_note = (html.Div(f"Older than the {config.CATCHUP_MAX_DAYS}-day catch-up limit, so the nightly run cannot fill "
                         f"the gap on its own (run a backtest): {', '.join(gaps)}", className="text-danger small mb-2")
                if gaps else None)
    runs = [[r["job"], r["started_at"].replace("T", " ")[:19], components.fmt(r["duration_s"], 1, " s"),
             dbc.Badge("ok", color="success") if r["success"] else dbc.Badge("failed", color="danger"),
             r["rows_written"], r["error"] or ""] for r in queries.recent_runs(20)]
    versions = [[v["model"], v["model_version"] or "", v["n"], (v["last_issued"] or "")[:16].replace("T", " ")]
                for v in queries.model_versions()]
    return html.Div([
        dbc.Row(tiles),
        html.H5("Bars, models and suggestions per stock"),
        gap_note,
        _t(["Ticker", "Exchange", "Daily bars", "First bar", "Newest bar", "Hourly bars", "Newest hourly",
            "Ridge trained", "Newest forecast", "Newest suggestion"], cover),
        html.H5("Models and versions", className="mt-3"),
        _t(["Model", "Version", "Forecasts", "Last issued (UTC)"], versions) if versions
        else components.empty("No forecasts yet."),
        html.H5("Recent collector runs", className="mt-3"),
        _t(["Job", "Started (UTC)", "Took", "Result", "Rows", "Error"], runs),
    ])
