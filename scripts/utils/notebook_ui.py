"""
The shared look of the marimo notebooks in app mode: one spine, one set of colours.

Every notebook under `scripts/marimo/` is read on a phone, in app mode, over Tailscale. This module
owns what they have in common - the page answer, the sections, the hideable notes, the badges, the
glossary and the plot defaults - so the standard survives the next notebook instead of being
copy-pasted into it. The notebooks keep their own maths and their own data reads; nothing here
touches a database. House style: docs/notebooks.md.

The colours are deliberately **one set for both themes**, not a pair swapped at render time. A plotly
figure bakes its colours in when the cell runs, so a figure rendered under one theme and read under
the other would be wrong; every colour here instead clears 3:1 against marimo's own backgrounds,
#ffffff and #181c1a, which `tests/test_notebook_ui.py` checks. The categorical trio is the dark-mode
step of the reference palette's first three slots, which passes every colourblindness and contrast
gate on both surfaces (the light-mode step does not: its orange and aqua fall below 3:1 on white).

A change here needs `notebooks.service` restarted on the Pi, because the notebooks import it.
"""

import html as _html
import math
from typing import Any, Dict, Optional, Sequence, Tuple

import marimo as mo

# Where the notebook server mounts the notebooks. The source of truth is scripts/web/notebooks.py;
# a test keeps the two in step. Imported as a constant so this module needs no web dependency.
MOUNT = "/nb"

STATES: Tuple[str, ...] = ("good", "warn", "bad", "unknown")

# Status colours: each clears 3:1 on both surfaces, so a badge is legible either way. They are always
# shown with their own words beside them, never as colour alone.
STATUS: Dict[str, str] = {
    "good": "#0aac23",
    "warn": "#b57c00",
    "bad": "#dc3c3d",
    "unknown": "#8d8d8d",
}

# Categorical series, in fixed order, never cycled. Three is the cap that validates on every pair,
# which is what a scatter needs; past three, label the points directly instead of colouring them.
# The same trio as the stocks dashboard's `charts.SERIES`, arrived at independently from the same
# constraint and deliberately kept in step by eye rather than by import: this module must stay usable
# from the two system notebooks, which have no business needing the stocks package. The one value that
# differs is the yardstick grey - the dashboard's `charts.REFERENCE` (#8c9aa5) measures 2.88:1 on white,
# below the 3:1 this module's tests require, because the dashboard's dark card (#1f2329) is not
# marimo's (#181c1a).
PALETTE: Tuple[str, ...] = ("#338ced", "#e76624", "#00a888")
BASELINE = "#8d8d8d"          # naive, seasonal naive, always-long: a yardstick, never a pick
AXIS = "#808080"              # axis titles and ticks, legible on both surfaces
GRID = "rgba(128,128,128,0.25)"   # hairline, deliberately recessive on both

# Diverging scale for the heat maps: two poles with a neutral grey midpoint, so "nothing" reads as
# nothing in either theme. Never a rainbow.
DIVERGING = ((0.0, "#dc3c3d"), (0.5, "rgba(128,128,128,0.35)"), (1.0, "#338ced"))

