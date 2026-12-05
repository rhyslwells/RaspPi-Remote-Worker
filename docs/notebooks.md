# Notebooks (marimo apps in the control panel)

The control panel has a **Marimo** tab. It shows whether the notebook server is running (and whether it starts at boot), then one card for each file in `scripts/marimo/`. A card shows the notebook's title and a short description (both read from the notebook itself) and an Open link, which opens the notebook full screen in its own browser tab. Each notebook is a [marimo](https://marimo.io) app, in app mode: you can use its widgets (dropdowns, sliders) on the phone, but the code is hidden and cannot be edited there. The included notebooks are read-only:

| Notebook | Reads | Shows |
|---|---|---|
| `pulse.py` | `data/pulse_monitor.db` | Pi health samples (CPU temperature, load, memory, disk, with a range selector) |
| `stocks_predictability.py` | `data/stocks.db` (daily bars) | Whether daily closes carry any signal: autocorrelation, variance ratios, and past-vs-next return per hold length, each against a shuffled-returns control |
| `stocks_sample_size.py` | `data/stocks.db` (bars, scored forecasts) | How many independent trades, and months, it takes to tell an edge from luck; block-bootstrap intervals on each model's scored net gain |
| `stocks_suggestion.py` | `data/stocks.db` (forecasts, scores, GBP rates) | Reading a suggestion: every number on one stock's card (median, q10 to q90 band, p_up, call, expected profit in pounds), then whether that model's band and p_up held up |
| `stocks_ranking.py` | `data/stocks.db` (scores, `champions`) | Why a stock has the model it has: each model against each assignment rule, the stickiness margin, whether the leader's lead is bigger than luck, and the pooled winner |
| `stocks_ledger.py` | `data/stocks.db` (`paper_trades`, scores) | What the live ledger holds, live against backtest per model, and what it can and cannot tell you |
| `stocks_hourly_features.py` | `data/stocks.db` (daily and hourly bars, `model_params`) | What the hourly bars give the ridge models: bars per day, realized volatility against the day's move, the EWMA band against the old 60-day spread, late-session momentum against the next day, and the stored ridge weights |
| `stocks_backtest.py` | `data/stocks.db` (daily and hourly bars) | How the walk-forward backtest works, replayed in memory for one model (`ridge_stock` or an old rule) and stock, then four ways it fools you: look-ahead, costs, overlapping trades, picking the best of many settings |
| `stocks_leaderboard.py` | `data/stocks.db` (scored forecasts) | Every model side by side for a hold length (the Models page): trades, hit rate, net per forecast with a block-bootstrap range, against always-long; and a model-by-stock heat map |
| `stocks_long_short.py` | `data/stocks.db` (scored forecasts) | Each model's trades split into long and short calls, by hold and stock, and which side its profit comes from |
| `stocks_what_if.py` | `data/stocks.db` (scored forecasts) | The What if page: replay a stake on a model and stock against always-long and naive, with the worst drop from a peak |
| `stocks_agreement.py` | `data/stocks.db` (scored forecasts) | How often models make the same call, whether strong agreement pays better, and the result of a simple majority vote |
| `stocks_horizons.py` | `data/stocks.db` (scored forecasts) | The 1 to 21 day holds side by side: hit rate, net per forecast and per day held, no-trade share, noise, and independent windows |
| `stocks_price_forecasts.py` | `data/stocks.db` (bars, latest forecasts) | The Decide page: one stock's price with every model's latest forecast and q10 to q90 band drawn after it |

The stocks notebooks take their maths from `scripts/stocks/explore.py`, and the four explainers (suggestion, ranking, ledger, backtest) use the dashboard's own queries and the forecaster's rules, so their numbers match the dashboard. They need numpy and pandas (the `stocks` extra; installed on the Pi). On a laptop use `uv run --extra notebooks --extra stocks ...`. `STOCKS_DB` points them at another database.

## How it fits together

