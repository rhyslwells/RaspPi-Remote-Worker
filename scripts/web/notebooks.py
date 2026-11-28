#!/usr/bin/env python3
"""
Marimo notebooks for the control panel: which ones exist, and the notebook server.

Every `notebooks/<name>.py` in the repo root is one read-only app (marimo "app mode":
viewers can use the widgets but cannot see or edit the code). The control panel lists
them (GET /api/notebooks) and shows one tab per notebook, each an iframe to this server.

    python scripts/web/notebooks.py     # serves them on 127.0.0.1:2718 (PI_NOTEBOOKS_PORT)

The server is its own process and its own systemd unit (notebooks.service), so a heavy
notebook can never take the Run page down. It binds to localhost and is published to the
tailnet only, with `tailscale serve --https=2718`, like the dashboards. Never Funnel.
Design: docs/notebooks.md.
"""

import os
import re
import sys
from pathlib import Path
from typing import Dict, List

NOTEBOOK_DIR = Path(__file__).resolve().parents[2] / "notebooks"
PORT = 2718  # marimo's own default
MOUNT = "/nb"  # marimo does not allow mounting a directory at "/"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def list_notebooks(directory: Path = NOTEBOOK_DIR) -> List[Dict[str, str]]:
    """
    The notebooks to show, by file name. Files starting with '_' and names with odd
    characters are skipped, so the name is always safe to put in a URL.
    """
    if not directory.is_dir():
        return []
    found = []
    for path in sorted(directory.glob("*.py")):
        if _NAME.match(path.stem):
            found.append({"name": path.stem, "title": path.stem.replace("_", " ").replace("-", " ").title()})
    return found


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
