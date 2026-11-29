#!/usr/bin/env python3
"""
Pi check: is this machine working correctly?

Reads the Pi's health (temperature, power, load, memory, disk), checks that the repo's data/ and
logs/ folders can be written, that the clock is in sync, that the internet is reachable, and that
the services and timers that should be running are. Changes nothing except a short-lived test
file in data/ and logs/. The Google Sheet is no longer involved.
"""

import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from utils import health_metrics  # noqa: E402

SECTION = "pi"  # tab on the web page: general, pi, grid or stocks
DESCRIPTION = (
    "Checks that the Pi is working correctly: CPU temperature and power (under-voltage or "
    "throttling), load, memory and free disk, that the data and logs folders can be written, "
    "that the clock is in sync, that the internet is reachable, and that the web service and "
    "health-sampling timer are running (plus any grid, stocks or notebooks units installed). "
    "Warnings are worth a look; failures mean something is wrong. It changes nothing and has no parameters."
)

REPO_ROOT = Path(__file__).resolve().parents[1]
# Must be running on a healthy Pi.
REQUIRED_UNITS = ("remote-worker-web.service", "pulse-sample.timer")
# Checked only if installed.
OPTIONAL_UNITS = (
    "notebooks.service", "stocks-fetch.timer", "stocks-forecast.timer", "stocks-dashboard.service",
    "grid-elexon.timer", "grid-agile.timer", "grid-gsp.timer", "grid-summary.timer",
)

OK, WARN, FAIL = "ok", "warn", "FAIL"


def _writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".check-", delete=True) as f:
            f.write(b"x")
        return True
    except OSError:
        return False


def _pi_model() -> str:
    try:
        return Path("/proc/device-tree/model").read_text().strip("\x00\n ")
    except OSError:
        return ""


def _run(args: list) -> str:
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=10)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def check_machine(checks: list) -> bool:
    """Return True on Linux (the Pi), where the system checks apply."""
    model = _pi_model()
    if model:
        checks.append((OK, "Machine", model))
    elif platform.system() == "Linux":
        checks.append((WARN, "Machine", "Linux, but not a Raspberry Pi"))
    else:
        checks.append((WARN, "Machine", f"{platform.system()}: not the Pi, so the system checks are skipped"))
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    checks.append((OK if in_venv else WARN, "Python",
                   f"{platform.python_version()}" + ("" if in_venv else " (not in the project .venv)")))
    return platform.system() == "Linux"


def check_health(checks: list) -> None:
    m = health_metrics.collect_metrics()
    if all(v is None for v in m.values()):
        checks.append((FAIL, "Health readings", "none could be read"))
        return
    problems = health_metrics.find_warnings(
        m, health_metrics.DEFAULT_MAX_TEMP_C, health_metrics.DEFAULT_MIN_FREE_DISK_PCT)
    temp, disk = m["cpu_temp_c"], m["disk_used_pct"]
    checks.append((FAIL if any(p.startswith("CPU") for p in problems) else OK, "CPU temperature",
                   f"{temp} C" if temp is not None else "n/a"))
    checks.append((FAIL if any(p.startswith("disk") for p in problems) else OK, "Disk free",
                   f"{100 - disk:.0f}%" if disk is not None else "n/a"))
    thr = m["throttled"]
    now = bool(thr is not None and thr & health_metrics.THROTTLED_NOW_MASK)
    checks.append((FAIL if now else (WARN if thr else OK), "Power",
                   "n/a" if thr is None else
                   ("under-voltage or throttled right now" if now else
                    ("under-voltage or throttling happened since boot" if thr else "no throttling"))
                   + (f" (flags {thr:#x})" if thr else "")))
    mem = m["mem_used_pct"]
    checks.append((WARN if mem is not None and mem > 90 else OK, "Memory used",
                   f"{mem:.0f}%" if mem is not None else "n/a"))
    load = m["load_1m"]
    cores = os.cpu_count() or 1
    checks.append((WARN if load is not None and load > cores * 2 else OK, "Load (1 min)",
                   f"{load} on {cores} cores" if load is not None else "n/a"))
    up = m["uptime_h"]
    checks.append((OK, "Uptime", f"{up:.1f} h" if up is not None else "n/a"))


def check_folders(checks: list) -> None:
    for name in ("data", "logs"):
        folder = Path(os.environ.get(f"PI_CONTROL_{name.upper()}") or REPO_ROOT / name)
        checks.append((OK if _writable(folder) else FAIL, f"{name}/ writable", str(folder)))
    free_gb = shutil.disk_usage(REPO_ROOT).free / 1e9
    checks.append((WARN if free_gb < 1 else OK, "Free space for data", f"{free_gb:.1f} GB"))


def check_clock(checks: list) -> None:
    synced = _run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])
    zone = _run(["timedatectl", "show", "-p", "Timezone", "--value"])
    if synced:
        checks.append((OK if synced == "yes" else WARN, "Clock", "in sync" if synced == "yes" else "not synced with NTP"))
    if zone:
        checks.append((OK if zone == "Europe/London" else WARN, "Timezone",
                       zone + ("" if zone == "Europe/London" else " (the stocks and grid timers expect Europe/London)")))


def check_network(checks: list) -> None:
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=4).close()
        checks.append((OK, "Internet", "reachable"))
    except OSError as e:
        checks.append((WARN, "Internet", f"not reachable ({e.__class__.__name__}); collectors and git pull need it"))


def check_units(checks: list) -> None:
    if not Path(health_metrics.SYSTEMCTL).exists():
        return
    installed = {line.split()[0] for line in _run([health_metrics.SYSTEMCTL, "list-unit-files", "--no-legend"]).splitlines() if line.strip()}
    for unit in REQUIRED_UNITS + OPTIONAL_UNITS:
        required = unit in REQUIRED_UNITS
        if unit not in installed:
            if required:
                checks.append((WARN, unit, "not installed"))
            continue
        state = _run([health_metrics.SYSTEMCTL, "is-active", unit]) or "unknown"
        if state == "active":
            checks.append((OK, unit, "active"))
        else:
            checks.append((FAIL if required else WARN, unit, state))


def main():
    """
    Check that the Pi is working correctly.

    Returns:
        tuple: (success: bool, message: str, details: str)
    """
    try:
        checks: list = []
        on_linux = check_machine(checks)
        if on_linux:
            check_health(checks)
        check_folders(checks)
        if on_linux:
            check_clock(checks)
        check_network(checks)
        if on_linux:
            check_units(checks)
        fails = [c for c in checks if c[0] == FAIL]
        warns = [c for c in checks if c[0] == WARN]
        details = "\n".join(f"[{s:>4}] {label}: {detail}" for s, label, detail in checks)
        if fails:
            return (False, "Pi check: " + "; ".join(f"{c[1]} ({c[2]})" for c in fails), details)
        if warns:
            return (True, f"Pi is working, {len(warns)} warning(s): " + "; ".join(c[1] for c in warns), details)
        return (True, "Pi is working correctly", details)
    except Exception as e:  # noqa: BLE001 - report any failure to the caller
        return (False, "Pi check failed to run", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    ok, message, details = main()
    print(f"{'OK' if ok else 'FAILED'}: {message}\n{details}")
    sys.exit(0 if ok else 1)
