"""scripts/utils/notebook_ui.py: the app-mode spine every marimo notebook is built on.

Needs marimo and plotly (the ``notebooks`` extra), so it skips where they are absent.
Surfaces are marimo's own ``--background``: #ffffff in light, #181c1a in dark.
"""

import pytest

pytest.importorskip("marimo")
pytest.importorskip("plotly")

import marimo as mo  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from utils import notebook_ui as ui  # noqa: E402

LIGHT_SURFACE = "#ffffff"
DARK_SURFACE = "#181c1a"


def test_formatters_render_none_and_nan_as_a_dash():
    assert ui.pct(None) == "-" and ui.bps(float("nan")) == "-" and ui.gbp(None) == "-"
    assert ui.count(None) == "-"
    assert ui.pct(0.0123) == "+1.23%" and ui.bps(-12.3) == "-12.3 bps"
    assert ui.gbp(-4.5) == "-£4.50" and ui.count(1234) == "1,234"


def test_badge_names_the_threshold_it_applied():
    html = ui.badge("warn", "interval includes zero", "80% interval above zero").text
    assert "interval includes zero" in html
    assert "80% interval above zero" in html
    assert 'data-state="warn"' in html


def test_badge_without_a_threshold_says_only_what_it_was_given():
    html = ui.badge("good", "every collector is fresh").text
    assert "every collector is fresh" in html and 'data-state="good"' in html


def test_answer_requires_a_threshold():
    with pytest.raises(TypeError):
        ui.answer("good", "it works")


def test_state_must_be_known():
    with pytest.raises(ValueError):
        ui.badge("excellent", "x")


def test_notes_renders_the_three_labels_in_order():
    html = ui.notes("how", good="g", bad="b", unclear="u").text
    assert html.index("Good sign") < html.index("Bad sign") < html.index("Can't tell yet")
    assert "How to read this" in html and "What good looks like" in html


def test_section_puts_the_numbers_last_and_collapsed():
    html = ui.section("H", mo.md("the body"), how_to_read="h", good="g", bad="b", unclear="u",
                      numbers=mo.md("| a |\n|---|\n| 1 |")).text
    assert "The numbers" in html
    assert html.index("the body") < html.index("The numbers")


def test_section_without_numbers_has_no_numbers_accordion():
    html = ui.section("H", mo.md("the body"), how_to_read="h", good="g", bad="b", unclear="u").text
    assert "The numbers" not in html


def test_missing_renders_without_data():
    assert "No stock data yet" in ui.missing("No stock data yet: stocks.db does not exist.").text


def test_about_is_collapsed_under_one_known_label():
    assert "What this page is for" in ui.about("why this page exists").text


def test_glossary_only_lists_the_terms_asked_for():
    html = ui.foot("sources", terms=("bps",)).text
    assert "bps" in html and "pinball" not in html


def test_glossary_rejects_an_unknown_term():
    with pytest.raises(KeyError):
        ui.foot("sources", terms=("not a term",))


def test_see_also_links_into_the_notebook_mount():
    assert "/nb/results/ledger/" in ui.foot("s", see_also=("results/ledger",)).text


def test_foot_always_says_where_the_numbers_come_from():
    assert "Where the numbers come from" in ui.foot("read from stocks.db").text


def test_palette_contrast_on_both_backgrounds():
    for colour in ui.PALETTE + (ui.BASELINE,):
        assert ui.contrast(colour, DARK_SURFACE) >= 3.0, colour
        assert ui.contrast(colour, LIGHT_SURFACE) >= 3.0, colour


def test_status_colours_contrast_on_both_backgrounds():
    for state, colour in ui.STATUS.items():
        assert ui.contrast(colour, DARK_SURFACE) >= 3.0, state
        assert ui.contrast(colour, LIGHT_SURFACE) >= 3.0, state


def test_every_state_has_a_status_colour():
    assert set(ui.STATUS) == set(ui.STATES)


def test_figure_is_theme_neutral_and_does_not_trap_a_touch():
    fig = go.Figure(go.Bar(x=["a"], y=[1]))
    ui.figure(fig, height=300)
    assert fig.layout.paper_bgcolor == "rgba(0,0,0,0)"
    assert fig.layout.plot_bgcolor == "rgba(0,0,0,0)"
    assert fig.layout.dragmode is False
    assert fig.layout.height == 300


def test_the_mount_matches_the_notebook_server():
    """see_also links are built from MOUNT; if the server ever moves, these links must move with it."""
    from web import notebooks

    assert ui.MOUNT == notebooks.MOUNT


