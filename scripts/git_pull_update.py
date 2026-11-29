#!/usr/bin/env python3
"""
Git Pull Update Script
Pulls the latest code into this repository, runs `uv sync` when dependencies
changed, and reports whether the web UI service needs a restart.

It never restarts the service itself: restarting would kill the web UI before
it could record the result of this run.

No parameters.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SECTION = "pi"  # tab on the web page: general, pi, grid or stocks
DESCRIPTION = (
    "Pulls the latest code from git into the Pi's copy of this repository and runs "
    "uv sync if the dependencies changed. The result says which version you moved from "
    "and to, and whether the web UI needs a restart. It never restarts anything itself, "
    "so its own result is always recorded. Use it after pushing a new version. It has "
    "no parameters."
)

REPO_ROOT = Path(__file__).resolve().parent.parent
VERSION_PATTERN = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
DEPENDENCY_FILES = ("pyproject.toml", "uv.lock")
# uv sync removes packages that are not selected, so a plain sync would strip the
# grid dashboard and stocks collector packages. Keep these in step with pyproject.toml.
SYNC_EXTRAS = ("grid", "stocks", "notebooks")
# Opt-in extras: installed only by pi_sync action install_autogluon, then kept by every later sync.
OPTIONAL_EXTRAS = {"autogluon": "autogluon.timeseries"}  # extra -> module that shows it is installed


def sync_extras(add: tuple = ()) -> tuple:
    """SYNC_EXTRAS, plus any opt-in extra already installed in this venv (so a sync never strips it), plus ``add``."""
    import importlib.util

    kept = []
    for extra, module in OPTIONAL_EXTRAS.items():
        try:
            if importlib.util.find_spec(module) is not None:
                kept.append(extra)
        except ModuleNotFoundError:  # the parent package is missing
            pass
    return tuple(dict.fromkeys((*SYNC_EXTRAS, *kept, *add)))
# The web UI (remote-worker-web.service) loads scripts/web/ once at start. It also
# imports scripts/utils/ and pulse_monitor.py, so those restart it too.
WEB_RESTART_PREFIXES = ("scripts/web/", "scripts/utils/", "scripts/pulse_monitor.py")
# A pull that changes these folders needs the installer re-run (pi_sync) to take effect.
TIMER_DIRS = {
    "scripts/stocks/deploy/": "install_stocks",
    "scripts/grid/deploy/": "install_grid",
}
MAX_LISTED_FILES = 40
# The systemd unit sets PATH to the venv's bin only, so git in /usr/bin is not found
FALLBACK_DIRS = ("/usr/local/bin", "/usr/bin", "/bin")


def _search_path() -> str:
    parts = [str(Path(sys.executable).parent), os.environ.get("PATH", "")]
    parts.extend(FALLBACK_DIRS)
    return os.pathsep.join(p for p in parts if p)


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    env = {**os.environ, "PATH": _search_path()}
    return subprocess.run(
        args, cwd=REPO_ROOT, capture_output=True, text=True, timeout=timeout, env=env
    )


def _git(*args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    git = shutil.which("git", path=_search_path())
    if git is None:
        raise FileNotFoundError("git not found (searched venv bin, PATH, /usr/bin)")
    return _run([git, *args], timeout)


def _find_uv() -> str | None:
    return shutil.which("uv", path=_search_path())


def _read_version() -> str:
    try:
        text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    match = VERSION_PATTERN.search(text)
    return match.group(1) if match else "unknown"


def main():
    """
    Returns:
        Tuple of (success: bool, message: str, details: str)
    """
    try:
        head = _git("rev-parse", "HEAD")
        if head.returncode != 0:
            return (False, "Not a git repository", head.stderr.strip())
        old_sha = head.stdout.strip()
        old_version = _read_version()

        pull = _git("pull", "--ff-only", timeout=120)
        if pull.returncode != 0:
            return (False, "git pull failed", (pull.stderr or pull.stdout).strip())

        new_sha = _git("rev-parse", "HEAD").stdout.strip()
        new_version = _read_version()
        if new_sha == old_sha:
            return (
                True,
                f"Already up to date (v{new_version})",
                f"HEAD at {new_sha[:7]}",
            )

        diff = _git("diff", "--name-only", old_sha, new_sha)
        changed = diff.stdout.split()

        notes = []
        if any(f in DEPENDENCY_FILES for f in changed):
            uv = _find_uv()
            if uv is None:
                return (False, "Pulled, but uv not found", "Run `uv sync` manually")
            # --locked never rewrites uv.lock, so a stale lock fails loudly
            # instead of dirtying the checkout and breaking the next pull
            names = sync_extras()
            extras = [arg for name in names for arg in ("--extra", name)]
            sync = _run([uv, "sync", "--locked", *extras], timeout=600)
            if sync.returncode != 0:
                return (
                    False,
                    "Pulled, but uv sync failed (run `uv lock` and push?)",
                    sync.stderr.strip()[-1500:],
                )
            notes.append("Dependencies synced (extras: " + ", ".join(names) + ")")

        for prefix, action in TIMER_DIRS.items():
            if any(f.startswith(prefix) for f in changed):
                notes.append(f"Timer units changed: run pi_sync with action {action}")

        restart_needed = any(f.startswith(WEB_RESTART_PREFIXES) for f in changed)
        if restart_needed:
            notes.append("RESTART NEEDED: web UI code changed (restart_pi: web)")

        if new_version == old_version:
            version_text = f"v{new_version} (version not bumped)"
        else:
            version_text = f"v{old_version} -> v{new_version}"
        message = (
            f"Updated {version_text} "
            f"({old_sha[:7]} -> {new_sha[:7]}, {len(changed)} files)"
        )
        if restart_needed:
            message += ", restart needed"

        listed = changed[:MAX_LISTED_FILES]
        if len(changed) > MAX_LISTED_FILES:
            listed.append(f"... and {len(changed) - MAX_LISTED_FILES} more")
        details = "\n".join(notes + ["Changed files:"] + listed)
        return (True, message, details)

    except FileNotFoundError as e:
        return (False, "Required tool not found", str(e))
    except subprocess.TimeoutExpired as e:
        return (False, "Command timed out", f"{e.cmd} after {e.timeout}s")
    except Exception as e:
        return (False, "Error during update", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    success, message, details = main()
    print(message)
    print(details)
    raise SystemExit(0 if success else 1)
