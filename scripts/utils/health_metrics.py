#!/usr/bin/env python3
"""
Pi health readings: CPU temperature, load, memory, disk, uptime, power/throttle flags.

Standard library only (reads /proc and /sys). Used by pulse_monitor.py (the sampler that
pulse-sample.timer runs) and by web/health.py (the page's current reading). Any metric
that cannot be read, for example off the Pi, is None.
"""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from utils.script_db import connect

DEFAULT_MAX_TEMP_C = 75.0
DEFAULT_MIN_FREE_DISK_PCT = 10.0

# The systemd unit's PATH is the venv bin only, so use absolute paths.
SYSTEMCTL = "/usr/bin/systemctl"
VCGENCMD = "/usr/bin/vcgencmd"
# get_throttled bits that mean "happening right now" (under-voltage, throttled)
THROTTLED_NOW_MASK = 0x1 | 0x4


def read_cpu_temp() -> Optional[float]:
    try:
        raw = Path("/sys/class/thermal/thermal_zone0/temp").read_text()
        return round(int(raw.strip()) / 1000, 1)
    except (OSError, ValueError):
        return None


def read_load() -> Optional[float]:
    try:
        return round(os.getloadavg()[0], 2)
    except (AttributeError, OSError):
        return None


def read_memory_used_pct() -> Optional[float]:
    try:
        values = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            values[key] = int(rest.split()[0])
        total, available = values["MemTotal"], values["MemAvailable"]
        return round((total - available) / total * 100, 1)
    except (OSError, ValueError, KeyError, IndexError, ZeroDivisionError):
        return None


def read_disk_used_pct() -> Optional[float]:
    try:
        usage = shutil.disk_usage("/")
        return round(usage.used / usage.total * 100, 1)
    except OSError:
        return None


def read_uptime_hours() -> Optional[float]:
    try:
        seconds = float(Path("/proc/uptime").read_text().split()[0])
        return round(seconds / 3600, 1)
    except (OSError, ValueError, IndexError):
        return None


def read_throttled() -> Optional[int]:
    """Raspberry Pi power/throttle flags, or None where vcgencmd is unavailable."""
    try:
        out = subprocess.run(
            [VCGENCMD, "get_throttled"], capture_output=True, text=True, timeout=5,
            check=False,
        ).stdout
        return int(out.strip().split("=")[1], 16)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def collect_metrics() -> dict:
    """Take one snapshot. Any metric that cannot be read is None."""
    return {
        "cpu_temp_c": read_cpu_temp(),
        "load_1m": read_load(),
        "mem_used_pct": read_memory_used_pct(),
        "disk_used_pct": read_disk_used_pct(),
        "uptime_h": read_uptime_hours(),
        "throttled": read_throttled(),
    }


def find_warnings(metrics: dict, max_temp_c: float, min_free_disk_pct: float) -> list:
    """Return human-readable threshold breaches (empty list = healthy)."""
    warnings = []
    temp = metrics["cpu_temp_c"]
    if temp is not None and temp > max_temp_c:
        warnings.append(f"CPU {temp}C > {max_temp_c:g}C")
    disk = metrics["disk_used_pct"]
    if disk is not None and 100 - disk < min_free_disk_pct:
        warnings.append(f"disk {100 - disk:.1f}% free < {min_free_disk_pct:g}%")
    throttled = metrics["throttled"]
    if throttled is not None and throttled & THROTTLED_NOW_MASK:
        warnings.append(f"under-voltage or throttled now (flags {throttled:#x})")
    return warnings


def store_snapshot(timestamp: str, metrics: dict) -> bool:
    """Save the snapshot to data/pulse_monitor.db. Returns False on failure."""
    try:
        db = connect("pulse_monitor")
        try:
            with db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS health ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, taken_at TEXT NOT NULL, "
                    "cpu_temp_c REAL, load_1m REAL, mem_used_pct REAL, "
                    "disk_used_pct REAL, uptime_h REAL, throttled INTEGER)"
                )
                db.execute(
                    "INSERT INTO health (taken_at, cpu_temp_c, load_1m, mem_used_pct, "
                    "disk_used_pct, uptime_h, throttled) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (timestamp, metrics["cpu_temp_c"], metrics["load_1m"],
                     metrics["mem_used_pct"], metrics["disk_used_pct"],
                     metrics["uptime_h"], metrics["throttled"]),
                )
        finally:
            db.close()
        return True
    except Exception:  # noqa: BLE001 - a failed write must not stop the sample
        return False
