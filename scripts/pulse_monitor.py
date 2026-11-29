#!/usr/bin/env python3
"""
Pulse Monitor Script
Takes one snapshot of the Pi's health (CPU temperature, load, memory, disk, uptime,
power/throttle flags) and stores it in data/pulse_monitor.db.

Sampling is scheduled by the permanent pulse-sample.timer (see scripts/web/deploy/),
which runs the command line below every few minutes. The readings themselves live in
utils/health_metrics.py, which the web UI's health card also uses.

A threshold breach, or the Pi being under-voltage or throttled right now, is
reported as "Health warning": a failed run.

Command line (from the repo root):
    python scripts/pulse_monitor.py --sample              # one sample (what pulse-sample.timer runs)
    (--no-sheet is still accepted and ignored: the Google Sheet was removed, but a timer
    installed before that still passes it.)
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from utils.health_metrics import (
    DEFAULT_MAX_TEMP_C,
    DEFAULT_MIN_FREE_DISK_PCT,
    collect_metrics,
    find_warnings,
    store_snapshot,
)

SCRIPT_NAME = "pulse_monitor.py"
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


def take_sample(max_temp: float, min_free: float) -> tuple:
    """
    Collect, store and report one sample.

    Args:
        max_temp: CPU temperature warning threshold in Celsius
        min_free: Minimum free disk percent before warning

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
        return (False, "Health warning: " + "; ".join(warnings), details)
    return (True, summary, details)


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
        return take_sample(max_temp, min_free)
    except Exception as e:  # noqa: BLE001
        return (False, "Error running pulse_monitor", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pi health snapshot.")
    parser.add_argument("--sample", action="store_true",
                        help="take one sample now (how the timer runs it)")
    parser.add_argument("--no-sheet", action="store_true", help="ignored (kept so an older timer still works)")
    parser.add_argument("--max-temp", type=float, default=DEFAULT_MAX_TEMP_C)
    parser.add_argument("--min-free", type=float, default=DEFAULT_MIN_FREE_DISK_PCT)
    args = parser.parse_args()
    if args.sample:
        ok, msg, det = take_sample(args.max_temp, args.min_free)
        print(f"{'OK' if ok else 'FAILED'}: {msg}\n{det}")
    else:
        print(main())
