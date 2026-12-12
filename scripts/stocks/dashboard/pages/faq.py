"""FAQ: plain-English meanings of the terms used on the other pages. Static; reads nothing."""

import dash
import dash_bootstrap_components as dbc
from dash import dcc, html

from stocks.collector import config

dash.register_page(__name__, path="/faq", name="FAQ", order=7)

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
     "A method of forecasting. The next section describes each one. Every model uses hourly data, so none "
     "forecasts on a day without enough hourly bars."),
    ("Assigned model",
     "Each stock uses whichever model has done best on that stock recently, for that hold length. It is "
     "re-ranked after every forecaster run, and the sitting model keeps its place unless beaten by a clear "
     "margin. See Models."),
    ("Always-long",
     "The lazy comparison: buy every time and hold. A model that cannot beat it is just riding a rising market."),
    ("Buy-and-hold",
     "Owning the stock over the same stretch of time, bought once. It pays the trading cost once, not on every "
     "window, so it is the fairest picture of simply owning the share. Different from always-long, which opens "
     "and closes a fresh trade for every forecast and pays the cost each time."),
    ("Random timer (same exposure)",
     "The main yardstick on the Ledger page: an imaginary trader who is in the market exactly as often as the "
     "suggestions are, in the same mix of buys and sells, who pays the same costs and knows nothing about "
     "*when* to trade. They pick their days at random, so they earn the market's drift in proportion to the "
     "time they spend in it and nothing more.\n\n"
     "Why bother: the dashboard's default stance is cash, so it is in the market on a small share of days and "
     "cannot out-earn owning the stock outright in a rising market, however good its timing. Comparing it with "
     "a random timer on the same days removes that handicap. Being bullish in a rising market earns nothing "
     "against this yardstick; picking the right days is the only thing that does."),
    ("Edge over the random timer",
     "What following the suggestions earned minus what the random timer earned, per suggestion, after costs. "
     "This is the timing skill, and the number the whole project is judged on. A rule with no skill scores "
     "zero on it in the long run, however bullish or bearish it is. An edge only counts when the bottom of its "
     "80% interval is above zero as well."),
    ("80% interval",
     "The range the true figure plausibly sits in: there is about a 1 in 10 chance it is below the bottom and "
     "1 in 10 that it is above the top. It is widened to allow for overlap, because a suggestion is issued "
     "every day and a 5-day hold shares its window with the next four. A wide interval means too little "
     "evidence to call it either way."),
    ("In the market",
     "The share of days the suggestions had money in a stock rather than sitting in cash. Typically 1 to 2%: "
     "the rule holds most of the time, which is why it is not compared with buy-and-hold directly."),
    ("Independent trades",
     "Buys and sells that could have been taken one after another, counted per stock: each opens on or after "
     "the previous one's target day. Overlapping trades on the same stock repeat much of the same information, "
     "so this, not the raw count of suggestions, is the honest measure of how much evidence there is."),
    ("The ledger",
     "The record of what the nightly run actually said, written down before anyone knew the outcome. A "
     "backtest replays history and is flattered by it (the model was picked because it looked good on that "
     "history); a ledger row cannot be, so it is the honest out-of-sample test. It only grows one night at a "
     "time, which is why it takes weeks to mean anything."),
    ("Walk-forward replay",
     "Rebuilding what the rule *would* have suggested on each past day, using only what was known by that day. "
     "Honest about the rule, but still built after the fact from stored history, so it is evidence rather than "
     "proof. On the Ledger page it is the long section; the Live section underneath is the real out-of-sample "
     "record and is the one that counts."),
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


MODELS = [
    ("naive",
     "**The yardstick.** Predicts no change: the price in h days equals today's close. That is inside the "
     f"{config.DIRECTION_THRESHOLD_BPS / 100:g}% no-trade zone, so it is always a hold and earns exactly £0. For "
     "daily prices it is famously hard to beat, so every other model is judged against it. It is never picked as "
     "a stock's model, but it is what the app shows when no model beats it (the labelled fallback)."),
    ("seasonal_naive",
     "**A weak trading rule used as a second yardstick.** Predicts the price returns to where it was one "
     "'week' of sessions earlier (5 sessions, adjusted by hold length). In practice a bet that the last few days "
     "reverse. At 5 and 10 days it is identical to naive. Never picked as a stock's model."),
    ("ridge_stock",
     "**A small linear model per stock and hold length.** It learns from the stock's hourly bars: how choppy "
     "the day was, how it ended (late-session momentum) and the last 1, 5 and 21 daily returns, all scaled by "
     "recent volatility. Few parameters, so it cannot overfit as much as a flexible model. It tends to predict "
     "small moves, so many calls are holds, especially at 1 day. About 700 days of hourly history means a few "
     "hundred training rows per stock."),
    ("ridge_pooled",
     "**The same ridge model fitted once on every stock together.** Because the inputs are volatility-scaled, "
     "stocks can share one fit, giving about 20 times the training rows. Steadier on a stock with little history; "
     "assumes all stocks react alike."),
    ("ensemble",
     "**The plain average of ridge_stock and ridge_pooled.** Averaging a per-stock and a pooled fit trades off "
     "their errors. If either ridge has no forecast that day, neither does the ensemble."),
    ("ag_direct",
     "**A machine-learned model (AutoGluon, LightGBM) fitted across all stocks.** It reads each stock's recent "
     "history plus the day's hourly volatility and momentum and predicts every day ahead directly. It can find "
     "patterns a fixed formula cannot, but it is a black box, slow, refitted only about monthly, and with this "
     "little data overfitting is a real risk. Optional: it only exists where the autogluon extra is installed."),
]


def layout(**_query):
    items = [dbc.AccordionItem(dcc.Markdown(text), title=term) for term, text in TERMS]
    model_items = [dbc.AccordionItem(dcc.Markdown(text), title=name) for name, text in MODELS]
    return html.Div([
        html.H5("The models"),
        html.P("What each model does and when it is worth trusting. Longer write-ups with worked examples are in "
               "the Stocks notebooks. A model only becomes a stock's suggestion by beating naive and always-long "
               "after costs on that stock. None of this is financial advice: the forecasts are statistical guesses.",
               className="small text-muted"),
        dbc.Accordion(model_items, start_collapsed=True, always_open=True),
        html.H5("Common terms", className="mt-4"),
        html.P("Plain-English meanings of the words used across the dashboard.", className="small text-muted"),
        dbc.Accordion(items, start_collapsed=True, always_open=True),
    ])