# ---- the stylesheet the notebooks load, and the contract it has with this module ----

def _theme_css():
    from pathlib import Path

    return (Path(__file__).resolve().parents[1] / "scripts" / "marimo" / "_theme.css").read_text("utf-8")


def test_the_theme_styles_every_state_the_helper_emits():
    """badge() writes data-state="<state>"; the stylesheet must have a rule for each one."""
    css = _theme_css()
    for state in ui.STATES:
        assert f'[data-state="{state}"]' in css, state


def test_the_theme_hides_the_plotly_modebar():
    """figure() relies on this instead of making every chart a stateful mo.ui.plotly element."""
    assert ".modebar" in _theme_css()


def test_the_theme_lets_a_wide_table_scroll_sideways():
    """A 10-column table on a phone swipes; it must never be squashed to fit."""
    assert "overflow-x" in _theme_css()


# ---- the page-level answer for the headline measure (results/headline.py) ----

def test_answer_is_unknown_when_the_interval_is_missing():
    state, text, threshold = ui.headline_answer(
        [{"hold": 5, "edge": 0.01, "edge_lo": None, "edge_hi": None, "independent": 3, "verdict": False}])
    assert state == "unknown" and "can't tell" in text.lower()


def test_answer_is_good_only_when_a_hold_meets_the_four_tests():
    rows = [{"hold": 5, "edge": 0.02, "edge_lo": 0.004, "edge_hi": 0.03, "independent": 31, "verdict": True}]
    state, text, threshold = ui.headline_answer(rows)
    assert state == "good" and "5" in text and "80%" in threshold


def test_answer_warns_when_the_interval_still_includes_zero():
    rows = [{"hold": 2, "edge": 0.004, "edge_lo": -0.002, "edge_hi": 0.01, "independent": 40, "verdict": False}]
    state, text, threshold = ui.headline_answer(rows)
    assert state == "warn" and "2" in text


def test_answer_reports_the_best_hold_when_several_are_scored():
    rows = [{"hold": 1, "edge": 0.001, "edge_lo": -0.01, "edge_hi": 0.01, "independent": 40, "verdict": False},
            {"hold": 5, "edge": 0.02, "edge_lo": 0.004, "edge_hi": 0.03, "independent": 31, "verdict": True}]
    state, text, threshold = ui.headline_answer(rows)
    assert state == "good" and "5 day" in text


def test_answer_with_nothing_scored_is_unknown():
    state, text, threshold = ui.headline_answer([])
    assert state == "unknown"


# ---- guards for plots that need more than one point ----

def test_scatter_needs_two_points():
    assert ui.scatter_guard(1, "models") is not None
    assert "two" in ui.scatter_guard(1, "models").text
    assert "models" in ui.scatter_guard(1, "models").text
    assert ui.scatter_guard(2, "models") is None


def test_scatter_guard_handles_nothing_at_all():
    assert ui.scatter_guard(0, "stocks") is not None


# ---- the status strip: one coloured row per part, for system/status ------------


def test_status_strip_shows_every_part_and_its_state():
    html = ui.status_strip([("good", "collector", "2 hours ago"),
                            ("bad", "forecaster", "never")]).text
    assert "collector" in html and "forecaster" in html and "never" in html


def test_status_strip_marks_each_row_with_its_state():
    html = ui.status_strip([("good", "collector", "fresh"), ("warn", "bars", "a day old")]).text
    assert 'data-state="good"' in html and 'data-state="warn"' in html


def test_status_strip_rejects_an_unknown_state():
    with pytest.raises(ValueError):
        ui.status_strip([("purple", "collector", "fresh")])


def test_status_strip_with_no_rows_says_so_rather_than_rendering_nothing():
    assert ui.status_strip([]).text.strip() != ""


def test_the_theme_styles_every_class_the_status_strip_emits():
    """status_strip writes these classes; an unstyled row would render as bare text."""
    css = _theme_css()
    html = ui.status_strip([("good", "collector", "fresh")]).text
    for cls in ("nb-strip", "nb-strip-row", "nb-strip-part", "nb-strip-detail", "nb-strip-state"):
        assert cls in html, cls
        assert f".{cls}" in css, cls


def test_the_status_strip_states_are_in_words_not_only_in_colour():
    """The left border carries the state; a colourblind reader needs the word as well."""
    html = ui.status_strip([("bad", "forecaster", "never")]).text
    assert ">bad<" in html
