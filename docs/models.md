# Forecasting models: FAQ

One section per model: what it is, how it works, where it is strong or weak, the settings that matter, when to trust it, and how it compares to the baselines. How forecasts are scored, ranked and turned into suggestions is in [stocks.md](stocks.md#forecasts-and-scoring); this page only explains the models. To see the ideas on real data (reading a forecast, why a model was picked, the ledger, backtest pitfalls), open the stocks notebooks on the Marimo tab ([notebooks.md](notebooks.md)).

Code: `scripts/stocks/forecaster/models.py` (baselines, ridge models, ensemble), `scripts/stocks/forecaster/features.py` (hourly-bar features), `scripts/stocks/forecaster/bands.py` (the q10-q90 band, shared by every model) and `scripts/stocks/forecaster/ag.py` (the AutoGluon model). Settings: `scripts/stocks/collector/config.py`.

**Trying a new model?** Measure it with `tools/stocks_candidates.py` before it goes anywhere near this page: it scores a candidate against the live models on the same days, through the same code the ledger uses, at all five holds. `tools/candidates/README.md` has the contract and the steps to graduate a winner into `scripts/stocks/forecaster/`. Three candidates measured in 0.41.0 did not earn it.

**Forecasts are daily, the inputs are hourly.** Every model still forecasts 1, 2, 5, 10 and 21 trading days ahead and is scored on daily closes. The ridge models additionally read the hourly bars (`bars_1h`) of the days before the issue date. Since 0.27.0 the earlier rule models (`drift_60`, `momentum_20`, `mean_reversion_20`, `trend_21`) and the statistical ones (`ets`, `theta`, `arima`) are no longer issued, and neither are `ag_recursive` and `ag_ensemble`; the four rule functions now live in the backtest notebook (`evidence/backtest.py`), their only user, and the drift yardstick is `standing.drift_forecast`.

## Contents

| Model | Family | What it bets on |
|-------|--------|-----------------|
| [`naive`](#naive) | baseline | nothing moves (never trades) |
| [`seasonal_naive`](#seasonal_naive) | baseline | the price goes back to where it was on the same weekday last week |
| [`ridge_stock`](#ridge_stock) | ridge | hourly-bar features predict the next days, one fit per stock |
| [`ridge_pooled`](#ridge_pooled) | ridge | the same, one fit across every stock |
| [`ensemble`](#ensemble) | blend | the average of the two ridge models |
| [`ag_direct`](#ag_direct) | AutoGluon | patterns learned from every stock at once on daily closes (optional extra) |

## What every model shares

- **Input:** the stock's daily closes (and, for the ridge models, hourly bars) up to the issue date, never later ones. A backtest therefore cannot peek at the future (`tests/test_stocks_models.py` and `tests/test_stocks_features.py` check this, including a price spike after the issue date).
- **Abstaining.** A ridge model writes no forecast on a day with fewer than 4 hourly bars (`HOURLY_MIN_BARS`) or when it has under 120 training days (a pooled fit: 120 per stock). The baselines always forecast. `forecast.py status` shows this as `abstaining`, not as a fault.
- **Output:** for each hold length (`DAILY_HORIZONS`: 1, 2, 5, 10 and 21 trading days) a median price, a q10 to q90 band (80% of outcomes should land inside it) and `p_up`, the chance the price ends higher.
- **The call:** long if the median move is above `DIRECTION_THRESHOLD_BPS` (0.15%), short if below -0.15%, otherwise no trade. The threshold is the same for every hold length, so at 10 and 21 days almost every forecast is a trade.
- **The band** does not come from the model. Since 0.41.0 it is fitted per stock and per hold length (`scripts/stocks/forecaster/bands.py`) and is the same for every model, AutoGluon included, centred on whatever median that model forecast. It changes the width and the shape of the range, never the call. `p_up` is read off it. Three parts, each measured rather than assumed:
  1. **How volatile the next h days will be.** A HAR regression of the realized variance actually arriving over the next h days on today's EWMA variance (decay 0.94) and its 5- and 21-day averages. Out of sample on the stored bars this beats the EWMA alone by about 8% at 21 days (AMZN and JPM ~14%) and about 0.5% at 1 day, so it earns its place at the long holds and is nearly free at the short ones. Realized variance is the sum of squared hourly log returns inside the day plus the squared return from the previous day's last hourly close to this day's first bar (the overnight gap and first hour; without it the bands held about 60% of outcomes instead of 80%). On the ~800 daily bars that predate the hourly history, the day's squared close-to-close return stands in, so the band is defined over the whole history.
  2. **That stock's variance ratio.** The sqrt(h) rule assumes daily moves are independent, and they are not. Measured at 21 days: V 0.695 and SHEL 0.795 (moves partly undo, so sqrt(h) is up to 17% too wide), NFLX 1.170 (moves compound, so it is too narrow). This is the most literal sense in which the band captures the nature of a stock, and it is one number per stock per hold.
  3. **The shape, which is not symmetric.** Standardised returns are not normal. Their empirical 80% interval is 0.93x the normal one at 1 day - which is why the old band covered about 85% of outcomes while aiming at 80% - and at 21 days it is right-skewed (about -1.15 below, +1.48 above), so a symmetric band is too wide below and too narrow above.

  Per-stock estimates from a short history are noisy, so parts 2 and 3 are **shrunk toward the all-stock value** by sample size: a stock with little history gets close to the pooled answer and earns its own as evidence accumulates. **Measured against the band it replaced** (`tools/stocks_bands.py`, 400 issue days, rescaled to honest 80% coverage): 1 day -3.2%, 2 days -1.7%, 5 days -4.5%, 10 days -3.4%, 21 days -3.4%. It is not uniformly narrower - in turbulent stretches it runs up to 1.4x wider than the old band - what it buys is calibration, with a small net tightening. The band is built in log space, so its width is proportional to (1 + median): a model forecasting a 3% rise gets a band about 3% wider in return terms than one forecasting no move.

  Fitted band parameters are stored in `model_params` under the model name `band` on live runs, like the ridge fits.

- **A model's own band was measured and is worse.** Three candidates with native bands were tried in 0.41.0 (`tools/candidates/`). Rescaled to honest 80% coverage at 21 days: shared band 19.9%, local linear trend 19.9%, analogue (k-NN) 22.3%, per-stock gradient boosting 23.8%. The analogue band looked 21% tighter and was simply overconfident, holding 63.7% of outcomes against a target of 80%. So a narrower raw band is not evidence of a better band: check coverage first.
- **The version** (`model_version` on each forecast row, for example `ridge-stock-3`) changes whenever a model's maths changes, so old and new forecasts can be told apart.

### The three yardsticks

Every model is scored against three simple bets over the same days:

| Yardstick | What it does | Beating it means |
|-----------|--------------|------------------|
| `naive` | never trades, so it makes exactly £0 | the model makes money after costs at all |
| `seasonal_naive` | a mechanical "undo last week" bet | the model knows more than a dumb active rule |
| always-long | buys every time | the model adds something over just holding the stock (in a rising market this is the hardest one) |

A model that is long most of the time (in a rising market) can look profitable while only matching always-long. Check the always-long column before believing it.

### When to trust any model

The same checks apply to every model; the per-model sections only add what is specific to that model.

1. **Enough trades.** At least `CHAMPION_STOCK_MIN_SAMPLE` (30) scored trades on that stock, or `MIN_SAMPLE` (100) pooled across stocks. Forecasts issued on consecutive days overlap (a 21-day forecast issued today and tomorrow share 20 days), so the real number of independent results is much smaller than the count.
2. **Profit after costs, not hit rate.** A 55% hit rate loses money if the misses are bigger than the hits. Each trade pays `COST_BPS` (0.10%) of the stake, which matters most at 1 day, where typical moves are around 1 to 2%.
3. **Closer than naive, with significance.** The champion rule ranks on error skill (`1 - MAE_model / MAE_naive`) and needs a Diebold-Mariano p of at most `CHAMPION_SKILL_P` (0.10). Ahead of all three yardsticks on profit is the second gate.
4. **The live record agrees.** The paper-trade ledger (dashboard Ledger page) holds forecasts made on the night, which no backtest can tune. A model that backtests well but loses in the ledger was probably lucky in the backtest.
5. **It works on several stocks.** A model that wins on one stock only is more likely noise than skill.

---

## naive

**What is it?** The "do nothing" forecast: the price in h days equals today's close.

**How does it work?** It always predicts a 0% move. Zero is inside the ±0.15% no-trade zone, so it never trades and its profit is always exactly £0.

**Strengths.** For daily stock prices this is famously hard to beat (prices are close to a random walk). Its error (how far the actual price lands from today's close) is the benchmark for every other model's accuracy.

**Weaknesses.** None as a yardstick; it is useless as a trading signal by design.

**Key parameters.** None.

**When to trust it.** Always, as a reference. It is never assigned to a stock or suggested.

**Versus the baselines.** It is the baseline. "Beats naive" on the dashboard means "made money after costs".

## seasonal_naive

**What is it?** The standard seasonal baseline from forecasting textbooks, with a 5-session week as the season: the price on the target day equals the price on the same weekday one week earlier (or two weeks, for longer holds).

**How does it work?** For a 1-day hold the "same weekday last week" is 4 sessions before today, so it predicts the price goes back to where it was then. If the stock rose 2% over the last 4 sessions, the forecast is -2% (short). Worked through every horizon:

| Hold | Predicts the price returns to | In effect |
|------|-------------------------------|-----------|
| 1 day | 4 sessions ago | bet that the last 4 days reverse |
| 2 days | 3 sessions ago | bet that the last 3 days reverse |
| 5, 10 days | today's close | same as naive: no trade |
| 21 days | 4 sessions ago | bet that the last 4 days reverse |

**Strengths.** Cheap and honest: it is a real, active trading rule with no fitted parameters, so a model that cannot beat it has no skill worth paying costs for.

**Weaknesses.** Stocks have no real weekly cycle, so the "season" is a fiction here. It is a short-term reversal bet in disguise.

**Key parameters.** `SEASON = 5` (trading days in a week).

**When to trust it.** As a yardstick only. Like `naive`, it is never assigned to a stock or picked as the pooled winner.

**Versus the baselines.** At 5 and 10 days it is identical to `naive`.

## ridge_stock

**What is it?** A ridge regression (linear, with a small penalty) fitted separately for each stock and each hold length, on features from the stock's hourly bars.

**How does it work?** For each day it builds seven unit-free inputs, all scaled by the stock's recent volatility: the day's realized volatility and its 5- and 21-day averages (relative to the EWMA volatility), the late-session momentum (log return over the last two hourly bars), and the last 1, 5 and 21 daily log returns. The target is the h-day log return scaled the same way. It fits in closed form with numpy (`alpha` fixed at 1.0, features standardised), and the predicted move is scaled back to a return.

**Strengths.** Few parameters, so it cannot overfit as much as a flexible model, and volatility scaling makes days comparable. It uses intraday information the daily models never saw.

**Weaknesses.** Linear, so it cannot capture interactions. About 700 days of hourly history (Yahoo's limit) means a few hundred training rows per stock, and overlapping 10 and 21 day targets make the long holds especially thin. Expect predictions close to zero, so many calls are no-trade.

**Key parameters.** `MIN_ROWS` (120), `RIDGE_ALPHA` (1.0), `REFIT_EVERY` (21). A live run refits every night and stores the fit in `model_params`; a backtest refits every 21 issue days using only data before the issue day.

**When to trust it.** Only on stocks with a long enough live record: early champions are provisional. Compare with `naive`, `seasonal_naive` and always-long.

## ridge_pooled

**What is it?** The same ridge model fitted once across every stock in the watchlist (the pool is always the whole watchlist, not just the tickers of a run), per hold length.

**How does it work?** Because the features and targets are volatility-scaled, rows from different stocks are comparable, so they are stacked into one training set. At a given issue date it uses every stock's rows whose target close is on or before the last refit day.

**Strengths.** Roughly 20 times the training rows of `ridge_stock`, so it is steadier on a stock with little history.

**Weaknesses.** Assumes all stocks react to hourly volatility and late momentum alike. Needs at least `MIN_ROWS` times the number of stocks rows, so it starts later than `ridge_stock`.

**Key parameters.** As for `ridge_stock`.

**When to trust it.** As for any model; a good sign is when it beats `ridge_stock` on stocks with short histories.

## ensemble

**What is it?** The plain average of `ridge_stock` and `ridge_pooled`. Baselines and `ag_direct` are not included.

**How does it work?** For each hold it averages the two predicted moves. If either ridge abstains for that day and hold, so does the ensemble.

**Strengths.** Averaging a per-stock and a pooled fit trades off their errors.

**Weaknesses.** Inherits the limits of both; no extra information of its own.

**Key parameters.** Its members (fixed, no weights).

**When to trust it.** If it beats both members the two fits are catching different parts of the picture.

**Versus the baselines.** Same tests as any model.

---

## The AutoGluon model

The one AutoGluon model, `ag_direct`, is optional (extra `autogluon`, about 2 GB with torch). Install and nightly behaviour are in [stocks.md](stocks.md#install-on-the-pi) and [How it runs](stocks.md#how-it-runs); the backtest command is under [Commands](stocks.md#commands). How it works:

- **Machine-learned and global.** One LightGBM model learns from every stock at once, from prices and calendar features only, rather than one formula per stock. AutoGluon rescales each stock internally so a £30 and a $500 stock can share one model.
- **Walk-forward refits.** A model is fitted every `AG_REFIT_DAYS` (21) issue dates, only on bars up to that date (the last `AG_TRAIN_DAYS`, 750 business days, about three years), and forecasts from the last `AG_CONTEXT_DAYS` (300). Each fit is capped at `AG_TIME_LIMIT_S` (300 s). The fitted model is thrown away afterwards; only its forecasts are kept.
- **Daily changes, shared band.** It models daily price changes (`differences=[1]`) and AutoGluon rebuilds the price. Fitted on raw prices it forecast a pull back to the context window's average (8% below the close in a rising market, with 99% of 21-day outcomes above its band). Its median is the forecast; the q10 to q90 band is the per-stock band above, the same one every other model gets, because after differencing AutoGluon's own quantiles are summed step by step and grow in proportion to the hold, not its square root.
- **No hourly inputs.** It forecasts only on days that have hourly features and trains on the same history as the ridge models, but it does not see the hourly features themselves. Since 0.31.0 they were passed as covariates, but AutoGluon's tabular models ignore past covariates (its source has a TODO for it), so they had no effect: the 0.32.0 test with 2 or 7 hourly covariates gave identical forecasts. The AutoGluon models that do use past covariates are deep-learning ones, which this repo does not use (too heavy for the Pi); hourly features are tried in the ridge models instead. The covariate setting and the five extra daily summaries that fed it (gap, intraday return, downside share, range, relative volume) were removed in 0.35.1.
- **Business-day calendar.** A holiday repeats the previous close, which the model sees as a day with no move.
- **Strengths:** can pick up patterns no fixed formula has, and shares what it learns across stocks.
- **Weaknesses:** a black box (no simple reason for a call); slow; forecasts are only as fresh as the last refit (up to a month old); with about 20 stocks and three years there is not much to learn from, so overfitting is a real risk. Fit time and memory on the Pi are not yet measured. AutoGluon's other models (`ag_recursive`, `ag_ensemble`) are not written: only the names in `AG_MODEL_NAMES` are.
- **When to trust it:** as for any model, and only once it beats the simple models in the live ledger, not just in a backtest.

## ag_direct

**What is it?** AutoGluon's `DirectTabular` model: LightGBM trained to predict each day ahead directly.

**How does it work?** It turns each stock's recent history into a table of features (recent prices and lagged values, plus calendar features) and learns, for each day ahead up to 21, what the price tends to be. All horizons come from one pass, without feeding predictions back in.

**Strengths.** No compounding of errors across days, so long holds are no worse than short ones for that reason.

**Weaknesses.** Each horizon is learned from the same limited data, so it can be noisy.

**Key parameters.** AutoGluon defaults (`AG_HYPERPARAMETERS`), plus the refit settings above.


## Which days a model forecasts

Every model, baselines and `ag_direct` included, forecasts only on days that have hourly features (at least 4 hourly bars), so every model has the same days and the same history (about 700 days at most). Naive and seasonal naive still predict from the close, which is the last hourly price of the day, so their numbers do not change; only the days do.
