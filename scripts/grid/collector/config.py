"""
Collector settings. Environment variables override the defaults, so nothing
needs editing on the Pi to change region or product.

    GRID_AGILE_PRODUCT   default AGILE-24-10-01 (Octopus replaces product codes
                         from time to time; check https://api.octopus.energy/v1/products/)
"""

import os
from pathlib import Path

ELEXON_BASE = "https://data.elexon.co.uk/bmrs/api/v1"
OCTOPUS_BASE = "https://api.octopus.energy/v1"

AGILE_PRODUCT = os.environ.get("GRID_AGILE_PRODUCT", "AGILE-24-10-01")

# Agile distribution regions (no I or O). N = Southern Scotland (Edinburgh).
REGIONS = list("ABCDEFGHJKLMNP")
DEFAULT_REGION = "N"

REGION_NAMES = {
    "A": "Eastern England", "B": "East Midlands", "C": "London",
    "D": "Merseyside and North Wales", "E": "West Midlands", "F": "North East England",
    "G": "North West England", "H": "Southern England", "J": "South East England",
    "K": "South Wales", "L": "South Western England", "M": "Yorkshire",
    "N": "Southern Scotland", "P": "Northern Scotland",
}

TIMEZONE = "Europe/London"

# GSP groups whose metered generation is collected (the letters match the Agile
# regions). Each added group adds roughly 400 rows a day, so keep this short.
GSP_GROUPS = {"N": "Southern Scotland", "P": "Northern Scotland"}

# Transmission-connected plants assigned to a GSP group by hand (see gsp_units.py).
from grid.collector.gsp_units import TRANSMISSION_UNITS  # noqa: E402,F401

# Parallel requests per settlement day (Elexon answers one period per request).
GSP_WORKERS = 4

# Raw half-hourly tables keep only this many days. The daily roll-ups
# (daily_summary, agile_daily) are kept, so the History page still shows a year.
RETENTION_DAYS = 30
RUN_HISTORY_DAYS = 90  # collector_runs

# Elexon publishes B1610 (actual output per BM unit) about a week late. The
# daily gsp job looks at settlement days from GSP_LOOKBACK_DAYS ago up to
# GSP_LAG_DAYS ago and fetches the ones not stored yet.
GSP_LAG_DAYS = 3
GSP_LOOKBACK_DAYS = 14

HTTP_TIMEOUT_S = 30
HTTP_ATTEMPTS = 3
HTTP_BACKOFF_S = (2, 6)  # wait before the 2nd and 3rd attempt

# Elexon settlement dates re-fetched by each run (yesterday and today), because
# recent settlement data is revised after first publication.
ELEXON_TRAILING_DAYS = 2

# Weekly backups of grid.db to data/backups/ (backup job); newest N kept.
BACKUPS_KEPT = 4

# Jobs that ping GRID_HEARTBEAT_URL (if set) on success. One is enough to prove
# the Pi is alive and collecting.
HEARTBEAT_JOBS = {"elexon"}

LOG_DIR = Path(__file__).resolve().parents[3] / "logs"
LOCK_DIR = Path(__file__).resolve().parents[3] / "data"
LOCK_STALE_S = 15 * 60

# Fuel groupings used by the summary. Raw fuel types are stored; this only
# controls the roll-up columns.
FUEL_GROUPS = {
    "wind": {"WIND"},
    "gas": {"CCGT", "OCGT"},
    "nuclear": {"NUCLEAR"},
    "biomass": {"BIOMASS"},
}
IMPORT_PREFIX = "INT"  # INTFR, INTNED, ... (interconnector flows, net)
