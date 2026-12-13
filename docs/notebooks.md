# Notebooks (marimo apps in the control panel)

The control panel has a **Marimo** tab. It shows whether the notebook server is running (and whether it starts at boot), then one card for each notebook in `scripts/marimo/`, grouped under a heading per folder. A card shows the notebook's title and a short description (both read from the notebook itself) and an Open link, which opens the notebook full screen in its own browser tab. Each notebook is a [marimo](https://marimo.io) app, in app mode: you can use its widgets (dropdowns, sliders) on the phone, but the code is hidden and cannot be edited there.

The folder says what a notebook is about, and the tab shows the folders in this order (`scripts/web/notebooks.py`, `GROUPS`):

| Folder | Heading on the tab | For |
|---|---|---|
| `results/` | Results: what following the suggestions earned | The money question, and the record |
| `forecasts/` | Forecasts: what a model says, and how good it is | One forecast, its band, and its accuracy |
| `models/` | Models: which one, and why | Models against each other, and what feeds them |
| `evidence/` | Evidence: what the data can and cannot settle | Whether any of it can be believed yet |
| `system/` | The Pi itself | The box, not the stocks |

The included notebooks are read-only:

| Notebook | Reads | Shows |
|---|---|---|
| `system/status.py` | every `data/*.db`, read-only | The whole box at a glance: when each part last wrote anything and whether that is on time, whether the stored history is still there and growing, what changed last, failed collector runs, task-script run counts, and the newest Pi health reading |
| `system/pulse.py` | `data/pulse_monitor.db` | Pi health samples (CPU temperature, load, memory, disk, with a range selector) |
| `evidence/predictability.py` | `data/stocks.db` (daily bars) | Whether daily closes carry any signal: autocorrelation, variance ratios, and past-vs-next return per hold length, each against a shuffled-returns control |
| `evidence/sample_size.py` | `data/stocks.db` (bars, scored forecasts) | How many independent trades, and months, it takes to tell an edge from luck; block-bootstrap intervals on each model's scored net gain |
| `forecasts/suggestion.py` | `data/stocks.db` (forecasts, scores, GBP rates) | Reading a suggestion: every number on one stock's card (median, q10 to q90 band, p_up, call, expected profit in pounds), then whether that model's band and p_up held up |
| `models/ranking.py` | `data/stocks.db` (scores, `champions`) | Why a stock has the model it has: each model against each assignment rule, the stickiness margin, whether the leader's lead is bigger than luck, and the pooled winner |
| `results/ledger.py` | `data/stocks.db` (`paper_trades`, scores) | What the live ledger holds, live against backtest per model, and what it can and cannot tell you |
| `models/hourly_features.py` | `data/stocks.db` (daily and hourly bars, `model_params`) | What the hourly bars give the ridge models: bars per day, realized volatility against the day's move, the EWMA band against the old 60-day spread, late-session momentum against the next day, and the stored ridge weights |
| `evidence/backtest.py` | `data/stocks.db` (daily and hourly bars) | How the walk-forward backtest works, replayed in memory for one model (`ridge_stock` or an old rule) and stock, then four ways it fools you: look-ahead, costs, overlapping trades, picking the best of many settings |
| `models/leaderboard.py` | `data/stocks.db` (scored forecasts) | Every model side by side for a hold length (the Models page): trades, hit rate, net per forecast with a block-bootstrap range, against always-long; and a model-by-stock heat map |
| `models/long_short.py` | `data/stocks.db` (scored forecasts) | Each model's trades split into long and short calls, by hold and stock, and which side its profit comes from |
| `results/what_if.py` | `data/stocks.db` (scored forecasts) | The What if page: replay a stake on a model and stock against always-long and naive, with the worst drop from a peak |
| `models/agreement.py` | `data/stocks.db` (scored forecasts) | How often models make the same call, whether strong agreement pays better, and the result of a simple majority vote |
| `models/horizons.py` | `data/stocks.db` (scored forecasts) | The 1 to 21 day holds side by side: hit rate, net per forecast and per day held, no-trade share, noise, and independent windows |
| `forecasts/price_forecasts.py` | `data/stocks.db` (bars, latest forecasts) | The Decide page: one stock's price with every model's latest forecast and q10 to q90 band drawn after it |
| `results/headline.py` | `data/stocks.db` (`suggestions`, forecasts, scores) | The headline measure, the number the objective is judged by: followed against cash, a same-exposure random timer and buy-and-hold, the four tests, where the overlap-aware interval comes from, and the same rows re-scored at 0, 10 or 30 bps |
| `forecasts/vintages.py` | `data/stocks.db` (`forecast_paths`, bars) | One future day predicted again and again as the forecast was re-made, then error and band coverage by how far ahead it looked, and the last finished vintages judged on the days they all predicted |
| `forecasts/accuracy.py` | `data/stocks.db` (scored forecasts) | "Most accurate" in three senses - return error, pinball loss and ranking quality - pooled and per stock, whether they crown the same model, and whether closer forecasts are the more profitable ones |

The stocks notebooks take their maths from `scripts/stocks/explore.py`, and the explainers (suggestion, ranking, ledger, backtest, headline, vintages, accuracy) use the dashboard's own queries and the forecaster's own rules - `forecaster/headline.py`, `dashboard/vintages.py` and `forecaster/standing.py` - so their numbers match the dashboard and the command line. They need numpy and pandas (the `stocks` extra; installed on the Pi). On a laptop use `uv run --extra notebooks --extra stocks ...`. `STOCKS_DB` points them at another database.

