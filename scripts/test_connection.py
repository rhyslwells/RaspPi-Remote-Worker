#!/usr/bin/env python3
"""
Test Connection Script
Checks that this machine can sign in to the Google Sheet through the Control Panel
class and open its Log tab. Changes nothing.
"""

import sys
from pathlib import Path

# Add parent directory to path to import utils
sys.path.insert(0, str(Path(__file__).parent))

from utils.control_panel import ControlPanel

SECTION = "general"  # tab on the web page: general, pi, grid or stocks
DESCRIPTION = (
    "Checks the Google Sheet mirror, which is deprecated: that this machine can sign in "
    "and open the Log tab. Runs work without it; the Sheet only receives a copy of each "
    "result. It changes nothing. It has no parameters."
)


def main():
    """
    Test the connection to the Google Sheet using the Control Panel.

    Returns:
        tuple: (success: bool, message: str, details: str)
    """
    try:
        print("Testing Google Sheets connection...")
        ControlPanel(
            spreadsheet_name="RaspPI-Remote-Worker",
            credentials_path="credentials.json",
        )
        print("Connected to Google Sheets successfully!")
        return (
            True,
            "Connection test successful",
            "Successfully authenticated with Google Sheets API and opened the Log sheet",
        )
    except FileNotFoundError as e:
        return (False, "File not found", str(e))
    except Exception as e:  # noqa: BLE001 - report any failure to the caller
        return (False, "Connection failed", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    ok, message, details = main()
    print(f"{'OK' if ok else 'FAILED'}: {message}\n{details}")
    sys.exit(0 if ok else 1)
