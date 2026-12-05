#!/usr/bin/env python3
"""
Send the stocks suggestions to the phone (ntfy) on demand.
"""

import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

SECTION = "stocks"  # tab on the web page: general, pi or stocks
DASHBOARD = "/"  # page on the stocks dashboard that shows the result (Suggestions)
DESCRIPTION = (
    "Sends the latest suggestions of a stock's champion (assigned) model to the phone through ntfy: "
    "for each hold length (1, 2, 5, 10 and 21 trading days) whether to buy, sell short or stay out, with "
    "the expected move and profit on the GBP stake. Pick one stock, or All for the same message the "
    "09:00 UTC timer sends. Needs NTFY_TOPIC set (see notify_test). It reads the database and changes nothing."
)
PARAMS = [
    {"name": "symbol", "label": "Stock", "type": "choice", "options_from": "watchlist",
     "required": False,
     "help": "The stock to send suggestions for. Leave empty for every stock."},
]


def main(params=None):
    from stocks import forecast

    symbol = ((params or {}).get("symbol") or "").strip()
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = forecast.main(["notify", *(["--symbol", symbol] if symbol else [])])
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:  # no database yet, for example
        return False, "stocks notify failed", f"{type(exc).__name__}: {exc}"
    details = out.getvalue().strip()
    if code != 0:
        return False, "stocks notify failed", details
    return True, f"Sent suggestions for {symbol or 'all stocks'} to the phone", details


if __name__ == "__main__":
    ok, message, details = main()
    print(message)
    print(details)
    sys.exit(0 if ok else 1)