## How it fits together

```mermaid
flowchart LR
    P[Phone, Tailscale] -->|https :443| W[control panel<br/>remote-worker-web.service]
    P -->|https :2718, in an iframe| N[notebook server<br/>notebooks.service]
    W -. GET /api/notebooks .-> L[scripts/marimo/&lt;folder&gt;/*.py]
    N --> L
    N -->|read only| D[(data/*.db)]
```

- `scripts/web/notebooks.py` lists the notebooks and the server status (`GET /api/notebooks`) and is also the notebook server: one process, every notebook at `/nb/<folder>/<name>/` (marimo's dynamic directory resolves the nested path). New files under `scripts/marimo/` appear without restarting the server; the tab picks them up within 10 seconds while it is open. Moving a notebook changes its URL, so a bookmark to the old one stops working.
- The server is its own systemd service (`notebooks.service`), separate from the web UI, so a heavy notebook can never stop the Run page. It listens on `127.0.0.1:2718` and is published to the tailnet only, at `https://<pi-name>.<tailnet>.ts.net:2718`, with `tailscale serve` (never Funnel), the same way as the dashboards. The service is capped at 400 MB of memory.
- **Status:** the web UI checks that something answers on `127.0.0.1:2718` (the badge) and asks systemd whether `notebooks.service` is enabled, i.e. starts at boot. If either is wrong the tab says to run Pi Sync, action `install_notebooks`.
- **At boot:** the installer runs `systemctl enable --now`, so the service starts whenever the Pi powers on, and the Serve route is remembered by Tailscale.

## House style

Every notebook is read in app mode on a phone, so they are all built the same way, on the shared
helper `scripts/utils/notebook_ui.py` and the shared stylesheet `scripts/marimo/_theme.css`. The
reference notebook is `results/headline.py`. Tests in `tests/test_notebook_ui.py` and
`tests/test_notebooks.py` keep the standard in place.

**The spine.** Every page is laid out in this order:

1. Title and one line on what it answers. Always visible, and the control panel card reads it.
2. The page's own answer, in one line: `ui.answer(state, text, threshold)`.
3. `ui.about(...)` - what the page is for, what you can decide from it and what it cannot tell you. Collapsed.
4. The controls, every widget in one row.
5. One `ui.section(...)` per thing shown, each with the notes below.
6. `ui.foot(sources, terms=..., see_also=...)` - where the numbers come from, the words it used, and the related pages.

**The notes.** `ui.section` puts two collapsed accordions under every plot and every table: *How to
read this*, and *What good looks like*, which always reads **Good sign**, **Bad sign**, **Can't tell
yet**, in that order. The third is not optional: with a handful of trades it is usually the true
answer, and it is the one a reader skips when it is not spelled out. Notes are deep rather than
short - they cost nothing while collapsed.

**Verdicts.** `ui.badge` and `ui.answer` take a `state` of `good`, `warn`, `bad` or `unknown` and a
`threshold` naming the bar that was applied, so a verdict cannot quietly come to mean something else.
Only show one where the threshold is already decided, in [OBJECTIVE.md](../OBJECTIVE.md) or in the
code that computes it; never invent a bar for the sake of a badge.

**Plot or table.** A table whose columns are one measure across a category becomes a plot; a table
whose cells are names, timestamps or individual records stays a table. When a plot replaces a table,
pass the table to `ui.section(..., numbers=...)`: it stays, collapsed, so no precision is lost.

**Plots.** Build the figure, then hand it to `ui.figure(fig, height=...)` for the shared layout.
Colours come from the helper: `ui.PALETTE` for series in fixed order (three, never cycled - past
three, label the points instead of colouring them), `ui.BASELINE` grey for a yardstick that is never
a pick, `ui.STATUS` for a verdict, `ui.AXIS` and `ui.GRID` for the chrome. They are one set for both
themes, each clearing 3:1 against marimo's own backgrounds, because a plotly figure bakes its colours
in when the cell runs and a theme toggle would otherwise leave them stale.

**Two things that will bite.** The title cell must stay the **first** `mo.md("...")` string literal
in the file - `notebooks._describe` parses the source without running it and takes that one for the
card, so anything above it silently costs the notebook its card. And `css_file` resolves relative to
the notebook, so a notebook in a folder needs `css_file="../_theme.css"`.

## Adding a notebook

1. Create `scripts/marimo/<folder>/<name>.py` in the folder that matches what it is about (the table above; a new folder needs a line in `GROUPS` in `scripts/web/notebooks.py`, or it goes last under its own name). Folder and file names may use letters, digits, `_` and `-`; anything starting with `_` is ignored, as is `html/` (the snapshot output). Without a `# Title` the card title is the file name with spaces and capitals (`my_notes` shows as "My Notes").
2. Begin the notebook with a markdown cell: `# Title`, a blank line, then one or two sentences saying what it shows. The control panel card uses that title and text (a module docstring works too, and is used first). It is read from the file without running the notebook, so keep it a plain string in `mo.md("""...""")`.
3. Start from `scripts/marimo/results/headline.py`, the reference for the house style above. Like every notebook it puts `scripts/` on the path (`mo.notebook_dir().parents[1]`, two levels up now that notebooks sit in folders) so it can use `utils/`, which is also how it reaches `utils/notebook_ui.py`. A test checks every notebook does this. Set `app_title` and `css_file="../_theme.css"` on `marimo.App`.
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
python tools/dev.py notebooks      # http://127.0.0.1:2718/nb/system/pulse/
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
