# Forecasting models: FAQ

One section per model: what it is, how it works, where it is strong or weak, the settings that matter, when to trust it, and how it compares to the baselines. How forecasts are scored, ranked and turned into suggestions is in [stocks.md](stocks.md#forecasts-and-scoring); this page only explains the models. To see the ideas on real data (reading a forecast, why a model was picked, the ledger, backtest pitfalls), open the stocks notebooks on the Marimo tab ([notebooks.md](notebooks.md)).

Code: `scripts/stocks/forecaster/models.py` (everything except AutoGluon) and `scripts/stocks/forecaster/ag.py` (AutoGluon). Settings: `scripts/stocks/collector/config.py`.

## Contents

| Model | Family | What it bets on |
|-------|--------|-----------------|
| [`naive`](#naive) | baseline | nothing moves (never trades) |
| [`seasonal_naive`](#seasonal_naive) | baseline | the price goes back to where it was on the same weekday last week |
| [`drift_60`](#drift_60) | rule | the last 3 months' average daily move continues |
| [`momentum_20`](#momentum_20) | rule | the last month's move continues at the same pace |
| [`mean_reversion_20`](#mean_reversion_20) | rule | the price drifts back to its 1-month average |
| [`trend_21`](#trend_21) | rule | a straight line through the last month continues |
| [`ets`](#ets) | statistical | a smoothed level plus a trend that fades out |
| [`theta`](#theta) | statistical | a smoothed level plus half the year's trend |
| [`arima`](#arima) | statistical | tomorrow leans on today, then the yearly average move |
| [`ensemble`](#ensemble) | blend | the average of the seven rule and statistical models |
| [`ag_direct`](#ag_direct) | AutoGluon | patterns learned from every stock at once, one forecast per day ahead |
| [`ag_recursive`](#ag_recursive) | AutoGluon | the same, one day at a time, fed back into itself |
| [`ag_ensemble`](#ag_ensemble) | AutoGluon | AutoGluon's weighted blend of the two |

## What every model shares

- **Input:** the stock's daily closes up to the issue date, never later ones. A backtest therefore cannot peek at the future (`tests/test_stocks_models.py` checks this for every model).
- **Output:** for each hold length (`DAILY_HORIZONS`: 1, 2, 5, 10 and 21 trading days) a median price, a q10 to q90 band (80% of outcomes should land inside it) and `p_up`, the chance the price ends higher.
- **The call:** long if the median move is above `DIRECTION_THRESHOLD_BPS` (0.15%), short if below -0.15%, otherwise no trade. The threshold is the same for every hold length, so at 10 and 21 days almost every forecast is a trade.
- **The band** for every model except AutoGluon comes from recent volatility, not from the model: the standard deviation of the last 60 daily returns times the square root of the hold length. So on a given day every non-AutoGluon model has the same band width, centred on its own median. `p_up` is read off that band.
- **The version** (`model_version` on each forecast row, for example `ets-damped-250-1`) changes whenever a model's maths changes, so old and new forecasts can be told apart.

### The three yardsticks

Every model is scored against three simple bets over the same days:

| Yardstick | What it does | Beating it means |
|-----------|--------------|------------------|
| `naive` | never trades, so it makes exactly £0 | the model makes money after costs at all |
| `seasonal_naive` | a mechanical "undo last week" bet | the model knows more than a dumb active rule |
| always-long | buys every time | the model adds something over just holding the stock (in a rising market this is the hardest one) |

A model that is long most of the time (`drift_60`, `trend_21`, `arima` in a rising market) can look profitable while only matching always-long. Check the always-long column before believing it.

### When to trust any model

The same checks apply to every model; the per-model sections only add what is specific to that model.

1. **Enough trades.** At least `CHAMPION_STOCK_MIN_SAMPLE` (30) scored trades on that stock, or `MIN_SAMPLE` (100) pooled across stocks. Forecasts issued on consecutive days overlap (a 21-day forecast issued today and tomorrow share 20 days), so the real number of independent results is much smaller than the count.
2. **Profit after costs, not hit rate.** A 55% hit rate loses money if the misses are bigger than the hits. Each trade pays `COST_BPS` (0.10%) of the stake, which matters most at 1 day, where typical moves are around 1 to 2%.
3. **Ahead of all three yardsticks** on the same days.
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

## drift_60

**What is it?** "Whatever the stock has been doing for the last three months, it keeps doing."

**How does it work?** It takes the average daily log return over the last 60 sessions and carries it forward h days. Example: an average of +0.1% a day gives +0.10% at 1 day (inside the no-trade zone, so no trade) and +0.50% at 5 days (long).

**Strengths.** Very stable: the 60-day average barely changes from one day to the next, so it does not chase noise. It captures slow trends.

**Weaknesses.** Slow to turn: after a trend breaks it keeps betting on it for weeks. At short holds the predicted move is usually too small to trade. At long holds it is long whenever the last three months were up, which in a bull market is nearly always-long.

**Key parameters.** The 60-session window (`WARMUP = 61` closes).

**When to trust it.** In steady trending markets, and at 10 to 21 days. Distrust it straight after a sharp reversal.

**Versus the baselines.** Its real test is always-long: if it is long 90% of the time, its edge has to come from the 10% where it stepped aside.

## momentum_20

**What is it?** Short-term momentum: the last month's move continues at the same pace.

**How does it work?** It takes the return over the last 20 sessions and scales it to the hold: h/20 of it. Example: up 4% in 20 sessions gives +0.2% at 1 day (long), +1% at 5 days and +4% at 20 days.

**Strengths.** Reacts faster than `drift_60`. Momentum over weeks to months is one of the best-documented effects in stock returns.

**Weaknesses.** It uses only two prices (today and 20 sessions ago), so one odd day at either end swings the forecast. Short-term momentum (days) is weaker than the multi-month effect in the research, and it reverses sharply around news.

**Key parameters.** The 20-session lookback.

**When to trust it.** Trending markets with persistent moves. Compare with `trend_21`, which bets the same thing but uses all 21 prices.

**Versus the baselines.** It is the opposite bet to `mean_reversion_20` and roughly the opposite of `seasonal_naive` at short holds, so in any given period one side tends to look good and the other bad.

## mean_reversion_20

**What is it?** The contrarian bet: a price that has run away from its 1-month average drifts back.

**How does it work?** It measures the gap between today's close and the average of the last 20 closes, and assumes h/20 of that gap closes over h days (all of it by 20 days). Example: 3% above the average gives about -0.7% at 5 days (short) and about -2.9% at 21 days.

**Strengths.** Works in range-bound, choppy markets, and after overreactions.

**Weaknesses.** Loses steadily in a strong trend: it keeps shorting a stock that keeps rising. It never takes the trend into account.

**Key parameters.** The 20-session average.

**When to trust it.** Sideways markets and very short holds. Check that its wins are not all from one crash-and-recovery episode.

**Versus the baselines.** It is short more often than the others, so always-long beats it in rising markets unless it times the dips well.

## trend_21

**What is it?** A straight line through the last month of prices, extended forward.

**How does it work?** It fits a least-squares line to the last 21 log closes and extends the slope h days. A slope of 0.2% a day gives +1.0% at 5 days.

**Strengths.** Same idea as `momentum_20`, but every price in the window counts, so one odd day at the start or end matters less.

**Weaknesses.** Still a trend follower: late at turning points and long-biased in a rising market.

**Key parameters.** The 21-session window (about a month).

**When to trust it.** Same conditions as momentum. If `trend_21` and `momentum_20` disagree about a stock, the move is probably noise.

**Versus the baselines.** As for `drift_60`: check it against always-long.

## ets

**What is it?** Exponential smoothing with a damped trend (Holt's method, damped), a classic statistical forecaster.

**How does it work?** Fitted on the last 250 log closes (about a year), refitted at every issue date. It keeps two running numbers: a level (a weighted average of recent prices, recent ones weighted more) and a trend (the recent rate of change). The forecast is the level plus the trend, with the trend fading a little more each day ahead (the damping), so long holds are not straight-line extrapolations. statsmodels picks the weights and the damping that best fit that year.

**Strengths.** A well-tested method that adapts its own smoothing to each stock. The damping keeps it from projecting runaway trends.

**Weaknesses.** On stock prices the fitted level usually tracks the last close almost exactly, so its forecasts sit close to naive and are often inside the no-trade zone. It trades less than the rules (fewer scored trades, so it takes longer to judge). A fit can fail to converge; that day it is simply left out.

**Key parameters.** `FIT_WINDOW = 250` closes; additive damped trend on log prices.

**When to trust it.** When it does trade, the move it predicts is usually bigger than its normal noise, so its trades may be more selective. Judge it on profit per trade, and expect its count to lag.

**Versus the baselines.** It is the "smart naive": if it cannot beat `naive` after costs, nothing simple can.

## theta

**What is it?** The Theta method, a simple forecaster that did unusually well in forecasting competitions (it won the M3 competition).

**How does it work?** Fitted on the last 250 log closes at every issue date. It combines two things: a smoothed level (simple exponential smoothing) and half the slope of a straight line through the whole year. In effect: "today's smoothed price, plus half of this year's trend per day ahead".

**Strengths.** Robust and hard to break. Halving the trend is a built-in guard against over-extrapolating.

**Weaknesses.** The trend comes from a whole year, so it is slow to notice a change. Like `drift_60` it is long-biased in a rising year.

**Key parameters.** `FIT_WINDOW = 250`; no weekly seasonality (`deseasonalize=False`).

**When to trust it.** At longer holds (10 to 21 days), where a one-year trend has something to say.

**Versus the baselines.** Compare against always-long; it is mostly a softened one-year trend.

## arima

**What is it?** ARIMA(1,0,0) with a constant on daily log returns: tomorrow's return depends partly on today's, then settles back to the long-run average return.

**How does it work?** Fitted on the last 249 daily returns at every issue date. It estimates two numbers: the average daily return, and how much of today's surprise carries into tomorrow (usually a few percent at most for stocks). The 1-day forecast is the average plus that small carry-over; for longer holds the carry-over fades within a few days and what is left is the average daily return times h.

**Strengths.** A principled check on whether there is any day-to-day carry-over at all. Its long-hold forecasts are a one-year drift, which is stable.

**Weaknesses.** For most stocks the carry-over is tiny, so beyond 1 to 2 days it is essentially a one-year `drift` model. Long-biased in a rising year.

**Key parameters.** Order (1,0,0) with a constant; `FIT_WINDOW = 250`.

**When to trust it.** At 1 day, if it beats `drift_60`, that is evidence of real day-to-day carry-over on that stock. At longer holds treat it as a drift model.

**Versus the baselines.** As for the other drift-like models: always-long is the bar.

## ensemble

**What is it?** The plain average of the seven rule and statistical models (`drift_60`, `momentum_20`, `mean_reversion_20`, `trend_21`, `ets`, `theta`, `arima`). Baselines and AutoGluon models are not included.

**How does it work?** For each hold it averages the seven predicted moves and makes the call from that average. If a model failed to fit that day it averages the others.

**Strengths.** Averaging cancels out each model's quirks, and simple averages are surprisingly hard to beat in forecasting. It rarely makes extreme calls.

**Weaknesses.** The trend followers (drift, momentum, trend, theta, arima) outnumber the one contrarian, so it leans trend-following. Momentum and mean reversion partly cancel, so its moves are small and it trades less at short holds.

**Key parameters.** Its members (fixed, no weights).

**When to trust it.** When no single model clearly leads, the ensemble is a sensible default. If it beats every member, the members are each catching part of the picture.

**Versus the baselines.** Same tests as any model.

---

## AutoGluon models

The three AutoGluon models are optional (extra `autogluon`, about 2 GB with torch). Install and nightly behaviour are in [stocks.md](stocks.md#install-on-the-pi) and [How it runs](stocks.md#how-it-runs); the backtest command is under [Commands](stocks.md#commands). What they share:

- **Machine-learned and global.** One LightGBM model learns from every stock at once, rather than one formula per stock. AutoGluon rescales each stock internally so a £30 and a $500 stock can share one model.
- **Walk-forward refits.** A model is fitted every `AG_REFIT_DAYS` (21) issue dates, only on bars up to that date (the last `AG_TRAIN_DAYS`, 750 business days, about three years), and forecasts from the last `AG_CONTEXT_DAYS` (300). Each fit is capped at `AG_TIME_LIMIT_S` (300 s). The fitted model is thrown away afterwards; only its forecasts are kept.
- **Own band.** The q10 to q90 band is AutoGluon's own quantile forecast, not the shared volatility band, so their in-band rate measures something the other models' cannot.
- **Business-day calendar.** A holiday repeats the previous close, which the model sees as a day with no move.
- **Strengths:** can pick up patterns no fixed formula has, and shares what it learns across stocks.
- **Weaknesses:** a black box (no simple reason for a call); slow; forecasts are only as fresh as the last refit (up to a month old); with about 20 stocks and three years there is not much to learn from, so overfitting is a real risk. Fit time and memory on the Pi are not yet measured.
- **When to trust them:** as for any model, and only once they beat the simple models in the live ledger, not just in a backtest.

## ag_direct

**What is it?** AutoGluon's `DirectTabular` model: LightGBM trained to predict each day ahead directly.

**How does it work?** It turns each stock's recent history into a table of features (recent prices and lagged values, plus calendar features) and learns, for each day ahead up to 21, what the price tends to be. All horizons come from one pass, without feeding predictions back in.

**Strengths.** No compounding of errors across days, so long holds are no worse than short ones for that reason.

**Weaknesses.** Each horizon is learned from the same limited data, so it can be noisy.

**Key parameters.** AutoGluon defaults (`AG_HYPERPARAMETERS`), plus the shared refit settings above.

## ag_recursive

**What is it?** AutoGluon's `RecursiveTabular` model: LightGBM trained to predict one day ahead, then rolled forward.

**How does it work?** It learns tomorrow's price from recent history, predicts tomorrow, adds that prediction to the history, predicts the day after, and so on up to 21 days.

**Strengths.** One well-trained model for the 1-day step, which has the most training data.

**Weaknesses.** Errors compound: a small 1-day bias becomes a large 21-day one. Expect it to do relatively better at 1 to 2 days than at 21.

**Key parameters.** AutoGluon defaults, plus the shared refit settings.

## ag_ensemble

**What is it?** AutoGluon's `WeightedEnsemble`: a weighted average of `ag_direct` and `ag_recursive`.

**How does it work?** At each refit AutoGluon holds back the last stretch of training data, checks how each model did on it, and picks the weights that would have done best there.

**Strengths.** Usually at least as good as the better of its two members.

**Weaknesses.** The weights are chosen on a short held-back window, so they can chase whichever model was lucky most recently.

**Key parameters.** None of its own.
