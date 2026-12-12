"""
Chart colours, and the chart forms used by more than one page.

The dark-mode switch is CSS only: a figure is built in Python and is not rebuilt when the switch
flips, so every colour here has to work on the light card (#ffffff) and the dark one (#1f2329) at
once. These do: they pass the lightness, chroma, contrast and colour-blind separation checks on
both surfaces. Text is deliberately not coloured here, because assets/style.css recolours every
Plotly label for dark mode.

Blue and red, not green and red, carry above/below zero: to a red-green colour blind reader the
usual money pair is one colour (separation 4.0 against a bar of 8), while blue against red is 26.8.
Green and red stay in the text and badges, where the sign is written out beside them.
"""

import plotly.graph_objects as go

UP = "#338ced"  # above zero, or ahead of the yardstick
DOWN = "#dc3c3d"  # below zero, or behind it
SERIES = ("#338ced", "#e76624", "#00a888")  # up to three lines on one chart, always in this order
REFERENCE = "#8c9aa5"  # a yardstick, a "now" marker, a row that is not the subject: chrome, not a series
INK = "#191919"  # a label drawn on top of a fill; style.css lightens every Plotly label in dark mode
HATCH = "/"  # marks a bar that rests on too few trades to judge; never a colour difference alone

# Diverging fill for a grid of signed values: solid at the ends, see-through in the middle, so a
# cell near zero takes the colour of whichever card it is drawn on and the label stays readable.
DIVERGING = [[0.0, "rgba(220, 60, 61, 0.65)"], [0.25, "rgba(220, 60, 61, 0.3)"],
             [0.5, "rgba(140, 150, 160, 0.05)"], [0.75, "rgba(51, 140, 237, 0.3)"],
             [1.0, "rgba(51, 140, 237, 0.65)"]]


def sign_colours(values) -> list:
    """One fill per bar: blue above zero, red below, grey for a bar with no number."""
    return [REFERENCE if v is None else (UP if v > 0 else DOWN) for v in values]


def signed_bars(labels, values, texts, hover, thin=None) -> go.Figure:
    """
    A horizontal bar per row, coloured by sign, with the value written at the end of the bar and a
    zero line. ``thin`` marks the rows that rest on too little evidence with a hatched fill.
    """
    thin = thin or [False] * len(labels)
    fig = go.Figure(go.Bar(
        x=[0 if v is None else v for v in values], y=labels, orientation="h",
        marker=dict(color=sign_colours(values),
                    pattern=dict(shape=[HATCH if t else "" for t in thin], solidity=0.35, size=5)),
        text=texts, textposition="outside", cliponaxis=False,
        hovertext=hover, hovertemplate="%{hovertext}<extra></extra>"))
    fig.add_vline(x=0, line_width=1, line_color=REFERENCE)
    fig.update_yaxes(autorange="reversed")
    return fig


def error_bars(fig: go.Figure, values, los, his) -> go.Figure:
    """Add an interval to the bars of ``signed_bars`` (same order): a whisker through each bar."""
    fig.update_traces(error_x=dict(
        type="data", symmetric=False,
        array=[0 if (h is None or v is None) else h - v for v, h in zip(values, his)],
        arrayminus=[0 if (lo is None or v is None) else v - lo for v, lo in zip(values, los)],
        color=REFERENCE, thickness=1.5, width=6))
    return fig
