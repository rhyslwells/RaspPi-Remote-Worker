"""FAQ: plain-English meanings of the terms used on the other pages. Static; reads nothing."""

import dash
import dash_bootstrap_components as dbc
from dash import dcc, html

from stocks.collector import config

dash.register_page(__name__, path="/faq", name="FAQ", order=6)

TERMS = [
    ("Long (buy)",
     "Buy now, sell at the target time. You gain if the price goes up."),
    ("Short (sell)",
     "Sell first (borrowing the shares), buy back at the target time. You gain if the price goes down and "
     "lose if it goes up. Many brokers and ISAs do not allow it, so treat a short as a signal to avoid or "
     "sell rather than always a trade you can place."),
    ("Hold for",
     "How long the trade lasts, in trading days (weekends and market holidays do not count). 1 week is 5 "
     "trading days. The forecast is for the close on the last of those days."),
    ("Stake",
     "The amount of money put into one trade. Profits and losses scale in direct proportion to it."),
    ("Trading cost",
     f"An assumed {config.COST_BPS / 100:g}% of the stake per trade for spread and fees (10 basis points, "
     "or 'bps': 1 bp is 0.01%). Every profit shown is after this cost."),
    ("Chance of gain",
     "The model's own probability that the trade ends in profit before costs: the price being higher for a "
     "long, lower for a short. It is not a guarantee, and it is only as trustworthy as the model's track "
     "record."),
    ("Expected move",
     "How far the model's middle (median) forecast says the price will go by the target time, in per cent."),
    ("Expected profit",
     "The profit on your stake if the price lands on the model's middle forecast, after the trading cost."),
    ("Worst to best case",
     "The model's own pessimistic and optimistic outcomes. There is a 1 in 10 chance of doing worse than the "
     "worst case and a 1 in 10 chance of doing better than the best. (These are the q10 and q90 prices: "
     "the 10th and 90th percentiles.) A wide spread means the model is unsure."),
    ("Median",
     "The middle outcome: the model thinks the price is equally likely to end above or below it."),
    ("Model",
     "A method of forecasting. naive assumes no change (so it never trades and serves as the yardstick); "
     "seasonal_naive repeats last week's price. ridge_stock and ridge_pooled learn from hourly price "
     "moves (how choppy each day was and how it ended) to forecast the next days, one fit per stock or one "
     "across all stocks; ensemble averages the two. They skip a day when the hourly data is missing."),
    ("Assigned model",
     "Each stock uses whichever model has done best on that stock recently, for that hold length. It is "
     "re-ranked after every forecaster run, and the sitting model keeps its place unless beaten by a clear "
     "margin. See Models."),
    ("Always-long",
     "The lazy comparison: buy every time and hold. A model that cannot beat it is just riding a rising market."),
    ("Evidence / track record",
     "How the assigned model's past trades on that stock turned out, after costs, and how many trades that "
     f"rests on. Under {config.CHAMPION_STOCK_MIN_SAMPLE} trades is 'unproven'. 'Backed' means profitable and "
     "ahead of always-long."),
    ("Scored trade",
     "A past forecast whose target time has arrived, so it could be checked against what really happened."),
    ("Prices in pounds",
     "Prices are converted to pounds at the exchange rate on the day the forecast was issued. UK prices quoted "
     "in pence are shown in both."),
]


def layout(**_query):
    items = [dbc.AccordionItem(dcc.Markdown(text), title=term) for term, text in TERMS]
    return html.Div([
        html.H5("Common terms"),
        html.P("Plain-English meanings of the words used across the dashboard. None of this is financial "
               "advice: the forecasts are statistical guesses.", className="small text-muted"),
        dbc.Accordion(items, start_collapsed=True, always_open=True),
    ])