TERMS: Dict[str, str] = {
    "bps": "A basis point: one hundredth of a percent. 10 bps of a £10 stake is 1p. Costs and "
           "returns per trade are quoted in bps so stakes of different sizes compare.",
    "edge": "Followed-suggestions profit minus what a random timer in the market as often would "
            "have earned. It is what is left after market drift and costs are taken out, so it is "
            "the part that can be called timing skill.",
    "exposure": "The share of issue days the rule is in the market at all. A rule that holds most "
                "days has low exposure and earns little of the market's drift, for good or ill.",
    "block bootstrap": "Resampling the record in contiguous blocks rather than single days, so "
                       "overlapping trades are not counted as independent evidence. It widens the "
                       "interval, honestly.",
    "pinball loss": "The score for a quantile forecast: it punishes a band that is too narrow and a "
                    "band that is too wide differently, so it rates the whole q10 to q90 band "
                    "rather than just the middle.",
    "q10 to q90": "The forecast band: the model's own claim that the price lands inside it 80 times "
                  "in 100. If it holds far less often the band is too narrow to trust.",
    "no-trade": "A day the model was asked and declined, because the expected move did not clear "
                "costs. A no-trade earns exactly £0, which is the default stance, cash.",
    "independent trades": "Trades that could have been taken one after another without overlapping. "
                          "A suggestion is issued daily, so at a 5 day hold neighbouring calls share "
                          "4 days of the same price move and are not separate evidence.",
    "hit rate": "The share of placed trades whose direction was right. On its own it says little: "
                "many small wins and one large loss is a high hit rate and a loss.",
    "skill": "A model's score against a named yardstick rather than in the abstract, so beating "
             "naive by a little and beating it by a lot do not look the same.",
    "drawdown": "The worst fall from a running peak. It is the part of a profit curve you would "
                "have had to sit through, which decides whether you could have followed it.",
    "Newey-West": "A standard error that allows for neighbouring days telling the same story. Used "
                  "here because overlapping windows and stocks that move together make a naive "
                  "interval find an edge far too easily.",
    "champion": "The model assigned to one stock and hold length: the one that makes the most money "
                "after costs and is the most accurate forecast, ahead of every other model and the "
                "baselines. No champion means no trade, which is a valid answer.",
    "walk-forward": "Testing a model only on days after the ones it was fitted on, re-fitting as it "
                    "goes, so it never sees its own future.",
}

_LABEL_NUMBERS = "The numbers"
_LABEL_ABOUT = "What this page is for"
_LABEL_HOW = "How to read this"
_LABEL_GOOD = "What good looks like"
_LABEL_SOURCES = "Where the numbers come from"
_LABEL_TERMS = "What the words mean"


# ---------------------------------------------------------------- colour checks

