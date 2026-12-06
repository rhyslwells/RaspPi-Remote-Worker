"""
What the stocks_*.py task scripts share: call one of the stocks command lines from a web run, and
read back how that run was recorded.

The collector and forecaster command lines print their result and return an exit code, and argparse
exits instead of returning. A task script has to turn all of that into (success, message, details).
"""

import contextlib
import io
import logging
import sqlite3
from typing import Callable, List, Optional, Tuple

from stocks.collector import db

logger = logging.getLogger(__name__)


def run_cli(entry: Callable[[List[str]], int], argv: List[str]) -> Tuple[int, str, Optional[str]]:
    """
    Call ``entry(argv)`` (a command line's ``main``) and capture what it prints.

    Returns ``(exit code, printed text, error)``. argparse rejecting the arguments (SystemExit) comes back
    as its exit code (2 when it carries none). Any other exception comes back as ``error``, "Type: message"
    (a bad ticker name, no database yet), with exit code 1; ``error`` is None otherwise.
    """
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = entry(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:  # noqa: BLE001 - reported to the caller, which names the failing step
        return 1, out.getvalue().strip(), f"{type(exc).__name__}: {exc}"
    return code, out.getvalue().strip(), None


def last_run(job: str) -> Optional[sqlite3.Row]:
    """
    The newest ``collector_runs`` row for ``job`` (rows_written, duration_s, error), where the command
    line recorded how it went. None when there is none or the database cannot be read: the summary is
    a nicety, so a read problem is logged and never fails the task.
    """
    try:
        conn = db.connect_ro()
        try:
            return conn.execute(
                "SELECT rows_written, duration_s, error FROM collector_runs WHERE job=? ORDER BY id DESC LIMIT 1",
                (job,),
            ).fetchone()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not read the run summary of %s: %s: %s", job, type(exc).__name__, exc)
        return None
