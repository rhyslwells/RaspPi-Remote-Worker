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
