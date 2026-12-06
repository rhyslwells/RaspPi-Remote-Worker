"""The Docs tab's file access: only README and docs/*.md, never notes.md or other paths."""

from web import app as web_app
from web import docs


def test_lists_readme_and_docs_but_never_notes(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text("# Project\n", encoding="utf-8")
    (tmp_path / "docs" / "faq.md").write_text("# Questions\n", encoding="utf-8")
    (tmp_path / "docs" / "notes.md").write_text("# private\n", encoding="utf-8")
    monkeypatch.setattr(docs, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(docs, "DOCS_DIR", tmp_path / "docs")
    assert [d["name"] for d in docs.list_docs()] == ["README", "faq"]
    assert docs.list_docs()[1]["title"] == "Questions"
    assert docs.read_doc("notes") is None
    assert docs.read_doc("Notes") is None
    assert docs.read_doc("faq") == "# Questions\n"


def test_every_name_in_the_tab_order_is_a_real_doc():
    """ORDER once listed docs that had been renamed away, so the tab order silently ignored them."""
    for name in docs.ORDER:
        assert docs._path(name) is not None, f"{name!r} is in docs.ORDER but is not a doc"


def test_rejects_paths_and_unknown_names():
    for bad in ("../pyproject", r"..\pyproject", "docs/faq", "faq.md", "", "nope", "-x"):
        assert docs.read_doc(bad) is None


def test_api_serves_a_real_doc_and_404s_others():
    names = [d["name"] for d in web_app.doc_list()]
    assert "README" in names and "notes" not in names
    assert "text" in web_app.doc_text("README")
    assert web_app.doc_text("notes").status_code == 404
    assert web_app.doc_text("..").status_code == 404
