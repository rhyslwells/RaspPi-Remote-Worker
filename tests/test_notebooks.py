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