```mermaid
flowchart LR
    P[Phone, Tailscale] -->|https :443| W[control panel<br/>remote-worker-web.service]
    P -->|https :2718, in an iframe| N[notebook server<br/>notebooks.service]
    W -. GET /api/notebooks .-> L[scripts/marimo/*.py]
    N --> L
    N -->|read only| D[(data/*.db)]
```

- `scripts/web/notebooks.py` lists the notebooks and the server status (`GET /api/notebooks`) and is also the notebook server: one process, every notebook at `/nb/<name>/`. New files in `scripts/marimo/` appear without restarting the server; the tab picks them up within 10 seconds while it is open.
- The server is its own systemd service (`notebooks.service`), separate from the web UI, so a heavy notebook can never stop the Run page. It listens on `127.0.0.1:2718` and is published to the tailnet only, at `https://<pi-name>.<tailnet>.ts.net:2718`, with `tailscale serve` (never Funnel), the same way as the dashboards. The service is capped at 400 MB of memory.
- **Status:** the web UI checks that something answers on `127.0.0.1:2718` (the badge) and asks systemd whether `notebooks.service` is enabled, i.e. starts at boot. If either is wrong the tab says to run Pi Sync, action `install_notebooks`.
- **At boot:** the installer runs `systemctl enable --now`, so the service starts whenever the Pi powers on, and the Serve route is remembered by Tailscale.

## Adding a notebook

1. Create `scripts/marimo/<name>.py`. The name may use letters, digits, `_` and `-`; files starting with `_` are ignored. Without a `# Title` the card title is the name with spaces and capitals (`my_notes` shows as "My Notes").
2. Begin the notebook with a markdown cell: `# Title`, a blank line, then one or two sentences saying what it shows. The control panel card uses that title and text (a module docstring works too, and is used first). It is read from the file without running the notebook, so keep it a plain string in `mo.md("""...""")`.
3. Start from `scripts/marimo/pulse.py`: it puts `scripts/` on the path (`mo.notebook_dir().parent`) so it can use `utils/`.
4. Read data read-only: `collector_base.connect_ro(path)` opens SQLite with `mode=ro`. Never write to `data/`, and never read `credentials.json` or the Sheet from a notebook.
5. Push. Nothing needs restarting for a new notebook; restart `notebooks.service` after a change to `scripts/utils/` that a notebook imports.

Extra packages a notebook needs go in the `notebooks` extra in `pyproject.toml` (marimo and plotly are in it; plotly is also in `stocks`).

## Setup on the Pi (done once)

```bash
cd ~/Desktop/RaspPi-Remote-Worker
git pull                              # git_pull_update also syncs the notebooks extra
bash scripts/web/deploy/install_notebooks.sh
```

Or from the page, with no SSH: Pi tab, **Pi Sync**, action `dependencies`, then action `install_notebooks`.

If marimo is missing, run `uv sync --locked --extra stocks --extra notebooks` first (`pi_sync` action `dependencies` does the same). The script installs and starts `notebooks.service`, checks it answers on localhost and publishes port 2718 with `tailscale serve`. Safe to run again. `--uninstall` removes the service and the Serve route; `scripts/marimo/` and `data/` stay. Logs: `logs/notebooks.log`.

## Trying it on a laptop

```
python tools/dev.py notebooks      # http://127.0.0.1:2718/nb/pulse/
python tools/dev.py control        # in a second terminal: the Marimo tab now works
```

Needs `uv sync --extra notebooks`. The pulse notebook reads the real `data/pulse_monitor.db` if it exists, otherwise it shows "No samples yet".

## Safety

- App mode is read-only for viewers, and the server is only reachable over Tailscale. As with the rest of the panel, being on the tailnet is the control.
- The unit is sandboxed like the dashboards (`ProtectSystem=strict`, home read-only, only `data/` and `logs/` writable because SQLite WAL needs it for read-only connections).
- A notebook is code that runs on the Pi: only commit notebooks you wrote or reviewed.

## Not part of this

- Editing notebooks from the phone (`marimo edit`), or running a notebook as a scheduled task: use a task script in `scripts/` for that.
- Authentication beyond Tailscale.
