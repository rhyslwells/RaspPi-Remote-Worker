#!/usr/bin/env python3
"""
Marimo notebooks for the control panel: which ones exist, and the notebook server.

Every `scripts/marimo/<folder>/<name>.py` is one read-only app (marimo "app mode":
viewers can use the widgets but cannot see or edit the code). The folder says what the notebook is
about and becomes a heading on the tab; marimo serves a nested path, so the notebook is at
`/nb/<folder>/<name>/`. The control panel lists them (GET /api/notebooks) and shows one card per
notebook, each opening in its own browser tab.

    python scripts/web/notebooks.py     # serves them on 127.0.0.1:2718 (PI_NOTEBOOKS_PORT)

The server is its own process and its own systemd unit (notebooks.service), so a heavy
notebook can never take the Run page down. It binds to localhost and is published to the
tailnet only, with `tailscale serve --https=2718`, like the dashboards. Never Funnel.
Design: docs/notebooks.md.
"""

import ast
import inspect
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NOTEBOOK_DIR = Path(__file__).resolve().parents[1] / "marimo"
PORT = 2718  # marimo's own default
MOUNT = "/nb"  # marimo does not allow mounting a directory at "/"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_NOT_NOTEBOOKS = frozenset({"html"})  # tools/notebook_snapshot.py writes scripts/marimo/html/<date>/

# The folders of scripts/marimo/, in the order the tab shows them, with the heading each one gets.
# A folder not listed here still works: it goes last, under its own name. Notebooks at the top level
# (no folder) come first, under no heading.
GROUPS: Dict[str, str] = {
    "results": "Results: what following the suggestions earned",
    "forecasts": "Forecasts: what a model says, and how good it is",
    "models": "Models: which one, and why",
    "evidence": "Evidence: what the data can and cannot settle",
    "system": "The Pi itself",
}


def _describe(path: Path) -> Tuple[Optional[str], str]:
    """
    (title, description) for the card, read from the notebook's source without running it:
    the module docstring if there is one, otherwise the first `mo.md(...)` cell with a text literal. A
    leading "# Heading" line becomes the title, the rest (first 400 characters, markdown
    marks removed) the description.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return None, ""
    text = ast.get_docstring(tree)
    if not text:
        found = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "md" and node.args
            and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
        ]
        if found:
            first = min(found, key=lambda node: node.lineno)
            text = inspect.cleandoc(first.args[0].value)
    if not text:
        return None, ""
    lines = text.strip().splitlines()
    title = None
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip().replace("`", "") or None
        lines = lines[1:]
    body = " ".join(" ".join(lines).split())
    body = re.sub(r"`|\*\*", "", body)  # keep single * and _ : they appear in names
    return title, body[:400]


def list_notebooks(directory: Path = NOTEBOOK_DIR) -> List[Dict[str, str]]:
    """
    The notebooks to show, in GROUPS order then by file name. Each is {name, group, title, description},
    where ``name`` is the path under scripts/marimo/ without the extension ("results/headline"), which is
    also its path under /nb/, and ``group`` is the folder ("" for one at the top level).

    Subfolders are walked at any depth. A path segment starting with '_' or holding odd characters is
    skipped, so every name is safe to put in a URL: that also keeps out `__pycache__` and `__marimo__`.
    The snapshot folder (`html/`) is skipped by name.
    """
    if not directory.is_dir():
        return []
    order = {name: i for i, name in enumerate(GROUPS)}
    found = []
    for path in directory.rglob("*.py"):
        parts = path.relative_to(directory).with_suffix("").parts
        if not all(_NAME.match(part) for part in parts) or parts[0] in _NOT_NOTEBOOKS:
            continue
        title, description = _describe(path)
        stem = parts[-1]
        found.append({
            "name": "/".join(parts),
            "group": "/".join(parts[:-1]),
            "title": title or stem.replace("_", " ").replace("-", " ").title(),
            "description": description,
        })
    # top level first, then the known folders in their own order, then anything else alphabetically
    return sorted(found, key=lambda n: (bool(n["group"]), order.get(n["group"], len(order)), n["group"],
                                        n["name"]))


def group_headings(listed: Optional[List[Dict[str, str]]] = None) -> Dict[str, str]:
    """The heading for each folder in use: the one from GROUPS, or the folder name tidied up."""
    listed = list_notebooks() if listed is None else listed
    out = {}
    for nb in listed:
        group = nb["group"]
        if group and group not in out:
            out[group] = GROUPS.get(group) or group.replace("_", " ").replace("-", " ").replace("/", " / ").title()
    return out


def service_status() -> Dict[str, Any]:
    """
    Is the notebook server up, and will it start at boot?
    `running` is the real test: something answers on localhost. `enabled` comes from
    systemd: True (starts at boot), False (installed but disabled), None (not installed,
    or not on the Pi, where there is no systemd to ask).
    """
    port = int(os.environ.get("PI_NOTEBOOKS_PORT", str(PORT)))
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            running = True
    except OSError:
        running = False
    enabled = None
    if sys.platform.startswith("linux"):
        try:
            out = subprocess.run(
                ["/usr/bin/systemctl", "is-enabled", "notebooks.service"],
                capture_output=True, text=True, timeout=5, check=False,
            ).stdout.strip()
            enabled = True if out in ("enabled", "enabled-runtime", "static") else (
                False if out == "disabled" else None)
        except (OSError, subprocess.SubprocessError):
            pass
    return {"running": running, "enabled": enabled}


def build_app(directory: Path = NOTEBOOK_DIR):
    """The ASGI app serving every notebook in `directory` at /nb/<name>/ (read-only)."""
    import marimo

    builder = marimo.create_asgi_app()
    builder = builder.with_dynamic_directory(path=MOUNT, directory=str(directory))
    return builder.build()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        build_app(),
        host=os.environ.get("PI_NOTEBOOKS_HOST", "127.0.0.1"),
        port=int(os.environ.get("PI_NOTEBOOKS_PORT", str(PORT))),
    )
    sys.exit(0)
