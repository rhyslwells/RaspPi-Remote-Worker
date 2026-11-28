#!/usr/bin/env python3
"""
The control panel's Docs tab: lists and reads the repository's markdown docs.

Read only. Only README.md and the top-level `docs/*.md` files are offered, by name from
a fixed pattern, so a request can never reach another file. `docs/notes.md` is private
(gitignored scratch) and is never served. Rendering happens in the page.
"""

import re
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
PRIVATE = {"notes"}
ORDER = ["README", "web-ui", "scripts", "setup", "faq", "notebooks", "grid", "stocks",
         "improvements", "script_ideas"]
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def _path(name: str) -> Optional[Path]:
    """The file for a doc name, or None if it is not an offered doc."""
    if not _NAME.match(name) or name.lower() in PRIVATE:
        return None
    path = REPO_ROOT / "README.md" if name == "README" else DOCS_DIR / f"{name}.md"
    return path if path.is_file() else None


def _title(path: Path, fallback: str) -> str:
    try:
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.startswith("# "):
                    return line[2:].strip()
    except OSError:
        pass
    return fallback


def list_docs() -> List[Dict[str, str]]:
    names = ["README"] + sorted(p.stem for p in DOCS_DIR.glob("*.md")) if DOCS_DIR.is_dir() else ["README"]
    names = [n for n in names if _path(n)]
    names.sort(key=lambda n: ORDER.index(n) if n in ORDER else len(ORDER))
    return [{"name": n, "title": _title(_path(n), n)} for n in names]


def read_doc(name: str) -> Optional[str]:
    """The markdown text of an offered doc, or None."""
    path = _path(name)
    if path is None:
        return None
    return path.read_text(encoding="utf-8", errors="replace")