def _channel(value: float) -> float:
    return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_colour: str) -> float:
    raw = hex_colour.lstrip("#")
    r, g, b = (int(raw[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast(one: str, other: str) -> float:
    """The WCAG contrast ratio between two opaque hex colours, 1.0 to 21.0."""
    high, low = sorted((_relative_luminance(one), _relative_luminance(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


# ---------------------------------------------------------------- formatters

def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def pct(value: Optional[float], digits: int = 2) -> str:
    """A share as a signed percentage: 0.0123 -> "+1.23%". None and NaN render as a dash."""
    return "-" if _blank(value) else f"{100 * value:+.{digits}f}%"


def bps(value: Optional[float], digits: int = 1) -> str:
    """Basis points, already in bps: -12.3 -> "-12.3 bps"."""
    return "-" if _blank(value) else f"{value:+.{digits}f} bps"


def gbp(value: Optional[float]) -> str:
    """Pounds, sign outside the symbol: -4.5 -> "-£4.50"."""
    if _blank(value):
        return "-"
    return f"{'-' if value < 0 else '+'}£{abs(value):,.2f}"


def count(value: Optional[float]) -> str:
    """A whole number with thousands separators."""
    return "-" if _blank(value) else f"{int(value):,}"


# ---------------------------------------------------------------- the spine

def _check_state(state: str) -> str:
    if state not in STATES:
        raise ValueError(f"unknown state {state!r}: expected one of {', '.join(STATES)}")
    return state


def badge(state: str, text: str, threshold: str = "") -> mo.Html:
    """
    One verdict: a coloured mark, what it says, and the rule it applied.

    `state` is one of STATES. `threshold` names the bar the number was held to, so a badge can never
    quietly come to mean something else; leave it out only where no rule is being applied.
    """
    _check_state(state)
    rule = (f'<span class="nb-badge-rule">{_html.escape(threshold)}</span>' if threshold else "")
    return mo.Html(
        f'<div class="nb-badge" data-state="{state}">'
        f'<span class="nb-badge-mark" aria-hidden="true"></span>'
        f'<span class="nb-badge-text">{_html.escape(text)}</span>{rule}</div>'
    )


def answer(state: str, text: str, threshold: str) -> mo.Html:
    """
    The page's own question, answered in one line, above everything else.

    `threshold` is required here: a page-level verdict always says what bar it applied.
    """
    _check_state(state)
    return mo.Html(
        f'<div class="nb-answer" data-state="{state}">'
        f'<span class="nb-badge-mark" aria-hidden="true"></span>'
        f'<span class="nb-answer-text">{_html.escape(text)}</span>'
        f'<span class="nb-badge-rule">{_html.escape(threshold)}</span></div>'
    )


def status_strip(rows: Sequence[Tuple[str, str, str]]) -> mo.Html:
    """
    One coloured row per part of the system: `(state, part, detail)`, state one of STATES.

    For the question "is the box fine?", which wants answering in one look rather than by reading
    six tables. The mark never carries the meaning alone: the state is also in the row's text, so a
    colourblind reader and a screen reader both get it.
    """
    if not rows:
        return mo.Html('<div class="nb-strip"><div class="nb-strip-row" data-state="unknown">'
                       '<span class="nb-badge-mark" aria-hidden="true"></span>'
                       '<span class="nb-strip-part">nothing to report</span>'
                       '<span class="nb-strip-detail">no part of the system has been checked '
                       'yet</span></div></div>')
    out = []
    for state, part, detail in rows:
        _check_state(state)
        out.append(
            f'<div class="nb-strip-row" data-state="{state}">'
            f'<span class="nb-badge-mark" aria-hidden="true"></span>'
            f'<span class="nb-strip-part">{_html.escape(part)}</span>'
            f'<span class="nb-strip-detail">{_html.escape(detail)}</span>'
            f'<span class="nb-strip-state">{state}</span></div>'
        )
    return mo.Html(f'<div class="nb-strip">{"".join(out)}</div>')


def about(text: str) -> mo.Html:
    """The collapsed "What this page is for": the question, the decision, and the limits."""
    return mo.accordion({_LABEL_ABOUT: mo.md(text)})


def notes(how_to_read: str, *, good: str, bad: str, unclear: str) -> mo.Html:
    """
    The two collapsed notes that sit under every plot and every table.

    The second always reads Good sign, Bad sign, Can't tell yet, in that order, because the third is
    usually the true answer here and is the one a reader skips when it is not spelled out.
    """
    expect = (f"**Good sign:** {good}\n\n**Bad sign:** {bad}\n\n**Can't tell yet:** {unclear}")
    return mo.accordion({_LABEL_HOW: mo.md(how_to_read), _LABEL_GOOD: mo.md(expect)})


def section(heading: str, body: Any, *, verdict: Optional[mo.Html] = None, how_to_read: str,
            good: str, bad: str, unclear: str, numbers: Any = None) -> mo.Html:
    """
    One section of a page, in the fixed order: heading, verdict, the thing itself, then the notes,
    then the exact figures when a plot replaced a table.
    """
    parts = [mo.md(f"## {heading}")]
    if verdict is not None:
        parts.append(verdict)
    parts.append(body)
    parts.append(notes(how_to_read, good=good, bad=bad, unclear=unclear))
    if numbers is not None:
        parts.append(mo.accordion({_LABEL_NUMBERS: numbers}))
    return mo.vstack(parts, gap=0.6)


def missing(message: str) -> mo.Html:
    """The one "not yet" message, for a database that is absent or has nothing scored in it."""
    return mo.callout(mo.md(message), kind="warn")


def foot(sources: str, *, terms: Sequence[str] = (), see_also: Sequence[str] = ()) -> mo.Html:
    """
    The foot of every page: where the numbers came from, the words it used, and where to go next.

    `terms` are keys of TERMS, and an unknown one is an error rather than a silently missing
    definition. `see_also` are notebook names as the server mounts them, "results/ledger".
    """
    items: Dict[str, Any] = {_LABEL_SOURCES: mo.md(sources)}
    if terms:
        lines = [f"**{term}** - {TERMS[term]}" for term in terms]   # KeyError on an unknown term
        items[_LABEL_TERMS] = mo.md("\n\n".join(lines))
    parts: list = [mo.accordion(items)]
    if see_also:
        links = " · ".join(f"[{name.split('/')[-1].replace('_', ' ')}]({MOUNT}/{name}/)"
                           for name in see_also)
        parts.append(mo.md(f"Related pages: {links}"))
    return mo.vstack(parts, gap=0.4)


# ---------------------------------------------------------------- plots

def figure(fig: Any, *, height: int = 340, legend: bool = True) -> mo.Html:
    """
    Apply the shared look to a plotly figure and hand it back ready to render.

    Transparent surfaces so marimo's own background shows through in either theme, a recessive grid,
    the legend above the plot where a phone can reach it, and dragging off, because on a touch screen
    a drag should scroll the page rather than pan the chart. The modebar is hidden in `_theme.css`,
    which is why no figure needs to be a stateful `mo.ui.plotly` element.
    """
    fig.update_layout(
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=list(PALETTE),
        font={"color": AXIS, "size": 13},
        margin={"t": 10, "b": 40, "l": 55, "r": 15},
        dragmode=False,
        showlegend=legend,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.0, "x": 0},
        hoverlabel={"font": {"size": 13}},
    )
    fig.update_xaxes(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID)
    return mo.as_html(fig)


def colour_for(index: int) -> str:
    """The categorical colour for a series, in fixed order; past the third, everything is BASELINE
    and the series must be told apart by a direct label instead of by hue."""
    return PALETTE[index] if index < len(PALETTE) else BASELINE


def scatter_guard(n_points: int, what: str) -> Optional[mo.Html]:
    """
    The message to show instead of a scatter or a comparison that needs at least two points.

    Returns None when there are enough. A single point draws an axis with no comparison on it, which
    reads as a finding when it is really an absence, so say so in words instead.
    """
    if n_points >= 2:
        return None
    only = "Nothing" if n_points == 0 else "Only one"
    return mo.callout(
        mo.md(f"{only} of the {what} has scored forecasts, so there is nothing to compare yet: this "
              f"chart needs at least two to say anything."),
        kind="info")


# ---------------------------------------------------------------- page answers

def headline_answer(summaries: Sequence[Dict[str, Any]], min_trades: int = 30
                    ) -> Tuple[str, str, str]:
    """
    The one-line answer for the headline measure: `(state, text, threshold)` for `answer`.

    Takes `headline.summarise` rows as plain dicts - hold, edge, edge_lo, edge_hi, independent,
    verdict - so this module stays clear of the stocks package. The bar is the one OBJECTIVE.md
    already fixed and `forecaster/headline.verdict` already applies: the edge above zero with the
    lower end of its 80% interval above zero, and at least `min_trades` independent trades. Nothing
    new is decided here; the wording just says which of those a hold length is short of.
    """
    threshold = f"the 80% interval above zero and {min_trades} independent trades"
    measured = [r for r in summaries if r.get("edge_lo") is not None and r.get("edge") is not None]
    if not measured:
        waiting = len(summaries)
        text = ("Can't tell yet: nothing scored has a measurable interval"
                + (f" ({waiting} hold length{'s' if waiting != 1 else ''} scored, none with enough days)"
                   if waiting else " yet"))
        return "unknown", text, threshold

    best = max(measured, key=lambda r: r["edge"])
    hold = best["hold"]
    held = f"{hold} day hold"   # "21 day hold", not "21 days hold"
    edge, low = best["edge"], best["edge_lo"]
    if best.get("verdict"):
        return "good", f"The {held} meets the four tests: edge {pct(edge)} a suggestion, interval clear of zero", threshold
    if low is not None and low > 0:
        short = f"only {best['independent']} independent trades" if best["independent"] < min_trades \
            else "another of the four tests"
        return "warn", f"Best is the {held}, edge {pct(edge)} and clear of zero, but {short}", threshold
    return "warn", (f"No hold length meets the four tests yet. Best is the {held}, edge {pct(edge)}, "
                    f"interval {pct(low)} to {pct(best['edge_hi'])} - still includes zero"), threshold
