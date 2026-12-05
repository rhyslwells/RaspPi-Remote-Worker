"""Put scripts/ on the import path, the way the task scripts and the services do."""

import os
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

# Tests never send real phone notifications, whatever the local .env says.
os.environ["NTFY_TOPIC"] = ""
