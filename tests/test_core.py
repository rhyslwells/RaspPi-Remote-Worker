"""
Offline tests for the small pure pieces that the live services rely on.

Nothing here touches the Pi or the real data/ folder.
Run from the repo root:  uv run pytest
"""

import logging
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from utils import collector_base as base
from utils import health_metrics, script_db
from utils.params import NOT_TASK_SCRIPTS, coerce_params, field_options

# --- parameters ---------------------------------------------------------------


def test_coerce_params_converts_and_defaults():
    spec = [
        {"name": "start", "type": "int", "required": True},
        {"name": "mode", "type": "choice", "options": ["a", "b"], "default": "a"},
    ]
    values, errors = coerce_params(spec, {"start": "5"})
    assert errors == []
    assert values == {"start": 5, "mode": "a"}


def test_coerce_params_reports_bad_values():
    spec = [{"name": "start", "type": "int", "required": True, "min": 0}]
    _, errors = coerce_params(spec, {"start": "x"})
    assert errors
    _, errors = coerce_params(spec, {})
    assert errors
    _, errors = coerce_params(spec, {"start": "-1"})
    assert errors


def test_runner_is_not_a_task_script_any_more():
    assert "run_script" in NOT_TASK_SCRIPTS
    assert "pulse_monitor" in NOT_TASK_SCRIPTS


# --- the data folder and the run timestamp ------------------------------------


def test_database_choices_follow_the_data_folder(tmp_path, monkeypatch):
    """The form's database list reads the same folder the runner writes to, not a copy of the default."""
    for name in ("alpha.db", "beta.db"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "notes.txt").write_text("x")
    monkeypatch.setattr(script_db, "DATA_DIR", tmp_path)
    assert field_options({"options_from": "databases"}) == ["alpha", "beta"]
    monkeypatch.setattr(script_db, "DATA_DIR", tmp_path / "missing")
    assert field_options({"options_from": "databases"}) == []


def test_script_db_reads_the_data_folder_from_the_environment(tmp_path):
    """PI_CONTROL_DATA is applied once, by script_db itself, so the runner, the web UI and the scripts agree."""
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    probe = "import sys; sys.path.insert(0, sys.argv[1]); from utils import script_db; print(script_db.DATA_DIR)"
    env = {**os.environ, "PI_CONTROL_DATA": str(tmp_path)}
    out = subprocess.run([sys.executable, "-I", "-c", probe, str(scripts)], env=env, capture_output=True,
                         text=True, check=True).stdout.strip()
    assert Path(out) == tmp_path
    env.pop("PI_CONTROL_DATA")
    out = subprocess.run([sys.executable, "-I", "-c", probe, str(scripts)], env=env, capture_output=True,
                         text=True, check=True).stdout.strip()
    assert Path(out) == scripts.parent / "data"


def test_now_text_uses_the_one_shared_format():
    assert datetime.strptime(script_db.now_text(), script_db.TIME_FORMAT)


# --- script discovery ---------------------------------------------------------


def test_web_engine_lists_task_scripts_only():
    from web import engine

    names = set(engine.discover())
    assert {"prime_hunter", "db_report", "restart_pi", "test_connection"} <= names
    assert not names & NOT_TASK_SCRIPTS
    assert "runner" not in names


# --- health metrics -----------------------------------------------------------


def _metrics(**over):
    base_metrics = {
        "cpu_temp_c": 50.0, "load_1m": 0.1, "mem_used_pct": 20.0,
        "disk_used_pct": 40.0, "uptime_h": 1.0, "throttled": 0,
    }
    return {**base_metrics, **over}


def test_find_warnings_healthy():
    assert health_metrics.find_warnings(_metrics(), 75, 10) == []


def test_find_warnings_each_breach():
    assert health_metrics.find_warnings(_metrics(cpu_temp_c=80), 75, 10)
    assert health_metrics.find_warnings(_metrics(disk_used_pct=95), 75, 10)
    assert health_metrics.find_warnings(_metrics(throttled=0x1), 75, 10)


def test_find_warnings_ignores_unreadable_metrics():
    none = _metrics(cpu_temp_c=None, disk_used_pct=None, throttled=None)
    assert health_metrics.find_warnings(none, 75, 10) == []


# --- shared collector code ----------------------------------------------------

MIGRATIONS = [
    "CREATE TABLE t (k TEXT PRIMARY KEY, v INTEGER);"
    "CREATE TABLE collector_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT,"
    " started_at TEXT, finished_at TEXT, duration_s REAL, success INTEGER,"
    " rows_written INTEGER, error TEXT);",
]
LOG = logging.getLogger("test")


def test_connect_migrates_and_upsert_is_idempotent(tmp_path):
    conn = base.connect(tmp_path / "x.db", MIGRATIONS, "x.db", LOG)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    with conn:
        base.upsert(conn, "t", [{"k": "a", "v": 1}, {"k": "b", "v": 2}])
        base.upsert(conn, "t", [{"k": "a", "v": 10}])
    assert dict(conn.execute("SELECT k, v FROM t").fetchall()) == {"a": 10, "b": 2}


def test_upsert_rejects_unknown_table_and_column(tmp_path):
    conn = base.connect(tmp_path / "x.db", MIGRATIONS, "x.db", LOG)
    with pytest.raises(ValueError):
        base.upsert(conn, "nope; DROP TABLE t", [{"k": "a"}])
    with pytest.raises(ValueError):
        base.upsert(conn, "t", [{"k": "a", "bad": 1}])


def test_connect_refuses_newer_schema(tmp_path):
    path = tmp_path / "x.db"
    base.connect(path, MIGRATIONS, "x.db", LOG).close()
    with pytest.raises(RuntimeError):
        base.connect(path, [], "x.db", LOG)


def test_read_only_connection_cannot_write(tmp_path):
    path = tmp_path / "x.db"
    base.connect(path, MIGRATIONS, "x.db", LOG).close()
    ro = base.connect_ro(path)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO t VALUES ('a', 1)")


def test_record_run_truncates_error(tmp_path):
    conn = base.connect(tmp_path / "x.db", MIGRATIONS, "x.db", LOG)
    base.record_run(conn, "job", base.utc_now(), 1.234, False, 0, "e" * 900)
    row = conn.execute("SELECT success, duration_s, length(error) FROM collector_runs").fetchone()
    assert tuple(row) == (0, 1.23, 500)


def test_job_lock_blocks_second_run_and_releases(tmp_path):
    with base.JobLock(tmp_path, "g_elexon", 900, LOG) as lock:
        with pytest.raises(base.Locked):
            with base.JobLock(tmp_path, "g_elexon", 900, LOG):
                pass
        assert lock.path.exists()
    assert not lock.path.exists()


def test_job_lock_takes_over_a_stale_lock(tmp_path):
    (tmp_path / "g_x.lock").write_text("123")
    with base.JobLock(tmp_path, "g_x", 0, LOG):  # stale after 0 s
        pass


def test_utc_round_trip():
    ts = base.utc_now()
    assert base.parse_utc(ts).strftime(base.UTC_FMT) == ts
