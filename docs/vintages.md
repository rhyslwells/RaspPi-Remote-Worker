# Forecast vintages

A **vintage** is one forecast path: the line a model drew over the next 21 trading days (median and q10 to q90 band) on one issue day. The stocks dashboard keeps every vintage, so you can look back and see what a model said on an earlier day, what it says now, and which was closer to what happened. The main use is judging whether retraining improved a forecast before you act on its suggestions. Prices only: there are no buy or sell suggestions per vintage. The *Stocks: how a forecast changes as it is re-made* notebook ([notebooks.md](notebooks.md)) follows one target day through every vintage that predicted it, and scores error and band coverage by how far ahead the forecast looked.

Two dates identify a vintage, and they are not the same thing:

| Date | Means |
|---|---|
| **Issued** | The close the forecast was made from. The model saw bars up to then and no later. |
| **Trained** | The close of the newest day the model was fitted on. A model can issue every day without being refitted; a refit changes this date. |

The forecaster runs nightly and the ridge models are refitted every night, so a live vintage is issued and trained on the same day. `ag_direct` is refitted on each `ag-run` with bars up to the first day it issues, so nightly that is the issue day too; in a backtest it is the first day of a 21-day block. The baselines have nothing to fit, so they count as trained on the issue day.

## Where vintages come from

```mermaid
flowchart LR
    F[forecast.py run / backtest] -->|write_forecast| FC[(forecasts<br/>5 hold lengths)]
    F -->|write_forecast| FP[(forecast_paths<br/>steps 1 to 21)]
    B[(bars_1d)] -->|actual closes, joined when drawn| P[Vintages page]
    FP --> P
```

Every forecast is written once, by `engine.write_forecast`: to `forecasts` for the five stored hold lengths (1, 2, 5, 10, 21 days; scoring, champions and the ledger work as before) and to `forecast_paths` for every step from 1 to `PATH_STEPS` (21). A stored hold length and the same step of its path are always identical.

`forecast_paths` is append-only and kept for good. One row per stock, model, issue day and step: target date, median, q10, q90, the close on the issue day, `model_version`, `trained_at`, `source` and when the row was written. Actual prices are not copied in; the page reads them from `bars_1d`.

`source` says how trustworthy a vintage is as a record of the day:

- `live`: the newest close of a live run (`run`, `ag-run`), the forecast the nightly run really made. Never changed.
- `backfill`: issued after the fact, by a backtest or by a catch-up for nights the Pi was off. It is what the model would have said using only data up to that day, but not what it did say, and its ridge fit can be up to 20 days older than the issue day (backtests refit every 21 days). The page marks these "(rebuilt)".

A `live` row replaces a `backfill` row for the same day and step (so a backtest earlier the same day cannot hide the real forecast). Nothing else is ever edited. `--rebuild` deletes only a model's `backfill` paths; `forecast.py wipe --yes` deletes everything, paths included.

## The page

Open **Vintages** in the dashboard (`/vintages`). Choose a stock, a model and a view. An info box under the choices explains each one, and a box the chosen view does not use is greyed out.

- **Model.** The default, Winner (auto), is the stock's assigned model ([stocks.md](stocks.md#which-model-is-suggested)). A stock can have a different one at each hold length; the page takes the hold nearest 2 days first and says which it chose. If that model has no stored vintages yet, it shows the real model with the newest vintages and says so. Naming a model overrides this.
- **Compare two** (default): the latest vintage against the one before it. Change either to look at any two days, such as two weeks ago against now. With only one vintage stored it draws that one.
- **Overlay recent**: the last 3 to 14 vintages on one chart, to see how much the daily forecasts move.
- **One target date**: pick a future date and see how the predicted price for it changed with each new vintage; the actual close is a dashed line once the day has closed. A date appears in the list once at least two vintages predicted it.

The price chart shows the actual close, then each vintage's median path (dotted) with its q10 to q90 band shaded and a diamond at its issue day. As new closes arrive the actual line runs on into the forecast region, so every vintage still inside its horizon is checked live. Prices are in the stock's own currency (as on Decide); the error figures are shares of the actual price, so pence, dollars and euros read alike.

### The table

Scored on **shared target dates only**: days that every vintage shown predicted and that already have a closing price. One row per vintage:

| Column | Means |
|---|---|
| Points scored | How many days the row rests on. Always read the other numbers beside it. |
| Average error | Mean of \|forecast / actual - 1\| |
| Bias | Mean of forecast / actual - 1; above 0 means it forecast too high |
| In band | Share of actuals inside q10 to q90; the aim is 80% |
| Band width | Mean of (q90 - q10) / actual |
| No-change error | The same score for "the price stays at the issue day's close", on the same points |
| Skill vs no change | 1 - average error / no-change error; above 0 beats no change |

With two vintages a sentence says which was closer. It says nothing when there are fewer than `VINTAGE_MIN_POINTS` (5) shared days, and calls it a tie when the two errors are within 5%. A vintage only counts as good if its skill against no change is above 0.

**Error by lead time** plots average error against steps ahead, one line per vintage, over each vintage's own closed days. A later vintage has seen more data, so it usually wins on the near days; that is expected and does not show the retrain helped. Compare vintages at the same lead.

### What to expect at first

A new vintage can only be scored on days after its issue day that have since closed. Latest against yesterday therefore says "nothing can be scored yet" for a few days. To see numbers, compare vintages a week or more apart.

## Filling in history

Vintages start from the first nightly run after the update. To add earlier days (stored as `backfill`):

```
python scripts/stocks/forecast.py backtest --symbol AAPL --holdout-days 60
python scripts/stocks/forecast.py ag-backtest --symbol AAPL --holdout-days 60
```

These only add paths where none exist; they do not change scored forecasts. The dashboard is read-only and never writes them.

## Storage

About 211 bytes a row (measured). Full watchlist, six models, 21 steps: about 2,650 rows, roughly 560 KB a night or 140 MB a year. The weekly backup copies the whole file, so it grows with it. `PATH_STEPS` (in `collector/config.py`) is the lever until a retention policy is decided.

## Not built

Planned, not built: [ideas.md](ideas.md#stocks-vintages).

## Code

| Where | What |
|---|---|
| `collector/db.py` | migration 9, `forecast_paths` |
| `forecaster/engine.py` | `write_forecast`, `insert_path`; `issue` and `rebuild_clear` |
| `forecaster/ag.py` | the same for `ag_direct`, with the block's fit date as `trained_at` |
| `dashboard/vintages.py` | the scoring maths (pure functions, no database) |
| `dashboard/queries.py` | `vintage_*` queries |
| `dashboard/pages/vintages.py` | the page |
| `tests/test_stocks_vintages.py` | storage, scoring and page checks |
