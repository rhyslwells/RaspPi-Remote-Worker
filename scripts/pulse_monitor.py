#!/usr/bin/env python3
"""
Pulse Monitor Script
Takes one snapshot of the Pi's health (CPU temperature, load, memory, disk, uptime,
power/throttle flags), stores it in data/pulse_monitor.db and, unless told not to,
appends a row to the "System Health" tab of the Google Sheet.

Sampling is scheduled by the permanent pulse-sample.timer (see scripts/web/deploy/),
which runs the command line below every few minutes. The readings themselves live in
utils/health_metrics.py, which the web UI's health card also uses.

A threshold breach, or the Pi being under-voltage or throttled right now, is
reported as "Health warning": a failed run, and a FAILED row in the Log tab for
samples taken from the command line.

Command line (from the repo root):
    python scripts/pulse_monitor.py --sample              # one sample, database + Sheet
    python scripts/pulse_monitor.py --sample --no-sheet   # database only (pulse-sample.timer)
"""

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent))

from utils.control_panel import ControlPanel, ScriptStatus
from utils.health_metrics import (
    DEFAULT_MAX_TEMP_C,
    DEFAULT_MIN_FREE_DISK_PCT,
    collect_metrics,
    find_warnings,
    store_snapshot,
)

SCRIPT_NAME = "pulse_monitor.py"
HEALTH_SHEET_NAME = "System Health"
HEALTH_HEADERS = [
    "Timestamp", "CPU Temp C", "Load 1m", "Memory Used %",
    "Disk Used %", "Uptime h", "Throttled",
]
DESCRIPTION = (
    "Takes one health snapshot of the Pi and stores it. The Pi health chart on the web "
    "page draws these samples; pulse-sample.timer takes one every few minutes."
)
PARAMS = [
    {"name": "max_temp", "label": "Max CPU temperature (C)", "type": "float",
     "default": 75, "min": 0, "max": 120,
     "help": "Warn when the CPU is hotter than this."},
    {"name": "min_free", "label": "Min free disk (%)", "type": "float",
     "default": 10, "min": 0, "max": 100,
     "help": "Warn when free disk space falls below this percentage."},
]


def append_to_sheet(panel: ControlPanel, timestamp: str, metrics: dict) -> Optional[str]:
    """Append a row to the System Health tab. Returns an error string, or None."""
    try:
        sheet = panel._get_or_create_sheet(
            HEALTH_SHEET_NAME, lambda ws: ws.append_row(HEALTH_HEADERS)
        )
        throttled = metrics["throttled"]
        row = [
            timestamp, metrics["cpu_temp_c"], metrics["load_1m"],
            metrics["mem_used_pct"], metrics["disk_used_pct"], metrics["uptime_h"],
            f"{throttled:#x}" if throttled is not None else "",
        ]
        sheet.append_row(["" if v is None else v for v in row])
        return None
    except Exception as e:  # noqa: BLE001 - the Sheet is a mirror, not a dependency
        return f"{type(e).__name__}: {e}"


def format_details(metrics: dict) -> str:
    labels = [
        ("CPU temperature (C)", "cpu_temp_c"), ("Load (1 min)", "load_1m"),
        ("Memory used (%)", "mem_used_pct"), ("Disk used (%)", "disk_used_pct"),
        ("Uptime (hours)", "uptime_h"),
    ]
    lines = [f"{label}: {metrics[key] if metrics[key] is not None else 'n/a'}"
             for label, key in labels]
    throttled = metrics["throttled"]
    lines.append(f"Throttle flags: {throttled:#x}" if throttled is not None
                 else "Throttle flags: n/a")
    return "\n".join(lines)


def take_sample(panel: Optional[ControlPanel], max_temp: float, min_free: float,
                log_warnings: bool = False, use_sheet: bool = True) -> tuple:
    """
    Collect, store and report one sample.

    Args:
        panel: ControlPanel used for the System Health tab (and the Log if asked)
        max_temp: CPU temperature warning threshold in Celsius
        min_free: Minimum free disk percent before warning
        log_warnings: Also write a FAILED row to the Log tab on a warning
        use_sheet: False never touches the Sheet (the permanent background timer)

    Returns:
        Tuple of (success: bool, message: str, details: str)
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    metrics = collect_metrics()
    if all(v is None for v in metrics.values()):
        return (False, "No metrics could be read", "Is this running on the Pi?")

    warnings = find_warnings(metrics, max_temp, min_free)
    notes = []
    if not store_snapshot(timestamp, metrics):
        notes.append("database not updated")
    if not use_sheet:
        sheet_error = None
    elif panel is not None:
        sheet_error = append_to_sheet(panel, timestamp, metrics)
    else:
        sheet_error = "no Google Sheet connection"
    if sheet_error:
        notes.append(f"System Health tab not updated ({sheet_error})")

    temp = metrics["cpu_temp_c"]
    disk = metrics["disk_used_pct"]
    summary = (
        f"CPU {temp if temp is not None else 'n/a'}C, "
        f"disk {disk if disk is not None else 'n/a'}% used"
    )
    details = format_details(metrics)
    if notes:
        details += "\nNote: " + "; ".join(notes)

    if warnings:
        message = "Health warning: " + "; ".join(warnings)
        if log_warnings and panel is not None:
            panel.log_execution(SCRIPT_NAME, ScriptStatus.FAILED, message, details)
        return (False, message, details)
    return (True, summary, details)


def _open_panel() -> Optional[ControlPanel]:
    """The Sheet is only needed for the System Health tab; None if it is unreachable."""
    if os.environ.get("PI_CONTROL_SHEET_LOG") == "0":  # "0" = never touch the Sheet
        return None
    try:
        return ControlPanel(spreadsheet_name="RaspPI-Remote-Worker")
    except Exception:  # noqa: BLE001 - no credentials or offline: still take the sample
        return None


def main(params=None):
    """
    Take one sample. Returns (success, message, details).

    Args:
        params: optional dict with "max_temp" and "min_free" (from run_script.py).
    """
    try:
        params = params or {}
        max_temp = params.get("max_temp")
        min_free = params.get("min_free")
        max_temp = DEFAULT_MAX_TEMP_C if max_temp is None else float(max_temp)
        min_free = DEFAULT_MIN_FREE_DISK_PCT if min_free is None else float(min_free)
        return take_sample(_open_panel(), max_temp, min_free)
    except Exception as e:  # noqa: BLE001
        return (False, "Error running pulse_monitor", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pi health snapshot.")
    parser.add_argument("--sample", action="store_true",
                        help="take one sample now (how the timer runs it)")
    parser.add_argument("--no-sheet", action="store_true",
                        help="store the sample in the database only; never contact the Sheet")
    parser.add_argument("--max-temp", type=float, default=DEFAULT_MAX_TEMP_C)
    parser.add_argument("--min-free", type=float, default=DEFAULT_MIN_FREE_DISK_PCT)
    args = parser.parse_args()
    if args.sample:
        sheet = not args.no_sheet
        ok, msg, det = take_sample(
            ControlPanel(spreadsheet_name="RaspPI-Remote-Worker") if sheet else None,
            args.max_temp, args.min_free, log_warnings=sheet, use_sheet=sheet,
        )
        print(f"{'OK' if ok else 'FAILED'}: {msg}\n{det}")
    else:
        print(main())
