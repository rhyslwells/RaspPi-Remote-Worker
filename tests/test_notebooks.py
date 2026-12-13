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
    assert listed[0]["group"] == ""


def test_list_notebooks_finds_folders_in_group_order(tmp_path):
    for folder in ("evidence", "results", "zzz_other"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "one.py").write_text("", encoding="utf-8")
    (tmp_path / "results" / "two.py").write_text("", encoding="utf-8")
    (tmp_path / "top.py").write_text("", encoding="utf-8")
    for junk in ("__pycache__", "_scratch", "html"):          # never notebooks
        (tmp_path / junk).mkdir()
        (tmp_path / junk / "x.py").write_text("", encoding="utf-8")
    listed = notebooks.list_notebooks(tmp_path)
    # top level first, then GROUPS order (results before evidence), then anything unknown
    assert [n["name"] for n in listed] == [
        "top", "results/one", "results/two", "evidence/one", "zzz_other/one"]
    assert [n["group"] for n in listed][:3] == ["", "results", "results"]
    headings = notebooks.group_headings(listed)
    assert headings["results"] == notebooks.GROUPS["results"]
    assert headings["zzz_other"] == "Zzz Other"      # a folder with no heading of its own


def test_list_notebooks_missing_folder_is_empty(tmp_path):
    assert notebooks.list_notebooks(tmp_path / "nope") == []


def test_api_lists_the_example_notebook():
    data = web_app.notebook_list()
    assert data["port"] == notebooks.PORT
    assert data["mount"] == notebooks.MOUNT
    assert "system/pulse" in [n["name"] for n in data["notebooks"]]
    assert data["groups"]["system"] == notebooks.GROUPS["system"]


def test_every_notebook_compiles(tmp_path):
    for nb in notebooks.list_notebooks():
        py_compile.compile(
            str(notebooks.NOTEBOOK_DIR.joinpath(*nb["name"].split("/")).with_suffix(".py")),
            cfile=str(tmp_path / (nb["name"].replace("/", "-") + ".pyc")),
            doraise=True,
        )


def test_every_notebook_is_in_a_known_folder():
    """A new notebook belongs in one of the GROUPS folders, so the tab can head it."""
    for nb in notebooks.list_notebooks():
        assert nb["group"] in notebooks.GROUPS, nb["name"]


def test_every_notebook_reaches_the_shared_code():
    """Notebooks are two levels under scripts/, so they must put scripts/ on the path with parents[1]."""
    for nb in notebooks.list_notebooks():
        text = notebooks.NOTEBOOK_DIR.joinpath(*nb["name"].split("/")).with_suffix(".py").read_text(
            encoding="utf-8")
        assert "mo.notebook_dir().parents[1]" in text, nb["name"]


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
    assert by_name["c"] == {"name": "c", "group": "", "title": "C", "description": ""}


def test_example_notebook_has_a_description():
    pulse = {n["name"]: n for n in notebooks.list_notebooks()}["system/pulse"]
    assert pulse["title"] == "Pi health"
    assert "pulse-sample.timer" in pulse["description"]


def test_description_keeps_underscores_in_names():
    pulse = {n["name"]: n for n in notebooks.list_notebooks()}["system/pulse"]
    assert "pulse_monitor.db" in pulse["description"]


def test_every_notebook_still_has_a_title_and_description():
    """The control panel card reads both from the first mo.md string literal in the file: a rebuilt
    notebook that puts anything else above that cell loses its card silently."""
    for nb in notebooks.list_notebooks():
        assert nb["title"] and nb["description"], nb["name"]


def test_every_notebook_is_on_the_spine():
    """Every page: the shared helper, the two collapsed blocks, the stylesheet and a tab title.
    A failure names the notebook that is missing one, which is what a new notebook will hit."""
    for nb in notebooks.list_notebooks():
        text = notebooks.NOTEBOOK_DIR.joinpath(*nb["name"].split("/")).with_suffix(".py").read_text(
            encoding="utf-8")
        assert "notebook_ui" in text, nb["name"]
        assert "ui.about(" in text and "ui.foot(" in text, nb["name"]
        assert 'css_file="../_theme.css"' in text and "app_title=" in text, nb["name"]


def test_every_notebook_answers_its_own_question_and_guides_every_plot():
    """The spine's point: an answer at the top, and every section carrying the three note labels.
    ui.section requires good/bad/unclear by keyword, so counting the calls is enough."""
    for nb in notebooks.list_notebooks():
        text = notebooks.NOTEBOOK_DIR.joinpath(*nb["name"].split("/")).with_suffix(".py").read_text(
            encoding="utf-8")
        assert "ui.answer(" in text, nb["name"]
        assert text.count("ui.section(") >= 1, nb["name"]
