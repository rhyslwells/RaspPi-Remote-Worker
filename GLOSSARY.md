# Glossary

Names used for the stocks forecaster's model selection (`scripts/stocks/forecaster/standing.py`).

- **Standing** - a model's scored record over a window: how many trades it placed and its average net profit per trade after costs, next to always-long and naive on the same forecasts.
- **Champion** - the model chosen to win, either for one stock (assigned) or across all stocks (pooled). Only a real model can be champion, never a baseline (naive, seasonal_naive).
- **Pooled** - computed across all stocks together for one hold length, over `CHAMPION_WINDOW_DAYS`. Used as the fallback for a stock with no assigned model.
- **Assigned** - the model chosen for one stock and hold length, held until a challenger beats it by `CHAMPION_MARGIN`. Stored in `champions`; every change is appended to `champion_history`.
- **Winner (auto)** - the model dropdown value (`AUTO_MODEL`) that means "use the assigned model, else the pooled champion".
