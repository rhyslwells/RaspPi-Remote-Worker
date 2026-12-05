"""
Phone notifications through ntfy (https://ntfy.sh). Standard library only.

The topic name is the only secret: set NTFY_TOPIC in the environment or as a line
`NTFY_TOPIC=...` in the repo's gitignored `.env`. Optional NTFY_SERVER (default
https://ntfy.sh). Install the ntfy app on the phone and subscribe to the same topic.

notify() never raises, so a failed notification cannot break the job that sent it.
"""

import os
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SERVER = "https://ntfy.sh"


def _setting(name: str) -> Optional[str]:
    """An environment variable, else a NAME=value line in the repo's .env."""
    if name in os.environ:  # authoritative, even when empty (tests set it empty to disable)
        return os.environ[name].strip() or None
    try:
        for line in (REPO_ROOT / ".env").read_text(encoding="utf-8").splitlines():
            key, sep, rest = line.partition("=")
            if sep and key.strip() == name:
                return rest.strip().strip("\"'") or None
    except OSError:
        pass
    return None


def notify(title: str, message: str, priority: int = 3, tags: str = "") -> Tuple[bool, str]:
    """
    Send one notification.

    Args:
        title: Bold first line (ASCII or UTF-8)
        message: Body text
        priority: 1 (min) to 5 (urgent); 3 is default
        tags: Comma separated ntfy tags or emoji short codes, e.g. "chart_with_upwards_trend"

    Returns:
        Tuple of (sent: bool, reason: str)
    """
    topic = _setting("NTFY_TOPIC")
    if not topic:
        return (False, "NTFY_TOPIC is not set (env var or .env)")
    server = (_setting("NTFY_SERVER") or DEFAULT_SERVER).rstrip("/")
    headers = {"Title": title.encode("utf-8").decode("latin-1", "replace"),
               "Priority": str(priority)}
    if tags:
        headers["Tags"] = tags
    request = urllib.request.Request(
        f"{server}/{topic}", data=message.encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return (200 <= response.status < 300, f"HTTP {response.status}")
    except Exception as error:  # network down, DNS, HTTP error: never break the caller
        return (False, f"{type(error).__name__}: {error}")
