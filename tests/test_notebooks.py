"""Notebook listing for the control panel tabs (offline; marimo itself is not needed)."""

import py_compile

from web import app as web_app
from web import notebooks


def test_list_notebooks_skips_odd_names(tmp_path):
    for name in ("pulse.py", "my_notes.py", "_scratch.py", "bad name.py", "x.y.py", "notes.txt"):
        (tmp_path / name).write_text("", encoding="utf-8")
    listed = notebooks.list_notebooks(tmp_path)
    assert [n["name"] for n in listed] == ["my_notes", "pulse"]
    assert listed[0]["title"] == "My Notes"


def test_list_notebooks_missing_folder_is_empty(tmp_path):
    assert notebooks.list_notebooks(tmp_path / "nope") == []


def test_api_lists_the_example_notebook():
    data = web_app.notebook_list()
    assert data["port"] == notebooks.PORT
    assert data["mount"] == notebooks.MOUNT
    assert "pulse" in [n["name"] for n in data["notebooks"]]


def test_every_notebook_compiles(tmp_path):
    for nb in notebooks.list_notebooks():
        py_compile.compile(
            str(notebooks.NOTEBOOK_DIR / f"{nb['name']}.py"),
            cfile=str(tmp_path / f"{nb['name']}.pyc"),
            doraise=True,
        )


def test_service_status_shape_and_api():
    status = notebooks.service_status()
    assert set(status) == {"running", "enabled"}
    assert isinstance(status["running"], bool)
    assert status["enabled"] in (True, False, None)
    assert web_app.notebook_list()["service"].keys() == status.keys()


def test_service_status_not_running_on_a_closed_port(monkeypatch):
    monkeypatch.setenv("PI_NOTEBOOKS_PORT", "1")  # nothing listens on port 1
    assert notebooks.service_status()["running"] is False


def test_pi_sync_offers_install_notebooks():
    import pi_sync

    assert "install_notebooks" in pi_sync.INSTALLERS
    assert "install_notebooks" in pi_sync.PARAMS[0]["options"]
    assert (pi_sync.REPO_ROOT / pi_sync.INSTALLERS["install_notebooks"][1]).is_file()


def test_title_and_description_come_from_the_first_markdown_cell(tmp_path):
    (tmp_path / "a.py").write_text(
        'import marimo as mo\n\n\ndef _():\n    mo.md("""\n    # Pi health\n\n'
        '    Samples from `pulse.db`, **read only**.\n    """)\n',
        encoding="utf-8",
    )
    (tmp_path / "b.py").write_text('"""Docstring wins.\n\nSecond line."""\nx = 1\n', encoding="utf-8")
    (tmp_path / "c.py").write_text("this is not python(\n", encoding="utf-8")
    by_name = {n["name"]: n for n in notebooks.list_notebooks(tmp_path)}
    assert by_name["a"]["title"] == "Pi health"
    assert by_name["a"]["description"] == "Samples from pulse.db, read only."
    assert by_name["b"]["description"].startswith("Docstring wins.")
    assert by_name["c"] == {"name": "c", "title": "C", "description": ""}


def test_example_notebook_has_a_description():
    pulse = {n["name"]: n for n in notebooks.list_notebooks()}["pulse"]
    assert pulse["title"] == "Pi health"
    assert "pulse-sample.timer" in pulse["description"]


def test_description_keeps_underscores_in_names():
    pulse = {n["name"]: n for n in notebooks.list_notebooks()}["pulse"]
    assert "pulse_monitor.db" in pulse["description"]
