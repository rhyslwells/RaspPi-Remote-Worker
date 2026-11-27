#!/usr/bin/env python3
"""Entry point for the stocks collector. See stocks/collector/cli.py for usage."""

import sys
from pathlib import Path

# Same pattern as the grid collector: put scripts/ on the path so `stocks` imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stocks.collector.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
