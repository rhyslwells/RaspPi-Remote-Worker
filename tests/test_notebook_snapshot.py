"""tools/notebook_snapshot.py: a failing notebook is marked FAILED and the exit code is 1 (no marimo run needed)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import notebook_snapshot as snap  # noqa: E402


def test_missing_database_and_a_failed_notebook(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("STOCKS_DB", str(tmp_path / "none.db"))
    assert snap.data_counts(snap.db_path()) is None
    monkeypatch.setattr(snap, "export", lambda name, out: "boom" if name == "bad" else (out / f"{name}.html").write_text("x") and None)
    assert snap.main(["--out", str(tmp_path), "--only", "good", "bad"]) == 1
    index = next(tmp_path.glob("*/index.html")).read_text(encoding="utf-8")
    assert "FAILED</strong> bad" in index and "boom" in index and 'href="good.html"' in index
    assert "no database" in index


def test_counts_a_real_schema(tmp_path, monkeypatch):
    from stocks.collector import db

    path = tmp_path / "stocks.db"
    db.connect(path).close()
    counts = snap.data_counts(path)
    assert counts["forecasts"] == 0 and counts["suggestions"] == 0


def test_symbol_focus_keeps_only_that_stock(tmp_path):
    import sqlite3

    from stocks.collector import db

    src = tmp_path / "stocks.db"
    conn = db.connect(src)
    with conn:
        for sym in ("AAPL", "SHEL.L"):
            conn.execute("INSERT INTO symbols VALUES (?, ?, 'X', 'USD', 'UTC')", (sym, sym))
            conn.execute("INSERT INTO bars_1d (symbol, date, close) VALUES (?, '2026-01-01', 1)", (sym,))
            conn.execute("INSERT INTO forecasts (symbol, model, issued_at, horizon_bars, bar_size, target_ts, last_close, "
                         "pred_close, direction) VALUES (?, 'naive', 't', 1, '1d', 'u', 1, 1, 'no_trade')", (sym,))
    conn.close()
    out = snap.focus_copy(src, "AAPL", tmp_path / "scratch" if (tmp_path / "scratch").mkdir() is None else tmp_path)
    copy = sqlite3.connect(out)
    assert [r[0] for r in copy.execute("SELECT DISTINCT symbol FROM forecasts")] == ["AAPL"]
    assert copy.execute("SELECT count(*) FROM symbols").fetchone()[0] == 1
    assert sqlite3.connect(src).execute("SELECT count(*) FROM forecasts").fetchone()[0] == 2  # the original is untouched
