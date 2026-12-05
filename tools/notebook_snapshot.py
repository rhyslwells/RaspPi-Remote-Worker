#!/usr/bin/env python3
"""
One-off snapshot of every stocks marimo notebook as static HTML, for review.

    python tools/notebook_snapshot.py                   # scripts/marimo/html/<today>/ (gitignored) plus index.html
    python tools/notebook_snapshot.py --out D:/notes/stocks-snapshots     # another parent folder
    python tools/notebook_snapshot.py --only stocks_ledger stocks_suggestion
    python tools/notebook_snapshot.py --symbol AAPL     # every notebook sees only that stock (a temporary copy)

Each notebook runs headless against the stocks database in use (data/stocks.db, or STOCKS_DB), which is only
read. The index lists every notebook; one that fails to run is marked FAILED with its error instead of leaving
a blank page, and the exit code is 1 so a broken notebook is never missed. The index also shows how much real
data the database held (it is one count for the database, not one per notebook). Widgets do not respond in
a static page.
"""

import argparse
import html
import os
import sqlite3
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOKS = ROOT / "scripts" / "marimo"
COUNTED = ("bars_1d", "bars_1h", "forecasts", "forecast_evals", "suggestions", "paper_trades", "champions")


def db_path() -> Path:
    return Path(os.environ.get("STOCKS_DB") or ROOT / "data" / "stocks.db")


def data_counts(path: Path) -> dict | None:
    """Row counts of the main tables (read-only), or None when there is no database."""
    if not path.exists():
        return None
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        out = {}
        for table in COUNTED:
            try:
                out[table] = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            except sqlite3.OperationalError:
                out[table] = None  # table not in this schema version
        return out
    finally:
        conn.close()


def focus_copy(source: Path, symbol: str, folder: Path) -> Path:
    """A copy of the database inside ``folder`` that holds only ``symbol`` (the original is only read), so every
    notebook, including the "all stocks" ones, shows that stock. Tables without a symbol column are kept."""
    target = folder / "stocks.db"
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
    try:
        tables = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        with dst:
            if "forecast_evals" in tables:
                dst.execute("DELETE FROM forecast_evals WHERE forecast_id IN (SELECT id FROM forecasts WHERE symbol != ?)", (symbol,))
            if "paper_trades" in tables:
                dst.execute("DELETE FROM paper_trades WHERE forecast_id IN (SELECT id FROM forecasts WHERE symbol != ?)", (symbol,))
            for table in ("suggestions", "forecasts", "bars_1d", "bars_1h", "bars_5m", "champions", "champion_history"):
                if table in tables:
                    dst.execute(f"DELETE FROM {table} WHERE symbol != ?", (symbol,))
            if "model_params" in tables:
                dst.execute("DELETE FROM model_params WHERE symbol NOT IN (?, 'ALL')", (symbol,))
            if "symbols" in tables:
                dst.execute("DELETE FROM symbols WHERE yahoo != ?", (symbol,))
    finally:
        dst.close()
    return target


def export(name: str, out_dir: Path) -> str | None:
    """Run one notebook and write <out_dir>/<name>.html. Returns None on success, else the error text."""
    target = out_dir / f"{name}.html"
    target.unlink(missing_ok=True)
    proc = subprocess.run([sys.executable, "-m", "marimo", "export", "html", str(NOTEBOOKS / f"{name}.py"),
                           "-o", str(target), "--no-include-code", "-f"],
                          capture_output=True, text=True, cwd=ROOT, timeout=600)
    if proc.returncode != 0 or not target.exists():
        return (proc.stderr or proc.stdout or "no output").strip()[-600:]
    return None


def write_index(out_dir: Path, results: dict, counts: dict | None, stamp: str, symbol: str | None = None) -> None:
    items = []
    for name, error in results.items():
        label = html.escape(name.replace("stocks_", "").replace("_", " "))
        if error is None:
            items.append(f'<li><a href="{name}.html">{label}</a></li>')
        else:
            items.append(f"<li><strong>FAILED</strong> {label}<pre>{html.escape(error)}</pre></li>")
    data = ("no database: the notebooks showed their empty state" if counts is None else
            ", ".join(f"{t} {n if n is not None else 'n/a'}" for t, n in counts.items()))
    (out_dir / "index.html").write_text(
        "<!doctype html>\n<meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
        f"<title>Stocks notebooks, snapshot {stamp}</title>\n"
        "<style>body{font:16px system-ui;max-width:40rem;margin:2rem auto;padding:0 1rem}li{margin:.4rem 0}"
        "pre{white-space:pre-wrap;font-size:12px}</style>\n"
        f"<h1>Stocks notebooks, snapshot {stamp}</h1>\n"
        f"<p>Static snapshots (widgets do not respond). {'Only ' + html.escape(symbol) + ' (a copy of the database filtered to that stock). ' if symbol else ''}Rows: "
        f"{html.escape(data)}.</p>\n<ul>\n" + "\n".join(items) + "\n</ul>\n", encoding="utf-8")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Export the stocks notebooks to static HTML")
    p.add_argument("--out", type=Path, default=NOTEBOOKS / "html", help="parent folder; a dated folder is made in it")
    p.add_argument("--only", nargs="+", help="notebook names (no .py) instead of every stocks_* notebook")
    p.add_argument("--symbol", help="Yahoo symbol (e.g. AAPL, SHEL.L): show only this stock in every notebook")
    args = p.parse_args(argv)
    names = args.only or sorted(f.stem for f in NOTEBOOKS.glob("stocks_*.py"))
    stamp = date.today().isoformat()
    out_dir = args.out / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    scratch = None
    if args.symbol:
        scratch = Path(tempfile.mkdtemp(prefix="notebook-snapshot-"))
        os.environ["STOCKS_DB"] = str(focus_copy(db_path(), args.symbol, scratch))
    counts = data_counts(db_path())
    print(f"snapshot to {out_dir}; database {db_path().name}: {counts if counts is not None else 'none'}")
    results = {}
    for name in names:
        results[name] = export(name, out_dir)
        print(f"  {'ok    ' if results[name] is None else 'FAILED'} {name}" + (f": {results[name][-200:]}" if results[name] else ""))
    if scratch:
        shutil.rmtree(scratch, ignore_errors=True)
    write_index(out_dir, results, counts, stamp, args.symbol)
    failed = [n for n, e in results.items() if e]
    print(f"{len(names) - len(failed)} of {len(names)} exported; index: {out_dir / 'index.html'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
