#!/usr/bin/env python3
"""
Pi Sync Script
Installs dependencies and the stocks timers on the Pi from the web UI, so
nothing needs SSH after the first setup.
"""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from git_pull_update import REPO_ROOT, _find_uv, _run, sync_extras  # noqa: E402

SECTION = "pi"  # tab on the web page: general, pi or stocks
TIMEOUT_S = 2400  # install_autogluon downloads torch
DESCRIPTION = (
    "The steps you would otherwise do over SSH after a git pull. Status lists the "
    "stocks timers and when each runs next. Dependencies runs uv sync for the "
    "stocks packages (needed after a pull that changed pyproject.toml). Install stocks "
    "timers runs the install script: it copies "
    "its systemd units into /etc/systemd/system and start them, and are safe to repeat. "
    "Install stocks dashboard sets up the stocks dashboard as a service on the Pi and "
    "publishes it to your tailnet (the control panel's Open dashboard button goes there). "
    "Install notebooks does the same for the Marimo tab's notebook server, and starts it at boot. "
    "Install autogluon adds the AutoGluon forecasting models (a large download, about 2 GB with torch); "
    "once installed, later syncs keep it and the nightly stocks run uses it. "
    "Remove grid deletes the retired grid timers and service from /etc/systemd/system (status warns "
    "if any are still there); its data and logs are kept. "
    "Needs passwordless sudo and the Pi's timezone set to Europe/London. Apart from remove grid, "
    "nothing is removed; uninstalling stays an SSH job."
)
PARAMS = [
    {"name": "action", "label": "Action", "type": "choice", "required": True,
     "options": ["status", "dependencies", "install_stocks", "install_stocks_dashboard",
                 "install_notebooks", "install_autogluon", "remove_grid"],
     "default": "status",
     "help": "Run dependencies first if a pull added packages; install_stocks checks for them."},
]

INSTALLERS = {
    "install_stocks": ("stocks", "scripts/stocks/deploy/install_stocks.sh"),
    "install_stocks_dashboard": ("stocks dashboard", "scripts/stocks/deploy/install_stocks_dashboard.sh"),
    "install_notebooks": ("notebooks", "scripts/web/deploy/install_notebooks.sh"),
}
SYSTEMCTL = "/usr/bin/systemctl"
SUDO = "/usr/bin/sudo"
UNIT_DIR = Path("/etc/systemd/system")
BASH = "/usr/bin/bash"
SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def _tail(text: str, limit: int = 3000) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else "..." + text[-limit:]


def _grid_units() -> list:
    """Leftover units of the retired grid subsystem (names), found in /etc/systemd/system."""
    return sorted(p.name for p in UNIT_DIR.glob("grid-*"))


def status():
    result = _run(
        [SYSTEMCTL, "list-timers", "stocks-*", "--all", "--no-pager"], timeout=30
    )
    out = _tail(result.stdout or result.stderr)
    leftovers = _grid_units()
    if leftovers:
        out += ("\n\nWARNING: retired grid units are still installed: " + ", ".join(leftovers)
                + "\nRun pi_sync action remove_grid to remove them.")
    return (result.returncode == 0, "Timer status", out)


def remove_grid():
    """Stop, disable and delete the retired grid units. Data (data/grid.db) and logs are left alone."""
    units = _grid_units()
    if not units:
        return (True, "No grid units installed", "Nothing to remove")
    steps = []
    for unit in units:
        if unit.endswith("@.service"):  # a template: nothing to stop, its instances are stopped below
            continue
        _run([SUDO, "-n", SYSTEMCTL, "disable", "--now", unit], timeout=60)
    instances = _run([SYSTEMCTL, "list-units", "grid-collector@*", "--all", "--plain", "--no-legend"], timeout=30)
    for line in instances.stdout.splitlines():
        if line.split():
            _run([SUDO, "-n", SYSTEMCTL, "stop", line.split()[0]], timeout=60)
    for unit in units:
        result = _run([SUDO, "-n", "/usr/bin/rm", "-f", str(UNIT_DIR / unit)], timeout=30)
        if result.returncode != 0:
            return (False, f"Could not remove {unit}", _tail(result.stderr) + "\nNeeds passwordless sudo")
        steps.append(unit)
    _run([SUDO, "-n", SYSTEMCTL, "daemon-reload"], timeout=60)
    _run([SUDO, "-n", SYSTEMCTL, "reset-failed"], timeout=30)
    return (True, f"Removed {len(steps)} grid units", "\n".join(steps) + "\ndata/grid.db and logs were left in place.")


def dependencies(add: tuple = ()):
    """uv sync with the standard extras, any opt-in extra already installed (so it is kept), and ``add``."""
    uv = _find_uv()
    if uv is None:
        return (False, "uv not found", "Searched the venv bin, PATH and /usr/bin")
    names = sync_extras(add)
    extras = [arg for name in names for arg in ("--extra", name)]
    # Adding an extra can download a lot (autogluon pulls in torch): allow most of the script's timeout.
    result = _run([uv, "sync", "--locked", *extras], timeout=TIMEOUT_S - 300 if add else 600)
    out = _tail(result.stderr + "\n" + result.stdout)
    if result.returncode != 0:
        return (False, "uv sync failed (is uv.lock up to date?)", out)
    return (True, "Dependencies synced (extras: " + ", ".join(names) + ")", out)


def install(action: str):
    name, script = INSTALLERS[action]
    path = REPO_ROOT / script
    if not path.is_file():
        return (False, f"{script} not found", "Pull the latest code first (git_pull_update)")
    # The installer asks "Proceed? (y/n)", so answer it; it checks the venv, the
    # timezone and that the timer expressions parse before touching /etc.
    # The web service runs with PATH set to the venv only, so give the script a normal
    # system PATH (dirname, id, sudo, systemctl, tailscale, curl) plus the venv.
    env = dict(os.environ)
    env["PATH"] = SYSTEM_PATH + os.pathsep + env.get("PATH", "")
    result = subprocess.run(
        [BASH, str(path)], cwd=REPO_ROOT, input="y\n", capture_output=True, text=True,
        timeout=300, env=env,
    )
    out = _tail(result.stdout + "\n" + result.stderr)
    what = "service" if ("dashboard" in name or name == "notebooks") else "timers"
    if result.returncode != 0:
        return (False, f"{name} {what} not installed", out)
    return (True, f"{name} {what} installed", out)


def main(params=None):
    """Returns (success: bool, message: str, details: str)."""
    action = ((params or {}).get("action") or "status").strip()
    if action not in ("status", "dependencies", "install_autogluon", "remove_grid", *INSTALLERS):
        return (False, "Invalid action", f"Unknown action: {action!r}")
    if not sys.platform.startswith("linux"):
        return (False, "Not running on Linux", f"Platform is {sys.platform}; nothing done")
    try:
        if action == "status":
            return status()
        if action == "dependencies":
            return dependencies()
        if action == "remove_grid":
            return remove_grid()
        if action == "install_autogluon":
            return dependencies(add=("autogluon",))
        return install(action)
    except subprocess.TimeoutExpired as e:
        return (False, "Command timed out", f"{e.cmd} after {e.timeout}s")
    except Exception as e:
        return (False, "Error running pi_sync", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    ok, message, details = main({"action": sys.argv[1] if len(sys.argv) > 1 else "status"})
    print(message)
    print(details)
    raise SystemExit(0 if ok else 1)
