#!/usr/bin/env python3
"""
Send a test notification to the phone (ntfy) after a short delay.
Needs NTFY_TOPIC set on the Pi (see utils/notify.py).
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from utils.notify import notify  # noqa: E402

SECTION = "pi"  # tab on the web page: general, pi or stocks
DESCRIPTION = (
    "Waits the chosen number of seconds, then sends a test notification to the phone "
    "through ntfy. Use it to check notifications reach the phone before the stocks jobs use them."
)
PARAMS = [
    {"name": "delay_seconds", "label": "Delay (seconds)", "type": "int",
     "default": 60, "min": 0, "max": 600,
     "help": "Wait this long before sending, so you can lock the phone first."},
    {"name": "message", "label": "Message", "type": "str",
     "default": "Test notification from the Pi",
     "help": "Text shown in the notification."},
]


def main(params=None):
    """
    Wait, then send one notification.

    Returns:
        tuple: (success: bool, message: str, details: str)
    """
    params = params or {}
    delay = int(params.get("delay_seconds", 60))
    text = str(params.get("message") or "Test notification from the Pi")
    time.sleep(max(0, delay))
    sent, reason = notify("Pi Remote Worker", text, tags="bell")
    if sent:
        return (True, f"Notification sent after {delay}s", reason)
    return (False, "Notification not sent", reason)


if __name__ == "__main__":
    ok, message, details = main()
    print(message)
    print(details)
    sys.exit(0 if ok else 1)
