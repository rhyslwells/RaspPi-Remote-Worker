# Changelog

Version lives in `pyproject.toml` (`version = "..."`). Newest first. Bump rules are in [docs/scripts.md](docs/scripts.md#versioning).

## 0.41.0 - 2026-12-13

A per-stock q10-q90 band for every model, and a standard way to measure a candidate forecasting model
before it goes near the live set. **No schema change, no new dependency.** Stored bands change, so the
model versions were bumped and a rebuild is needed: `forecast.py backtest --rebuild` and
`forecast.py ag-backtest --rebuild`, then `forecast.py replay`.

- **New, `scripts/stocks/forecaster/bands.py`**: the band is now fitted per stock and per hold instead of
  being one shared EWMA volatility times sqrt(h) read off a normal curve. Three parts, each measured on
  the stored bars: a HAR regression for the volatility actually coming over the next h days (beats EWMA
  out of sample by ~8% at 21 days, ~0.5% at 1 day); that stock's own variance ratio, because h days of
  variance is not h times one day's (21-day: V 0.695, SHEL 0.795, NFLX 1.170); and the empirical,
  asymmetric shape of its standardised returns (at 1 day the true 80% interval is 0.93x the normal one,
  at 21 days it is right-skewed). Per-stock estimates are shrunk toward the all-stock value by sample
  size, so a thin history gets the pooled answer and earns its own as evidence accumulates.
  **Measured: ~2-5% tighter at honest 80% coverage at all five holds** (1 day -3.2%, 2 -1.7%, 5 -4.5%,
  10 -3.4%, 21 -3.4%). It is not uniformly narrower - in turbulent stretches it is up to 1.4x wider than
  the old band - what it buys is calibration.
- **`engine.band_of`** is the one place a band is chosen, and `engine.band_book` builds the book from the
  whole watchlist so a `--symbol` run gives the same band as a full one. `ag.py` goes through both, so
  AutoGluon now gets the same band as every other model instead of its own.
- The band is built in log space, so its width is proportional to (1 + median): two models on the same
  day no longer have byte-identical widths. `p_up` is read off the new half-width.
- **Fitted bands are stored** in `model_params` under the model name `band` on live runs, like the ridge
  fits, so the dashboard can say when a band was last refreshed.
- **Model versions bumped** (`naive-2`, `snaive5-2`, `ridge-stock-3`, `ridge-pooled-3`, `ens-3`, and
  `-band-2-` in the AutoGluon version string). The maths of those models did not change; the q10/q90
  stored beside each forecast did, so old and new rows must not be read as one sample.
- **New, `tools/stocks_candidates.py` and `tools/candidates/`**: measure a candidate model against the
  live ones on the same days, through the real pipeline (`engine.write_forecast`, `engine.evaluate`), so
  cost, stake, direction threshold, always-long and coverage mean what they mean on the dashboard. Adds
  `band80_%` (each band rescaled to honest 80% coverage, the only fair width comparison), a paired error
  skill against `naive` on identical rows, a non-overlapping trade count, and a look-ahead self-test.
  Reports all five holds. See `tools/candidates/README.md` for the contract and the graduation path.
- **Three candidates measured and not graduated**: an analogue (k-nearest-neighbour) forecaster, a local
  linear trend state-space model and per-stock gradient-boosted trees. None beats `naive` on price error
  at any hold. Longer training windows won at every hold for all three. Every model-native band was
  worse than the shared one once rescaled to honest coverage. Numbers in `OBJECTIVE.md`.
- **New, `tools/stocks_bands.py`**: read-only walk-forward comparison of the new band against the old.
- **New, `tests/test_stocks_bands.py`**: no look-ahead (including a price spike after the issue day),
  coverage near 80% at all five holds, the shrink and clip guards, the shared-band fallback, and
  `save_params` storing the band.
- **Bug fix, `ag.py`**: the first wiring of the new band used `ret` before it was assigned, so every
  AutoGluon block failed. Caught by running `ag-backtest`, not by the unit tests.
- **Docs**: `OBJECTIVE.md` records the user's 2026-12-13 decision that ledger profit, not price
  accuracy, is the measure that decides whether work counts, plus a status addendum for the nine
  measured models. `docs/models.md` describes the new band. Future work is in `debug/stocks/future/`.

## 0.40.4 - 2026-12-13

Batch 5 of the notebook rebuild, the last: the three Evidence pages and the two System pages move
onto the app-mode spine, finishing all 18. **No schema change, no new dependency**; restart
`notebooks.service` to pick it up.

- **Bug fix, `system/status.py`**: it queried a `health_snapshots` table with columns `load_1min`,
  `memory_used_pct` and `uptime_hours`. Nothing creates that table - the writer
  (`utils/health_metrics.store_snapshot`) makes a `health` table with `taken_at`, `load_1m`,
  `mem_used_pct` and `uptime_h`. So the Pi health row in its freshness table always read "never" and
  its Pi section always said "no samples yet". Both work now.
- **`system/status.py`** leads with a status strip, one coloured row per part of the system, so "is
  the box fine?" is one look instead of six tables; the tables stay, in the collapsed numbers blocks.
  Its Pi readings carry verdicts only for CPU temperature and disk, the two limits
  `utils/health_metrics.py` actually decides; load, memory and uptime are shown marked "no limit set"
  rather than being held to a threshold invented in a notebook.
- **`system/pulse.py`** becomes three sections - temperature, disk, load and memory - so the two with
  decided limits get real verdicts and the two without are explicitly exempt. It also now says when
  the sample count falls short of the one-every-five-minutes it should be, which is how a stopped
  timer shows up.
- **`evidence/sample_size.py`** gains a bar chart comparing the independent trades an edge needs
  against the champion rule's own 100-trade minimum. On current data every hold needs more, which is
  the clearest statement yet of why that minimum is a floor rather than proof. Long waits are now
  given in years once months stop being imaginable.
- **`evidence/predictability.py`** turns its noise bands into filled regions behind the real line and
  its correlation table into a dot plot, with the shuffled-noise range drawn as a thick bar *behind*
  each dot - so "inside the noise" is a visual fact rather than a p value to interpret. Bars and dots
  inside their band are drawn grey, because they say nothing.
- **`evidence/backtest.py`** gains the summary the page was missing: one bar chart of how much each
  flaw inflates the apparent result, measured on the chosen stock and model. Overlapping trades are
  deliberately absent from it and the notes say why - that flaw moves the confidence, not the average.
  Its overlap section now draws the naive and block-bootstrap intervals on one axis, same centre,
  honestly different widths.

New in the shared helper: `status_strip(rows)`, one coloured row per part from `(state, part,
detail)`, with the state in words as well as in colour; and the stylesheet rules for it, including
stacking the detail onto its own line on a phone. Six new tests cover it.

## 0.40.3 - 2026-12-13

Batch 4 of the notebook rebuild: all six Models pages move onto the app-mode spine. **No schema
change, no new dependency**; restart `notebooks.service` to pick it up.

- **`models/ranking.py`** had one chart and three tables. Every model's record on a stock is now a dot
  plot where the *marker* carries what the rule decided, not just the money: filled blue wears the
  title, hollow blue qualifies but was not chosen, hollow grey failed a test, filled grey is a
  baseline. A profitable model that was refused is then visible at a glance, with the reason on hover.
  The pooled winner uses the same marks.
- **`models/leaderboard.py`** said the same thing twice, as a seven-column table and an angled-label
  bar chart. Both are replaced by one horizontal dot plot with intervals, readable on a phone, and the
  stock-by-stock grid now reports how many models change sign across stocks - 4 of 4 on current data.
- **`models/horizons.py`** compares holds as a dot plot with intervals, with always-long as a tick on
  each row. The hit-rate chart is no longer a bar chart on a cropped axis, which made two points of
  difference look dramatic.
- **`models/long_short.py`** puts each model's long and short calls on one row of a shared axis, so
  the gap between the two sides - the thing the page exists to show - is the visible feature.
- **`models/agreement.py`** turns the bucketed bar chart into a line whose marker *area* is the number
  of days behind each point, because the high-agreement bucket is always the smallest and that is how
  a rule gets fitted to a handful of lucky days.
- **`models/hourly_features.py`** keeps its four plots and converts the ridge-weight table to a
  diverging heat map; signed weights on standardised inputs are what a diverging scale is for, and the
  usual honest result - everything near zero - now reads as a pale grid instead of a wall of numbers.

Four wording corrections found by reading the rendered pages rather than the tests: `ranking` reported
"N of M stocks have a model" using the assigned count as the denominator, and said no stock had one
when seven assignments stood at other hold lengths; `horizons` printed "21.0 days" and marked a green
badge on a hit rate above chance at a hold that loses money; `long_short` claimed "every model is
long-only" while one lost on both sides.

## 0.40.2 - 2026-12-13

Batch 3 of the notebook rebuild: the three Forecasts analysis pages move onto the app-mode spine.
**No schema change, no new dependency**; restart `notebooks.service` to pick it up.

- **`forecasts/accuracy.py`** was four tables and no charts. All four are now plots: the model
  comparison is a scatter of error skill against band skill (so a model good at one and bad at the
  other is visible rather than inferred), per-stock agreement is a grid, the gate comparison is a
  horizontal bar, and daily rank correlation is a dot plot with 80% intervals.
- **`forecasts/vintages.py`** gains four charts. The overlay of successive forecasts for one day uses
  one hue at increasing opacity, newest strongest, rather than cycled colours, so "did the later
  vintages move toward the outcome" reads off the shading. The headline now judges both of the rules
  it names - beating no-change *and* a band within 10 points of the 80% it claims - so a green mark
  can no longer carry a badly calibrated band.
- **`forecasts/price_forecasts.py`** draws every model's forecast in a single colour, with identity
  on hover and in the numbers table: eight models would have exhausted the three-colour palette, and
  the chart's question is the spread, not which model is which. Its eight-column markdown table is
  now a real table, readable on a phone.
- Shared helper gains `scatter_guard`: a scatter with fewer than two points says so in words instead
  of drawing a degenerate axis.

## 0.40.1 - 2026-12-13

Batch 2 of the notebook rebuild: the two Results pages and the suggestion explainer move onto the
app-mode spine. **No schema change, no new dependency**; restart `notebooks.service` to pick it up.

- **`results/ledger.py`** had no charts and three tables. The per-model figures are now a dot plot of
  live net per trade, and live-against-backtest is a scatter with a 45 degree line, so "is the backtest
  flattering us" is one look rather than a column comparison. The suggestions themselves stay a table,
  now sortable, because they are individual records. Its answer line says how many independent live
  trades stand behind everything else on the page.
- **`results/what_if.py`** keeps its one chart and gains the spine: the yardsticks are drawn as dotted
  grey against the rule's solid line, and the drawdown is explained as the number that decides whether
  a curve was followable.
- **`forecasts/suggestion.py`** turns the p_up calibration table into a calibration curve against the
  diagonal, with the marker size showing how many forecasts stand behind each point, and falls back to
  a plain note when fewer than two p_up bands have data.
- **`ui.scatter_guard`** is the shared answer to "one point is not a comparison": a scatter with fewer
  than two points says so in words instead of drawing a degenerate axis.

## 0.40.0 - 2026-12-13

The marimo notebooks get the same treatment the dashboard got in 0.39.0, for reading in app mode on a
phone: one shared spine, explanation hidden behind accordions until you want it, and a computed verdict
instead of a wall of figures. **No schema change, no new dependency, no new systemd unit**; restart
`notebooks.service` to pick it up, because the notebooks now import `scripts/utils/`.

- **A shared helper and stylesheet.** `scripts/utils/notebook_ui.py` owns the page answer, the sections,
  the notes, the badges, the glossary and the plot defaults; `scripts/marimo/_theme.css` owns the look,
  loaded through each notebook's `css_file`. The house style is written down in
  [docs/notebooks.md](docs/notebooks.md#house-style) and held in place by tests.
- **Every page answers its own question first.** One line at the top, in plain words, with the threshold
  it applied named beside it - and a verdict badge on each section, only where
  [OBJECTIVE.md](OBJECTIVE.md) already fixes the bar.
- **The explanation is there when you want it.** Every plot and every table carries two closed notes:
  *How to read this*, and *What good looks like*, which always says **Good sign**, **Bad sign** and
  **Can't tell yet** - the last because with this little evidence it is usually the true answer.
- **Colours that survive both themes.** One validated set rather than a pair swapped at render time: a
  plotly figure bakes its colours in when the cell runs, so each series, status and chrome colour here
  clears 3:1 against both of marimo's backgrounds. A test measures it.
- **Headline is the reference.** `results/headline.py` is rebuilt on the spine: its ten-column table is
  now a dot plot of the edge per hold length with its 80% interval, the four tests are a strip of
  badges, and every table it replaced is still there, collapsed, under *The numbers*. The remaining 17
  notebooks follow in batches.

## 0.39.0 - 2026-12-12

The stocks dashboard on a phone: charts where the tables were too wide to read, one card per row
where a table is still the right answer, and colours that survive both themes and colour blindness.
**No schema change, no new dependency, no new systemd unit**; restart the dashboard to pick it up.

- **Charts lead, the numbers follow.** Four tables that were too dense to read are now drawn, with the
  table itself behind a closed *Show the numbers*: the headline edge over a random timer at each hold
  length with its 80% interval (Ledger), total net by model (Ledger), every stock against every model's
  skill versus naive as a grid with a star on the pairs that are not luck (Models), and how often each
  model's band held the real price against the 80% it aims for (Models).
- **`dashboard/charts.py`**, new: one palette for every figure. The dark-mode switch is CSS only, so a
  figure built in Python cannot be rebuilt when it flips and every colour has to work on the light card
  and the dark one at once. The old chart colours did not: orange sat at 2.2:1 on white and two of them
  fell outside the dark band. Above and below zero are now blue against red, not green against red,
  which a red-green colour blind reader sees as one colour (separation 4.0 against a bar of 8; blue
  against red measures 26.8). Green and red stay in the text and badges, where the sign is written out.
- **Every wide table is one card per row under 768 px.** Ledger, Models and Status tables were 5 to 10
  columns, so on a phone each column was a few characters wide and every heading wrapped down the
  screen. The full tables are unchanged from the md breakpoint up, where they fit.
- **Dropdown lists.** Dash's default list is 200 px, about five rows, so nearly every list needed a
  scroll to see choices that would have fitted; they are 380 px now. The chosen row is bold with a bar
  down its left edge instead of sharing Dash's purple with whatever the pointer is over, the accents
  follow the app's palette in both themes, and the search box no longer has a see-through strip around
  it for the rows to scroll through.
- **Each heading names its window.** The Models leaderboard is all stored history while the assignment,
  skill and band sections are the last `CHAMPION_STOCK_WINDOW_DAYS` days, which is why their
  net-per-trade figures differ; the headings said neither.
- **Two duplicates removed.** The Ledger's "Following them made" tile was the headline table's
  "Followed, total" directly above it, and Status's three last-run tiles were the first rows of "Recent
  collector runs" directly below them.
- **FAQ.** Nine terms the Ledger uses and the FAQ did not explain: random timer (same exposure), edge
  over the random timer, 80% interval, in the market, independent trades, buy-and-hold (as distinct
  from always-long), the ledger, and walk-forward replay.
- **Decide** opens with a closed "What this page is for", and the Recent forecasts table now has the
  "How to read this" box every other table already had. **Vintages** opens with a line saying what it
  is for: what retraining does to a forecast, which is the machinery behind the suggestions.
- **"Why buy" is four short lines, not a paragraph.** The stored sentence ran to 40 to 60 words and spent
  most of them on what the card and the page already said: the stock, the model, the hold length, and that
  it is this stock's best model. `decision.reason_bullets` builds the reason from the suggestion's stored
  *fields* (`reason_json`) instead of its sentence, so it is now "+0.66% expected, -11.4% to +12.7% / 53%
  chance of a rise / 11.4% closer than naive (p 0.00) / +£0.37 a trade over 351 trades, vs +£0.33
  always-long" - and rows written long before this read short too, with no replay to rebuild them. The
  stored sentence is untouched, because it is the record. The "replayed (champion as it would have been
  that day)" footer is now a three-word link to the FAQ entry for walk-forward replay, and the card is
  headed by the issue date rather than the date, time and zone.
- `components.row_card`, `cards_or_table`, `cards_from_rows`, `collapsed` and `money_class`, new: the
  patterns the pages had each written out, now shared.

## 0.38.0 - 2026-12-12

First-time setup on the Pi is one resumable command, and the watchlist is ten tickers instead of
twenty-one. **No schema change, no new dependency, no new systemd unit**, and the nightly, backup and
prune timers are untouched.

- **Ten tickers.** `WATCHLIST` is now AMZN, MSFT, GOOGL, NFLX, AAPL, V, SAP, JPM, SHEL, COST: the ones the
  stored results are actually built on. The eleven dropped (VUSA, CRM, ADBE, SPGI, UBER, BKNG, DUOL, INTU,
  CSU, BLK, NG) had never collected a bar, so nothing is lost, and a first-run backfill and backtest now
  finish in a sitting. `EXCHANGES` and `SESSIONS` are unchanged, `TSE` included.
- **`scripts/stocks/setup.py`**, new: the whole first run as one command, meant for SSH.
  `setup.py --all` does backfill 1d (1500 days), backfill 1h (700 days), check, backtest (120 days),
  ag-backtest (60 days, best effort), replay, status and one live fetch-and-run, in that order. Each
  finished step is recorded in `data/stocks_setup.json`, so a dropped connection, a timeout or a reboot
  costs that step, not the run: the same command carries on where it stopped. A failed step records
  nothing and stops the rest. It takes a `stocks_setup` lock, needs no sudo, and installs nothing.
  `--list`, `--only STEP`, `--from STEP` and `--force` are there too.
- **`collect.py backfill` no longer requires `--symbol`**: without it, it backfills the whole watchlist.
  It was a required argument, which is why a full history load meant pasting every ticker by hand.
- **`replay` is now a `stocks_forecast` job**, so the last SSH-only setup step works from the phone.
  Without tickers it covers every stock with forecasts.
- **`stocks_collect`'s timeout is 3600s** (was 900s): a ten-ticker daily backfill plus 700 days of hourly
  does not fit in fifteen minutes, so from the web UI it was killed part-done.
- **`install_stocks.sh --yes`** installs the timers without the `y/n` prompt, for an unattended run. An
  unrecognised argument is now rejected rather than ignored, so a typo like `--uninstal` no longer
  installs instead of removing. `pi_sync` is unaffected.
- **Docs:** `docs/stocks.md` (the ten tickers, `setup.py`, and that a command with no `--symbol` covers the
  watchlist), `docs/scripts.md` (`replay`, the new timeout). The local runbook now points at a new
  `debug/stocks/SSH-FIRST-RUN.md`, the step-by-step for once you are on the Pi, and drops two claims that
  were wrong: that an empty `--symbol` already worked, and that `replay` was SSH-only.
- **Checked.** `uv run pytest` 218 passed, ruff clean on the new files. `setup.py --list` and a failing
  `--only status` were run against a scratch database: the failure is named, no state file is written and
  the exit code is 1. Not run: anything against the real Pi, and the `backtest` step's real cost on a Pi 5,
  which stays unmeasured. That is why the command resumes.

## 0.37.0 - 2026-12-12

The Marimo tab, reorganised: notebooks now live in a folder per subject and the tab groups them under a heading each. One new notebook says whether the whole box is still working, and three explain the forecasts. Nothing else changed, and no notebook writes anything.

**Notebooks are in folders now.** `scripts/marimo/<folder>/<name>.py`, served at `/nb/<folder>/<name>/`, so **every notebook URL has changed** and an old bookmark 404s. The folders, in the order the tab shows them (`GROUPS` in `scripts/web/notebooks.py`): `results/` (headline, ledger, what_if), `forecasts/` (price_forecasts, vintages, accuracy, suggestion), `models/` (ranking, leaderboard, agreement, long_short, horizons, hourly_features), `evidence/` (predictability, sample_size, backtest) and `system/` (status, pulse). The `stocks_` prefix is gone from the file names: the folder and the notebook's own title say what it is. `GET /api/notebooks` now returns `group` on each notebook plus a `groups` map of headings, and the tab heads each run of cards with it. Discovery walks subfolders at any depth, skipping anything starting with `_` and the snapshot folder; the notebooks reach `scripts/` with `mo.notebook_dir().parents[1]`, and a test checks each one does. `tools/notebook_snapshot.py` walks the folders too, takes a path, a bare name or a whole folder in `--only`, skips `system/` by default and groups its index.

**`system/status.py` (*Is everything still running?*)** - the high-level health page: when each part last wrote anything and whether that is on time (health samples, bars, collector runs, forecasts, scores, suggestions, ledger, model refits, task scripts), whether the stored history is still there and growing (rows, oldest, newest, days covered, rows per day per table), what changed last, the last 20 collector runs with failures called out, what each task script has done, and the newest Pi health reading against its worst in 24 hours. It reads every `data/*.db` read-only, degrades to "not installed yet" where a database is missing, and deliberately shows no run parameters or results.

Three notebooks for the forecasts, on the Marimo tab. All read-only, and each reuses the module the thing it explains is built from, so its numbers match the dashboard and the command line.

- **`results/headline.py` (*Stocks: the headline measure*)** takes apart the number the objective is judged by: followed against cash, against a random timer in the market as often, and against buy-and-hold; the four tests of "Done when" with the figure behind each; the cumulative daily edge; and why the overlap-aware interval is wider than a naive one (3x at the 21-day hold on today's data). The same stored rows can be re-scored at 0, 10 or 30 bps, and with every sell treated as a hold, which is the open cost question in [OBJECTIVE.md](OBJECTIVE.md) made answerable. Nothing had explained this measure before: no notebook read the `suggestions` table.
- **`forecasts/vintages.py` (*Stocks: how a forecast changes as it is re-made*)** follows one future day through every vintage that predicted it, against what happened, then scores error and band coverage by how far ahead the forecast looked, and judges the last finished vintages on the days they all predicted. It is the first notebook to read `forecast_paths`, and the explainer the dashboard's Vintages page did not have.
- **`forecasts/accuracy.py` (*Stocks: accurate in which sense?*)** measures the three readings of "most accurate" - return error (the champion rule's own test, with its Diebold-Mariano p), pinball loss over q10 / median / q90, and ranking quality (rank correlation, including the cross-sectional one each day) - pooled and per stock, counts the stocks where they crown different models, sets error skill against profit, and shows how many stock-and-model pairs each candidate gate would let through. It gives OBJECTIVE.md's open question "return error, pinball loss, or ranking quality?" a number instead of an opinion.
- `forecaster/headline.py` gained public `holds(conn, source)` and `rows(conn, source, hold, symbols=None)`, which `measure` now calls. No behaviour change; the notebook re-scores the same rows at another cost instead of copying the query.
- Documented in [docs/notebooks.md](docs/notebooks.md), with pointers from [docs/stocks.md](docs/stocks.md) and [docs/vintages.md](docs/vintages.md).

## 0.36.2 - 2026-12-12

Documentation scope: `docs/` now covers only the task runner and the stocks subsystem. No code change.

- **Removed the "Energy data" section from [docs/ideas.md](docs/ideas.md)** (carbon intensity, modelled wind, an energy dashboard direction). The GB grid collector it belonged to was removed in 0.25.0, so those ideas had no subsystem to attach to; they are recoverable from git history before 0.25.0. The page's intro now states the scope, and [README.md](README.md) and [docs/faq.md](docs/faq.md) no longer list energy data among what `ideas.md` holds.
- `pi_sync`'s `remove_grid` action is unchanged and still documented in [docs/scripts.md](docs/scripts.md): it deletes leftover grid systemd units from Pis that ran the old subsystem.

## 0.36.1 - 2026-12-06

The headline now judges timing skill, not just owning the stock. **No behaviour change to forecasting, scoring or the champion rule**, and no schema, dependency, script-contract or systemd change. The dashboard needs a restart for the Ledger page.

- **Why.** Against buy-and-hold the headline failed everywhere, but that bar cannot be met with a cash default: the rule is in the market on a minority of days (2%, 1%, 4%, 12% and 17% of suggestions at 1, 2, 5, 10 and 21 days), and in a rising market a mostly-cash rule trails owning the stock whatever its timing. Dropping the sells lifts 21 days only from +0.22 to +0.33 against +1.08. The cost is the cash, not the models. The user chose the same-exposure yardstick for the bar (OBJECTIVE.md, "Done when").
- **What changed.** `forecaster/headline.py` adds `exposure`, `matched` and `edge`. `matched` is what a random timer in the market as often as the rule, in the same buy and sell mix, would have earned on the same windows (`exposure_buy * always-long + exposure_sell * short`, a short earning minus buy-and-hold less the cost); `edge` is followed minus that, with the same overlap-aware 80% interval as before. The verdict now tests the edge in place of the gap to buy-and-hold. The gap is still computed and shown, not judged. `forecast.py headline` and the Ledger page show the new columns (in market, buy-and-hold, same exposure, edge with its interval) and drop the always-long column from the table; it stays in the result as `long`. Docs: [docs/stocks.md](docs/stocks.md#the-headline-what-following-the-suggestions-earned).
- **Result (replay, 10 stocks), edge in % of the stake per suggestion, 80% interval:** 1 day +0.00 (-0.00 to +0.01), 2 days +0.00 (-0.00 to +0.01), 5 days -0.05 (-0.08 to -0.02), 10 days +0.05 (-0.03 to +0.12), 21 days +0.11 (-0.13 to +0.34). None meets the four tests. The 10 and 21 day edges are positive but not clear of zero, the 5-day hold is clearly worse than chance, and the 1 and 2 day holds are in the market too rarely to judge. The 0.36.0 verdicts (all five trailing buy-and-hold) stay true as the gap.
- **Checked.** Tests: 200 passed. New ones pin the yardstick with hand-calculated numbers, a rule with no timing getting an edge of exactly 0 however it leans, a rule that just owns a rising market getting an edge of 0, and a rule that buys only the best days getting a positive edge while still trailing buy-and-hold; the oracle in the placebo fixture gets a positive edge. Ruff clean. The headline ran read-only on the real database.
- **Not done.** The significance sweep of the champion bar (`tools/stocks_placebo.py --skill-p ... --min-trades ...`, built in 0.36.0) has no result: a first full run (8 bars, 12 rounds, about 8 minutes a round) was stopped after 3 rounds. Edge for the placebo rounds is not yet in the placebo report.
- **Honest limits.** The random timer is an expectation, not a simulation: it uses the rule's own share of buys and sells and each window's own outcome, so it ignores that the rule's days are not independent of the stock. A hold length that is in the market on a few percent of days has little to judge.

Deploy: pull and restart `stocks-dashboard.service`. Nothing to run on the Pi.

## 0.36.0 - 2026-12-06

The headline measure for the stocks objective: what following the suggestions earned, against cash and against buy-and-hold, per hold length. Every change to the champion rule is meant to be judged by it ([OBJECTIVE.md](OBJECTIVE.md)). **No behaviour change to forecasting, scoring or the champion rule**, and no schema, dependency, script-contract or systemd change; it only reads `suggestions`, `forecasts` and `forecast_evals`. The dashboard needs a restart for the Ledger page.

- **`scripts/stocks/forecaster/headline.py`.** For each hold length, over the stored suggestions of one source (`replay` or `live`) whose call has been scored: followed (a hold earns 0), always-long (pays the cost every window, as the champion rule scores it), buy-and-hold (owns the stock over the same windows, no cost) and the gap of followed minus buy-and-hold with an 80% interval. The interval does not count overlapping suggestions as independent: it averages the gap over the stocks on each issue day and uses a Newey-West standard error over the hold length. It also gives independent (non-overlapping) trades, the buys and sells on their own, and a verdict against the first four tests of "Done when" in OBJECTIVE.md. New constant `HEADLINE_MIN_TRADES` (30).
- **Why buy-and-hold is not always-long.** Always-long pays the 10 bps cost in every window, so at a 1-day hold it shows -0.05% a day, and a strategy that merely trades less would appear to beat it. A real buy-and-hold buys once. The gap is measured against the cost-free yardstick and always-long stays as its own column.
- **Where to see it.** `python scripts/stocks/forecast.py headline [--source replay|live]` (read-only), and the top of the dashboard's Ledger page (replay and live, with how to read it). Docs: [docs/stocks.md](docs/stocks.md#the-headline-what-following-the-suggestions-earned).
- **First result (10 stocks, the walk-forward replay).** Gap to buy-and-hold, % of the stake per suggestion, 80% interval: 1 day -0.05 (-0.11 to +0.00), 2 days -0.11 (-0.20 to -0.01), 5 days -0.33 (-0.56 to -0.11), 10 days -0.42 (-0.82 to -0.02), 21 days -0.85 (-1.66 to -0.04). Following the suggestions trails owning the stocks at every hold length, with the interval's upper end at or below zero, and none of the five meets the four tests. Independent trades: 68, 31, 40, 52 and 37. The earlier "trails buy-and-hold at 5, 10 and 21 days" compared with always-long; against buy-and-hold the 1 and 2 day holds trail too. The followed and always-long figures equal the 0.35.2 placebo run's for the real models.
- **`tools/stocks_placebo.py` can sweep the champion bar.** `--skill-p` and `--min-trades` take several values. The placebo forecasts of each round are written once and replayed at every combination, and a table sets the real champion count beside the placebo's at each. The bar is put back after each measurement; the rule and its defaults are unchanged. Without the options the tool behaves as in 0.35.2.
- **Checked.** Tests: 197 passed (13 new in `tests/test_stocks_headline.py`, including hand-calculated figures, the overlap-aware error growing with correlation, and the headline agreeing with the placebo tool's own reading of the same replay; 2 new in `tests/test_stocks_placebo.py`). Ruff clean. On the real database the headline ran read-only (`data/stocks.db` unchanged). Not checked: the Ledger page in a browser or on a phone; the `live` source (there are no live suggestions yet, nothing stocks-related is on the Pi).
- **Honest limits.** The replay is the rule on stored history, not live. The interval treats the days as a stationary series with a Newey-West error, which is approximate with about 400 days and holds up to 21 days. A hold length with no sells has nothing to prove there, so the sells test passes it.

Deploy: pull and restart `stocks-dashboard.service`. Nothing to run on the Pi.

## 0.35.2 - 2026-12-06

A placebo run for the stocks champion rule: `tools/stocks_placebo.py`. It answers how many champions the rule crowns, and what following them earns, when no model has any skill. A dev tool and a doc section only: **no behaviour change on the Pi**, and no schema, dependency, script-contract or systemd change. Nothing to deploy or restart.

- **How it works.** It copies `stocks.db` to a scratch file (the original is only read), measures the real models with the real replay, then repeats the replay with each real model swapped for a placebo: that model's own forecasts moved in time, so on each issue day it makes the call the model made `shift` days later (wrapping round). Size, direction mix, run-lengths and bands stay the model's; only the link to what followed is cut. One shift per round for every stock, hold and model, so the models still agree with each other and the stocks still move together. Placebo rows are written by `engine.insert_forecast` and scored by `engine.evaluate`, and `suggest.replay` picks champions, all unchanged. `--rounds` (default 12), `--symbol`, `--source`, `--keep`. Docs: [docs/stocks.md](docs/stocks.md#is-a-champion-luck-the-placebo-run).
- **First result (10 stocks, 50 pairs, 12 rounds, about 15 minutes).** Pairs holding a champion on the last day: real 7, placebo 4.4 on average (1 to 10; 2 of 12 rounds at least as many). Pairs with a champion on some day: real 19, placebo 17.8 (13 to 23). Share of suggestion-days from a champion: real 8.5%, placebo 5.2% (1.9 to 7.3), the one measure where the real models sit outside the placebo range. Following every suggestion, % of the stake per suggestion: real +0.00, +0.00, -0.04, +0.08, +0.22 at 1, 2, 5, 10 and 21 days against placebo -0.00, -0.00, +0.01, -0.02, +0.05 (21 days: -0.10 to +0.36), always-long -0.05, +0.01, +0.19, +0.40, +0.98. Real sells at 21 days: -4.9% each over 84, placebo +0.5%. In short: the number of champions is what luck produces, and following the suggestions earns about what cash does. The rounds share one history, so read the middle as the answer and the range as indicative.
- **Checked.** On the real database the tool's figures for the real models equal the stored replay's (per hold followed and always-long, 167 sells, pairs that had a champion). `data/stocks.db` was not modified. Tests: 182 passed (7 new in `tests/test_stocks_placebo.py`, including an oracle that sees the future: it is crowned on 5 of 5 pairs for real and its shifted copy never holds a champion on the last day).
- **Honest limits.** A placebo keeps the model's own bias, so drift is not mistaken for skill. A shifted ridge forecast was fitted on data that included the day it is now paired with, a leak that should be small for these models but is not measured. A model with under 168 days of forecasts for some stock is refused.

## 0.35.1 - 2026-12-06

Cleanup from the stocks redundancy audit, Batch 1: code and wording that nothing used any more. **No behaviour change**, and no schema, dependency, script-contract or systemd change (the backup timer's description line is comment text). The dashboard needs a restart for the Python changes.

- **5-minute leftovers removed from the dashboard (A1).** `queries.bars_5m`, `queries.is_daily`, `components.hide_gaps` and the Decide page's 5-minute chart are gone. That chart was built on every Decide load from a table nothing has filled since 0.19.0, then never shown (every horizon is daily). `queries.horizons()` now lists the daily horizons only and `horizon_label` is days only; forecasts with another bar size stay in the table but are not offered. The `bars_5m` table and `forecasts.bar_size` stay (they are schema). Five notebooks lost their `q.is_daily` filter. The 5-minute wording on Decide and in `stocks-backup.timer`'s description now says what is true (the history that cannot be re-downloaded is hourly bars older than Yahoo's 730 days).
- **Unused hourly summaries no longer computed (A3).** `features.EXTRA_FEATURES` (gap, intraday return, downside share, range, relative volume), `config.AG_COVARIATES` and its plumbing in `ag.business_days` are removed, and `engine.load_bars` reads only `symbol, ts, close` from `bars_1h` instead of also high, low and volume. `rv`, `late_mom` and `n_bars` are computed exactly as before.
- **One drift definition (B1, A2).** The drift yardstick is now `standing.drift_forecast`, the formula `drift_loader` already used; `models.drift_60`, its twin that only the backtest notebook called, is gone. `momentum_20`, `mean_reversion_20` and `trend_21` (retired from the nightly run in 0.27.0) moved out of `models.py` into the `stocks_backtest` notebook, their only user. They are moved, not deleted: whether to drop that notebook with them (audit decision 4) is still open.
- **Stale promises corrected (A5).** The Suggestions page, `docs/stocks.md` and the `standing.py` docstring said a stock with no model of its own falls back to the pooled winner. It never has: that stock shows naive, a hold, labelled the fallback. The text now says so. A dead `coverage` variable on that page is gone.

Not done, waiting on decisions in the audit (`debug/stocks/redundancy-audit-2026-12-06.md`): the pooled winner and the two meanings of "proven" (C1, B2), the two paths to one suggestion (B3), Vintages' 21-step cost (C2), the explainer notebooks (C3), page overlap (C4), and dropping `statsmodels` and `requests` (A6, a dependency change).

Checked on a scratch copy of the real `stocks.db` (21 stocks, 10 with hourly features), old tree against new: `load_bars` and the AutoGluon series are identical for all 21; the drift yardstick is exactly equal on 6,000 scored forecasts; the Decide and Suggestions bodies (70 combinations of stock, model and hold) differ only in the reworded text and one dropped `None`; the six touched notebooks export headless with identical output (the backtest notebook plus its new cell), and its rules match the old functions at 6,565 stock, day and hold points. Not checked: the pages in a browser or on a phone, and the nightly run on the Pi.

Deploy: pull and restart `stocks-dashboard.service`. Nothing to run on the Pi; the next nightly run just reads less from `bars_1h`.

Tests: 175 passed (one removed with the code it tested: the extra-features test; the rule-function test now checks the baselines and the drift yardstick).

## 0.35.0 - 2026-12-06

Forecast vintages for the stocks dashboard: every night's forecast is now kept as a full path, so a forecast made earlier can be redrawn exactly and set beside a later one. Scope: `debug/stocks/ARCHIVE/stocks-forecast-vintages-scope.md`. **Schema v9** (one new table, applied the first time the forecaster or collector opens the database), no dependency, script-contract or systemd change. The dashboard needs a restart for the new page; the forecaster picks the change up at the next nightly run.

- **`forecast_paths` (migration 9).** One row per model, stock, issue day and step ahead (1 to `PATH_STEPS`, 21): the median and q10 to q90 band, the target date, `model_version`, `trained_at` (the close of the newest day the model was fitted on) and `source`. Append-only: a row is never edited, with one exception: a `live` row replaces a `backfill` row for the same day and step, so a backtest run earlier the same day cannot hide the forecast the nightly run really made. `live` is the newest close of a live run; `backfill` is everything issued after the fact (backtests and catch-up for nights the Pi was off). `forecast.py backtest --rebuild` and `ag-backtest --rebuild` delete a model's `backfill` paths only; `wipe --yes` deletes all of them. Actual prices are not stored: they are joined from `bars_1d` when a page is drawn.
- **Same forecasts, written once.** `engine.write_forecast` is the one place a forecast is stored: it goes to `forecasts` for the five stored horizons (1, 2, 5, 10, 21; scoring, ranking and the ledger are unchanged) and to `forecast_paths` for every step 1 to 21. Both come from the same call, so a stored horizon and its path step are always identical. The ridge models are now asked for all 21 horizons each night (about four times the small numpy fits); `model_params` still keeps only the five stored horizons. `trained_at`: ridge and ensemble use the book's last refit day (the issue day in a live run, which refits every night; up to 20 days earlier in a backtest), the baselines the issue day, `ag_direct` the first date of its walk-forward block.
- **Vintages page** (`/vintages`, between Models and Ledger; Ledger, Status and FAQ move one place along). Pick a stock and model, then one of three views: compare two vintages (default: the latest and the one before; with one stored it draws that one), overlay the last 3 to 14, or one target date over time. The main chart draws the actual close, then each vintage's median path with its band and a diamond at its issue day; the target-date chart plots the predicted price for one day against issue date, with the actual close as a line once it is known. The table scores each vintage on target dates that every vintage shown predicted and that have closed: points scored, average error (a share of the actual, so pence and dollars read alike), bias, share inside the band (aim 80%), band width, the no-change forecast's error on the same points and skill against it. Fewer than 5 points (`VINTAGE_MIN_POINTS`) is greyed "too few" and gets no verdict; two vintages within 5% of each other's error are called a tie. Error by lead time is drawn from each vintage's own closed days. The model box defaults to Winner (auto): the stock's assigned model that has stored vintages (the hold nearest 2 days first), else the real model with the newest vintages, and a line above the page says which and why. The scoring maths is in `dashboard/vintages.py` (pure functions); the queries are `queries.vintage_*`. An info box under the choices explains each one, and the boxes the chosen view does not use are greyed out; the vintage names are shortened to "2026-12-03 (trained 11-16)" so they fit. Docs: new [docs/vintages.md](docs/vintages.md), plus the README index, `docs/stocks.md` (schema v9, the table, the page), `docs/ideas.md` (S31 to S34) and the Docs tab order.
- **Honest limits.** A new vintage can only be scored on days after its issue day that have since closed, so latest against yesterday shows "nothing can be scored yet" for a few days; that is the point, not a fault. Prices only: no suggestions per vintage. Not built (the scope's optional parts): running the previous model version on the new day's data to split retrain from extra data, alerts on sharp shifts, a retention policy.
- **Storage.** About 211 bytes a row (measured on a copy): the full watchlist with six models is about 2,650 rows, roughly 560 KB a night or 140 MB a year, kept for good as the scope asks. The weekly backup copies the whole file, so it grows with it. Retention is an open question in the scope; `PATH_STEPS` is the lever until it is decided.

Checked on a copy of the real database (a backtest for AAPL and SHEL.L: 12,495 path rows; a 3-day AutoGluon backtest: 63 rows with `trained_at` and the version's fit date agreeing): every ridge, ensemble and baseline path step at a stored horizon matches its `forecasts` row except the newest day, which the live nightly run had already written with a fresh fit (the rebuilt path correctly says it was fitted 18 days earlier). `ag_direct` differs on its three backtested days for the same kind of reason: its `forecasts` rows came from an earlier fit. The page callbacks ran on that copy for all three views. Not checked: the page in a browser or on a phone, the nightly run on the Pi, and the AutoGluon live (`ag-run`) path (only its backtest).

Deploy: pull, restart the dashboard (`stocks-dashboard.service`); the schema upgrades itself on the next forecast run. Vintages start accumulating from that night. To fill in history (as `backfill`) run `forecast.py backtest --symbol ...` and `ag-backtest`, which only add paths where none exist.

Tests: 176 passed (13 new in `tests/test_stocks_vintages.py`).

## 0.34.0 - 2026-12-06

Interface review fixes for the web UI and the stocks dashboard (the findings are in `debug/stocks/ARCHIVE/2026-12-06-interface-review.md`: 7 HIGH, 8 MEDIUM). No schema, dependency, script-contract or systemd change. The web UI page is read from disk on every request, so reload it; the stocks dashboard needs a restart for the Python changes.

Web UI (`scripts/web/static/index.html`):

- **Reboot asks first.** Run on `restart_pi` with mode `reboot` now shows "Reboot the Pi? It will be offline for about a minute." and does nothing on Cancel. It is a check in the page, so the script contract is unchanged; a per-parameter confirmation for any script would be a contract change and is not done.
- **Dark mode buttons are readable.** The dark blue was 3.68:1 under white text on every Run button and the active tab and segment. It is now `#2563eb` (5.2:1); links and ghost buttons use a separate lighter token (`--link`), Stop is `#dc2626` (4.8:1) and the error box a fixed `#b91c1c` (6.5:1; it had borrowed the light red text colour, 2.8:1). The colour tokens and what each is for are listed at the top of the style block.
- **Inputs, selects and the off switch have a visible edge** (3.4 to 3.9:1, was about 1.2:1) through a new `--ctl` token; `--line` stays for dividers.
- **Reduced motion is respected.** The arrow and switch transitions only run under `prefers-reduced-motion: no-preference`, and the two smooth scrolls (the error box and the links between docs) are instant.
- **Recent runs rows are buttons:** Tab reaches them, Enter or Space opens and closes the output, `aria-expanded` says which, and each is 44px tall. The list no longer wraps "ok 7d ago" onto two lines on a phone.
- **Nothing is rebuilt on every poll any more.** Recent runs, the Pi health card and its two button rows update in place, so keyboard focus stays on the button just pressed and an open output keeps its scroll. The script cards had the same fault: they were re-appended on every poll (every 1.5 to 5 seconds), which took the focus out of a parameter field you were typing in.
- **Selected state is in the markup:** `aria-current` on the active tab, `aria-pressed` on the Pi health metric and range buttons. The range highlight moves at once instead of after the reply, and an older reply can no longer overwrite a newer pick.
- **The error box is an alert** (`role="alert"`) and no longer hides itself after 9 seconds; it stays until the next Run or Stop clears it.
- **The Pi health chart is legible on a phone.** It is drawn as wide as its card, so the axis text is 12px (it was about 6px at 390px), and it is redrawn when the width changes. Its label now says what it shows: "CPU temp, 24h. CPU temperature (C): low 41, high 52, latest 45".

Stocks dashboard:

- **Alerts pass contrast.** Flatly puts white text on pale fills (2.2 to 3.8:1 in every verdict state). Secondary, success and danger now use darker fills under white text (5.2 to 5.6:1) and warning and info use dark text (7.0 and 4.9:1); links inside an alert follow the text colour.
- **The focus ring is visible on the nav links and the Dark mode switch.** Bootstrap's faint tinted shadow (1.05:1 on the dark navbar) is replaced by the browser's own ring.
- **The active nav link in dark mode is 5.1:1** (was 3.8:1); the comment in `style.css` that claimed 4.5:1 is corrected.
- **The page language is set** (`<html lang="en">`, WCAG 3.1.1). A test checks the replace still matches after a Dash upgrade.
- **Callouts no longer announce as errors.** `dbc.Alert` always sets `role="alert"` and has no `role` option, so the verdict card was read out as an error on every control change and a changed result was never announced. Callouts are now plain `div.alert` (`components.note`), and Decide and Models have a hidden `role="status"` line that gives the verdict ("AAPL: No trade. ...") or the winner when the result changes. `decide.body` and `models.body` now return the page and that sentence. The "database not found" notice stays an alert; it is an error.
- **Chart date labels no longer run into the legend at phone width.** The 8 rotated labels now are 4 level ones (`components.style`). The Decide trend chart chooses four evenly spaced dates and labels them short ("08 Sep"), because the full ISO dates touched at 390px and overlapped at 320px.

Checked in headless Chrome on the real pages: the web UI at 390 and 320px, light and dark, all five tabs; the dashboard's 7 pages at 390, 320 and 1280px in both themes. No text under 4.5:1 (3:1 for large text), no horizontal overflow at 320px, a Tab walk, Enter and Space on the new buttons, focus kept across polls, and reduced-motion emulation. The contrast check was first shown to flag known-bad pairings (the old success alert, the old dark `--btn`). The Pi health chart was checked with 288 made-up samples because the laptop has none. Not checked: the real chart on the Pi, a real phone, a screen reader, and `/better-interface` itself has not been re-run.

Not done: the LOW findings parked in the review (text under 12px, `...` typed as three dots, tabular numbers on the web UI tiles, 20px `summary` rows on the dashboard, a loading cue on Suggestions) and the "Writing" domain of the review.

Tests: 163 passed (two edited: the Models page test now unpacks the page and status line, and the app import test checks the language attribute).

## 0.33.0 - 2026-12-06

Code-quality pass over `scripts/`: duplicated code folded into one place each, dead code removed, and one dashboard section that the docs promised but nothing drew. No schema, dependency or systemd change. `scripts/web/` and `scripts/utils/` changed, so the web UI needs a restart after the pull (`restart_pi` mode `web`; `git_pull_update` says so), and the stocks dashboard needs one to show the Models page change.

- **One owner for the data folder and the run timestamp.** `utils/script_db.py` now reads `PI_CONTROL_DATA` itself (the runner and the web engine each had a copy of that block) and holds the run timestamp format (`TIME_FORMAT`, `now_text()`), which the web UI compares as text with each script's `runs` rows and which the Pi health history filters on. `utils/params.py` had a third copy of the data folder that ignored the override, so the form's database list could name the wrong folder; it now asks `script_db`.
- **The Models page shows band quality.** The table of in-band share and pinball skill per model, described in the 0.32.0 notes and in `docs/stocks.md`, was computed on every page load and never drawn. It is now drawn below the skill table.
- **The `stocks_*` task scripts share one helper** (`stocks/task_support.py`): call a command line, capture its output and exit code (argparse exits included), and read back the run it recorded. Five copies of that block are gone. One detail changes: if the recorded run cannot be read from the database, the details no longer carry a "(could not read the run summary: ...)" note; it is logged instead.
- **Collector `cli.py`:** `fetch` and `backfill` share one daily-bar pipeline (`_store_daily`), `daily_lookback` and `hourly_lookback` share `_lookback`, the `symbols` rows are built once, the prune cutoff uses the shared UTC format, and the `JobLock` and `Locked` wrappers are gone. The log line "fetch: N/M tickers with daily bars" now reads "daily bars for N/M tickers", and backfill logs it too.
- **Dashboard queries:** one `_cumulative` helper replaces three copies of the equity-curve code, the champion window start is worked out once, `to_local` delegates to `collector_base`, and `suggestions()` loses its always-empty `unassigned` key and a reverse ticker lookup. `standing.model_stats` and `standing.has_skill` are public (the dashboard and a notebook were calling the private `_stats` and `_has_skill`).
- **Removed, unreferenced anywhere:** `queries.equity_curves` and `TRADED`, `fetch.rows_5m`, `collector_base.today_in`, `suggest.CODES`, `pulse_monitor.SCRIPT_NAME`.
- **Small fixes:** `prime_hunter` stamped every prime with its own clock call; the Docs tab order named two docs that no longer exist and left out `models` and `ideas`; stale "Google Sheet" comments are gone; the `stocks_long_short` notebook's lambda is a `def`.
- Checked by running every stocks notebook headless on a synthetic database before and after: all 13 produce output of identical size.
- Tests: 163 passed (19 new: the task helper and scripts, the daily-bar pipeline, the data folder override, the Docs tab order, and the Models page band table, which fails on the old page).

## 0.32.0 - 2026-12-05

Stocks: champions are picked on forecasting skill, not on profit. No schema, dependency or systemd change.

- **Ranking by error skill against naive.** Per stock and hold length, a model is ranked on `1 - MAE_model / MAE_naive` over every matured forecast in the 600-day window (naive predicts 0, so its error is `|actual return|`; the numbers come from `forecast_evals`, no new columns). It qualifies only with positive skill and a one-sided Diebold-Mariano p of at most `CHAMPION_SKILL_P` (0.10), with Bartlett-weighted autocovariances up to h-1 lags for overlapping targets.
- **Three yardsticks, not one.** Skill is also measured against a constant-drift forecast (the last 60 sessions' average pace carried forward, `models.drift_60`) so a model cannot look skilled just by leaning long in a rising market, and against `seasonal_naive`. A model needs a real lead (p at most 0.10) over naive and drift and positive skill over seasonal_naive; it is ranked on the smallest of its three skills. A yardstick with nothing to compare (too few bars, no seasonal forecast on the same days) is not held against it.
- **Wider window, longer backtest.** `CHAMPION_STOCK_WINDOW_DAYS` is 600 (was 250) and `forecast.py backtest` defaults to `--holdout-days 400` (was 120; AutoGluon stays 60), so a champion is judged on about 400 trading days. Over 400 days on 10 stocks the ridge models showed no reliable skill at any hold (median skill below naive; significant pairs no more than chance), which the 120-day backtest had hidden. The replay and `--window-days` default follow.
- **The band was 1.7 times too narrow; fixed.** Realized variance summed squared hourly returns inside the day only, which on the 10 test stocks is about 35% of the variance of the daily close-to-close return (64% of it comes from the overnight gap and first hour). `features.daily_features` now adds the squared return from the previous day's last hourly close to the day's first, so the q10 to q90 band holds 78 to 84% of outcomes (was 49 to 64%; aim 80%). The first hourly day of a stock now has no rv (no previous close). Ridge model versions are `ridge-stock-2` and `ridge-pooled-2`; every non-AutoGluon forecast was rebuilt.
- **`ag_direct` fixed.** It forecast price levels, so it pulled every forecast toward the context window's average (a 21-day median 8% below a stock that rose 11%; 1 to 23% of outcomes inside its band). It now models daily changes (`differences=[1]`; model version has `-diff-`) and uses the shared volatility band around its median (in the band 73 to 86% on a 2-stock test). AutoGluon's own quantiles are no longer used.
- **ag_direct never used the hourly features (docs corrected).** AutoGluon's `DirectTabular` drops past covariates (a TODO in its source), so the realized-volatility and late-momentum "covariates" added in 0.31.0 changed nothing: runs with 2 and with 7 hourly covariates gave identical forecasts and scores. `AG_COVARIATES` is empty. It forecasts only on days that have hourly features and from the same history, but from prices. `features.daily_features` gained `gap_ret`, `day_ret`, `down_share`, `range` and `vol_rel` (tested) for models that can use them.
- **Richer hourly features tried in the ridge models, rejected.** Five more daily inputs (overnight gap, intraday return, downside share of variance, hourly range, relative volume; 12 inputs in all, `ridge-*-3`) were rebuilt over the same 10 stocks and 400 days. `ridge_stock` got worse at every hold (median skill vs naive at 1 day -1.6% to -2.1%, at 21 days -8.0% to -10.0%) and `ridge_pooled` was level or lower, so the ridge models stay on 7 inputs (`ridge-*-2`). The five features stay in `features.daily_features` (causal, tested) but nothing reads them.
- **Band quality.** The Models page gets a table per hold length: share of outcomes inside the q10 to q90 band (aim 80%) and pinball skill against naive's band, per model (`standing.band_scores`). On the real data (10 stocks, 400 days) the shared volatility band now holds 74 to 84% of outcomes for the ridge models and 80 to 84% for `ag_direct`; before the fix above it held 49 to 64%.
- **Profit is now a gate, not the ranking:** 30+ scored trades, a positive average after costs, ahead of always-long and naive. The 20% stickiness now applies to skill.
- **No skill means no champion:** the suggestion is naive's hold with the reason "No model has shown forecasting skill". The old "relaxed pool" is gone (docs mentioned it; the code no longer had it).
- Suggestion reasons store `champion_skill_pct` and `champion_skill_p`; the replay uses the same rule. The Ranking notebook and Models page show skill and p.
- Not changed: the pooled winner on the Models page still ranks on profit. Expect far fewer champions than before until the replay is rerun (`forecast.py replay`).
- Result on 10 stocks over 400 days: the ridge models are at or below naive on error at every hold; `ag_direct` is the only model with a median skill above 0 (+0.0% at 1 day to +1.1% at 21 days), too small to call proven; the per-stock champions are mostly chance. The ledger is the real test.
- Tests: 144 passed.

## 0.31.1 - 2026-12-05

Stocks dashboard fixes from first look at 0.31.0. No schema, dependency or systemd change.

- **No more "100 trades over 60 days" gate on a stock's page.** Decide, What if and Suggestions now use the stock's own assigned model (30+ trades over 250 days), else naive with a plain note ("No model beat naive after costs on this stock..."). The pooled winner (100 trades, 60 days) only remains on the Models page.
- **Suggestions page:** an empty hold length now says why ("every stock is a hold; a model's expected move has to be bigger than 0.15%") and a closed "Why these are holds" box lists each stock's stored reason. It no longer says "no suggestions meet that confidence level" when the filter is Any.
- **FAQ:** a section at the top describing every model (naive, seasonal_naive, ridge_stock, ridge_pooled, ensemble, ag_direct).
- **Decide:** the reason is no longer a separate list. Each recent forecast that was a suggestion has a closed "Why buy / sell / hold" detail (for a hold, what buying would have made). With Winner selected the list is each day's suggested forecast with its model, so champion changes show.
- `docs/models.md`: `ag_direct` reads the hourly covariates (it said daily closes only).
- Tests: every dashboard page imports, and the Suggestions and FAQ pages render on a synthetic database (138 passed).

## 0.31.0 - 2026-12-05

Stocks: honest suggestions with stored reasons, hourly data for every model. **Schema v8** (new `suggestions` table; update every checkout before it reads `stocks.db`, older code rejects it). No dependency or systemd change.

- **Walk-forward replay (`forecast.py replay [--symbol X] [--window-days N]`):** for every past issue day, the champion as it would have been that day, using only forecasts whose target had already arrived (the maturity lag) and the same rules as the live assignment (window, 30-trade minimum, 20% stickiness). The day's suggestion and its reason are stored with source `replay`; rows are regenerated each time. It prints how many days had a champion and the first champion day per stock. The backtest holdout (`--holdout-days`, default 120) is the setting for how far back it reaches.
- **Stored suggestions (`suggestions`):** one row per stock, hold length, day and source (`live` from the nightly run, never changed; `replay`), with the action (buy, sell, hold), the model, a reason code (`champion`, `naive_fallback`, `champion_abstained`), the structured reason as JSON and a one-sentence reason. The nightly `run` writes the live suggestion after re-assigning models.
- **Naive fallback:** the "least bad model" tier is removed. A model is champion only if it has enough trades, a positive average after costs, and leads always-long and naive. Otherwise the suggestion is naive (a hold), labelled "No model beat naive after costs". The Suggestions page and the phone digest say so.
- **Holds:** scored as zero profit; what buying would have made is already recorded (`baseline_long_pnl_gbp`) and now shown beside each hold in the history ("buying would have made..." or "avoided a ... buy").
- **Hourly for every model:** a day without hourly features gets no forecast from any model, so all models cover the same days. `ag_direct` also takes the hourly features as covariates and starts at the first hourly day. Run locally on AAPL and SHEL.L (120-day backtest, 6 fits, about a minute); its Pi time and memory are not yet measured. The existing forecast history was made on all days, so run `forecast.py wipe --yes` and a fresh backtest to make the record consistent (not done).
- **Dashboard:** Decide shows "Suggestion history and reasons" (live rows win over replay rows; replay is marked "replayed"). Status adds "Ridge trained" and "Newest suggestion" per stock and warns when a stock's newest bar is older than the 30-day catch-up limit.
- **Snapshot:** `tools/notebook_snapshot.py` and the `/notebook-snapshot` skill export every stocks notebook to `scripts/marimo/html/<date>/` with an index (a failed notebook is marked FAILED and the exit code is 1; the index shows row counts for the database).
- Checked: `uv run pytest tests` (136 passed, including a replay look-ahead test, the maturity lag, a repeatable replay and the end-to-end command). Not checked: on the Pi, on a phone or in a browser.

## 0.30.1 - 2026-12-05

- **Fixed `scripts/pi_sync.py`:** three string literals had real line breaks inside them (a syntax error), so the file would not import and `pi_sync` could not run. They are `
` escapes again; the three `pi_sync` tests pass and the full suite is green (124).

## 0.30.0 - 2026-12-05

Stocks phone notifications (ntfy; setup is in 0.29.0). **New systemd units: re-run `install_stocks` once** (`pi_sync` action `install_stocks`). No schema or dependency change.

- **Job notifications:** `forecast.py` sends "Forecast run finished" (issued, scored, assignments changed), "AutoGluon model trained" (only when it fitted something), "Backtest finished" / "AutoGluon backtest finished", or "Stocks <job> FAILED" (high priority). Best effort: a failed notification never changes a job's result.
- **Suggestions digest:** `forecast.py notify [--symbol X]` sends, per stock, the assigned (champion) model's latest suggestion for 1, 2, 5, 10 and 21 trading days: Buy or Sell short with the expected move and profit on the GBP stake, or no trade / no champion yet / no forecast. `stocks-notify.timer` sends it Mon-Fri 09:00 UTC.
- **`stocks_notify.py` (Stocks tab):** the same message on demand, for one stock chosen from a dropdown of the watchlist (new `options_from: "watchlist"` source) or all.
- Tests never send notifications (`tests/conftest.py` blanks `NTFY_TOPIC`; an empty environment variable now beats `.env`).

## 0.29.0 - 2026-12-05

Phone notifications through ntfy, first step. **No new dependency, schema or systemd change.**

- **`utils/notify.py`:** `notify(title, message, priority, tags)` posts to ntfy with the standard library and never raises. Reads `NTFY_TOPIC` (and optional `NTFY_SERVER`) from the environment or the gitignored `.env` in the repo root.
- **`notify_test.py` (Pi tab):** waits `delay_seconds` (default 60), then sends a test notification.
- Not yet wired into the stocks jobs. Pi setup: install the ntfy Android app, subscribe to a long random topic, add `NTFY_TOPIC=<topic>` to `.env` on the Pi, restart the web service.

## 0.28.1 - 2026-12-05

Stocks notebooks updated for the hourly bars. **No schema, timer, dependency or code change** outside `scripts/marimo/`; they appear on the Marimo tab without a restart.

- **New `stocks_hourly_features`:** hourly bars per day (and how many days are too short for features), realized volatility against the close-to-close move, the EWMA band against the old 60-day spread, late-session momentum against the next day with a shuffled control, and the stored ridge weights (after a live run).
- **`stocks_backtest`:** `ridge_stock` added to the model dropdown (hourly features, refit every 21 issue days, abstains until 120 days of features); the old rule models stay as simple models to break. Reads the hourly features through `engine.load_bars`.
- **`stocks_predictability`:** the `momentum_20` text says the rule is no longer issued.
- Checked on real Yahoo bars (AAPL and SHEL.L, 1d and 1h, a live run and a 120-day backtest) in a scratch database: the three notebooks export to HTML, and a `ridge_stock` replay on AAPL placed 489 trades at 5 days. Not seen on a phone.

## 0.28.0 - 2026-12-05

Stocks slice C of the hourly-bars plan: reset and polish.

- **`forecast.py wipe --yes`:** deletes every row of `forecasts`, `forecast_evals`, `paper_trades`, `champions` and `champion_history` and prints the counts. Bars are kept. There is **no backup** (the record is being restarted while the models are in development) and it refuses without `--yes`.
- **Status page:** hourly bar count and newest hourly bar per stock, flagged STALE like the daily ones.
- **FAQ:** the Model entry describes the current models.
- **On the Pi, in order:** `collect.py backfill --interval 1h --symbol <all tickers>`, then `forecast.py wipe --yes`, then `forecast.py backtest --symbol <all tickers> --holdout-days 120`, then `forecast.py status`.

## 0.27.0 - 2026-12-05

Stocks slice B of the hourly-bars plan: the forecasters now use hourly bars. **Forecasts stay daily** (horizons 1, 2, 5, 10, 21 trading days, scored on daily closes). History is not wiped yet (slice C); run `backtest --rebuild` for the new models after the hourly backfill.

- **New models:** `ridge_stock` (one fit per stock and horizon) and `ridge_pooled` (one fit across the watchlist), plain numpy ridge (alpha 1.0) on volatility-scaled features from hourly bars (realized volatility, late-session momentum, recent daily returns). `ensemble` is now the mean of the two ridges. They abstain on a day with fewer than 4 hourly bars or with under 120 training days; the baselines still forecast. Live runs refit nightly and write `model_params`; a backtest refits every 21 issue days.
- **Bands:** every model's q10/q90 now uses the EWMA of daily realized variance (decay 0.94) where hourly data exists, else the old 60-day close-to-close std.
- **Retired models (no longer issued):** `drift_60`, `momentum_20`, `mean_reversion_20`, `trend_21`, `ets`, `theta`, `arima`, `ag_recursive` and `ag_ensemble`. AutoGluon stays for one model, `ag_direct` (`AG_MODEL_NAMES`). The four rule functions stay in `models.py` for the marimo backtest notebook. Old rows stay in `forecasts` until the slice C wipe.
- **AutoGluon:** kept (`ag-run`, `ag-backtest`, the `autogluon` extra, `pi_sync install_autogluon`, the nightly `ag-run` step), reduced to the one `ag_direct` model.
- **Unused dependency:** `statsmodels` is no longer imported (ets, theta and arima are gone); it is still in the `stocks` extra until you decide to drop it.
- **Status:** a feature model that stops writing on a day without features shows `abstaining`, not `BEHIND`.
- **Deploy:** no dependency change, no systemd change beyond 0.26.0. Restart the web and dashboard services.

## 0.26.0 - 2026-12-05

Stocks slice A of the hourly-bars plan (`debug/stocks/7-hourly-bars-plan.md`): hourly data is collected. **No model, forecast or scoring change.**

- **Schema v7:** new tables `bars_1h` (UTC bar start, raw prices) and `model_params` (for the later feature models). Existing databases migrate on the next connect; nothing is rewritten.
- **Collector:** `fetch` also downloads hourly bars after the daily ones (best effort: a failure is logged and the run still succeeds). Bars starting in the current hour or later are dropped. `backfill --interval 1h` loads up to 700 days. `fetch --dump` prints hourly bars and bars per local day. The Stocks collect task has a Bar size choice.
- **Checks:** hourly checks (duplicate, bad OHLC, pence vs pounds, zero volume, short day under 4 bars, long day); `check` prints bars per day per stock.
- **Nightly service:** unchanged in 0.28.0 (the `ag-run` step stays for the one AutoGluon model). **On the Pi:** run `backfill --interval 1h` once for the whole watchlist.

## 0.25.0 - 2026-12-05

Removed the GB grid subsystem so the repo is just the task runner plus stocks.

- **Removed:** `scripts/grid/` (collector, Dash dashboard, systemd units, `install_grid.sh`), `scripts/grid_collect.py`, `docs/grid.md`, the Grid tab, `GRID_DASHBOARD_URL`, the `install_grid` action in `pi_sync`, grid timers in `status` and `test_connection`, and `tools/dev.py grid`.
- **Dependencies:** the `grid` extra is gone. Its packages (requests, dash, dash-bootstrap-components, plotly, gunicorn) are unchanged but now live in the `stocks` extra, which the stocks dashboard needs. Sync with `uv sync --locked --extra stocks --extra notebooks`; `git_pull_update` and `pi_sync` do this.
- **On the Pi:** `pi_sync` `status` warns if grid units (`grid-*` in `/etc/systemd/system`) are still installed; run the new `remove_grid` action to stop, disable and delete them. `data/grid.db` and logs are left alone.

## 0.24.3 - 2026-12-05

Stocks dashboard accessibility fixes from an interface review. **No data, schema, timer or dependency change**; the dashboard needs a normal restart only.

- **Contrast:** Flatly's pale status colours failed 4.5:1 as text. Profit and loss figures use Bootstrap's `text-success-emphasis` / `text-danger-emphasis`; badges get darker fills under white text (dark text on the orange warning badge); links use a darker green in light mode (`assets/style.css`). Measured against the Flatly 5.3.6 values, every pair is now 4.5:1 or better.
- **Labels:** every selector and number box on Suggestions, Decide, What if, Models and Ledger is bound to its label (`htmlFor`). Dash 4 dropdowns name themselves from their value only, so `assets/a11y.js` adds the label to each dropdown's `aria-labelledby`.
- **Landmarks:** the page content is in a `<main>` and a "Skip to content" link comes first, so keyboard users can pass the navbar.
- **Medium findings from the same review:** Short is no longer a red badge (red now means loss only); the "Details ›" link on a phone card is a 44px tap target; phone tile text is at least 12px; digits are tabular; the chart "Now" label is `#5f7480` (4.89:1); the Decide and What-if tile values use the emphasis colours; every chart has a text description (visually hidden); the phone "Change choices" button reports `aria-expanded`/`aria-controls`; a table wider than the screen gets a coloured right edge while more lies to the right.
- Checked in headless Chrome against a scratch database: all six pages render with no callback errors, and the label, `main` and `aria-labelledby` markup is as above. Not checked: light-mode rendering on a device, and a real screen reader.

## 0.24.2 - 2026-12-05

Refactor of the stocks dashboard. **No behaviour, schema, timer or dependency change**; the dashboard needs a normal restart only.

- New `dashboard/decision.py`: the pure trade call (`trade_idea`, `verdict`, `wilson`), moved out of `queries.py`, which is now reads only. Pages, the `stocks_suggestion` notebook and tests import it from there.
- Removed `queries.scenarios`, which nothing called.
- Status page uses a public `queries.days_since` instead of reaching into `queries._utc_now` and `queries.datetime`.
- Decide page: the forecast line and q10 to q90 bar shared by the intraday and daily charts is one `_add_forecast` helper.

## 0.24.1 - 2026-12-05

Refactor of the stocks model selection. **No behaviour, schema, timer or dependency change**; the dashboard and nightly run need a normal restart only.

- `forecaster/champions.py` is now `forecaster/standing.py` and also owns the pooled winner rule (`pooled_winner`), the assigned-else-pooled fallback (`pick_model`), the per-stock lookup (`assigned`) and `AUTO_MODEL`. `dashboard/queries.py` keeps only the reads and calls it; `suggestions` no longer carries its own copy of the fallback.
- `tests/test_stocks_champions.py` is now `tests/test_stocks_standing.py`, plus tests for the pooled rule, the fallback order and a database from before the champions table. `GLOSSARY.md` names standing, champion, pooled and assigned.

## 0.24.0 - 2026-12-04

Six more stocks notebooks for reading the dashboard pages. **No schema, timer, dependency or code change** outside `scripts/marimo/`; they appear on the Marimo tab without a restart.

- **Six notebooks** (read only, `data/stocks.db` or `STOCKS_DB`): `stocks_leaderboard` (the Models page: every model per hold with block-bootstrap ranges, and a model-by-stock heat map), `stocks_long_short` (each model's long and short calls split, idea S28), `stocks_what_if` (the What if page: stake replay and worst drop), `stocks_agreement` (how often models agree, whether agreement pays, a majority vote), `stocks_horizons` (1 to 21 day holds side by side, per day held, independent windows), `stocks_price_forecasts` (the Decide page: price with every model's forecast and band).
- `docs/notebooks.md` table updated. `docs/ideas.md` points at the local `debug/stocks/future/` stubs. `scripts/marimo/html/` (static exports per run date) is gitignored.
- Checked: all twelve stocks notebooks run and export to HTML against a scratch database (real Yahoo bars for AAPL and SHEL.L, 120-day backtest, a live run, a 10-day AutoGluon backtest), not `data/stocks.db`. Not yet seen in a browser. With two stocks and 120 days no model's net range excludes zero, so read nothing into the figures.

## 0.23.0 - 2026-11-29

Notebooks, docs and repo hygiene. **No schema, timer or dependency change.** Covers the AutoGluon commit (`8204665`, which had no entry), `forecast.py status` and `docs/models.md`.

- **Fix:** `pi_sync` action `dependencies` named an undefined constant (`SYNC_EXTRAS`) and would have failed on the Pi; it now uses `sync_extras()` and `install_autogluon` adds the extra with a longer timeout. Found by ruff; new test.
- **Four stocks notebooks** on the Marimo tab: `stocks_suggestion` (reading a suggestion), `stocks_ranking` (why a model is assigned), `stocks_ledger` (what the ledger does and does not tell you), `stocks_backtest` (walk-forward, look-ahead, costs, overlap, overfitting). They use the dashboard's own queries; run on a real-Yahoo-data scratch database, not seen in a browser.
- **Docs:** `docs/stocks.md` rewritten (one home per fact, no stale status); `docs/improvements.md` and `docs/script_ideas.md` merged into `docs/ideas.md`; stale Sheet stubs removed from `docs/setup.md` (sections renumbered) and `docs/scripts.md`; links and `.claude/` updated.
- **Repo:** `.gitattributes` now normalises all text to LF (one-off renormalisation commit); marimo session caches untracked and ignored; ruff and black line length 88 -> 120; ruff clean (unused import, ambiguous names); new `tests/test_stocks_cli_queries.py` (`forecast.py` command line, champion, suggestions, verdict, `pi_sync`). pytest 103 passed (AutoGluon test not run).

## 0.22.0 - 2026-11-29

More forecasting models, a paper-trade ledger and one nightly unit. **Schema change (v6)**, **dependency change** and **timer change**. After pulling: `pi_sync` dependencies (adds statsmodels), then `pi_sync` install_stocks (swaps the old fetch and forecast timers for `stocks-nightly`), and restart the stocks dashboard if it is installed. Update every checkout that reads `stocks.db` first: older code refuses a v6 file.

- **Seven new models** beside `naive`, `drift_60` and `momentum_20` (`forecaster/models.py`): `seasonal_naive` (the standard seasonal baseline with a 5-session week), `mean_reversion_20` and `trend_21` (numpy rules), `ets` (damped Holt), `theta` and `arima` (ARIMA(1,0,0) on daily returns), all three from statsmodels, refitted on the last 250 closes at every issue date, and `ensemble`, the mean of the non-baseline models. Each model now answers every horizon in one call, so a statistical model is fitted once per issue date. A model that fails to fit is skipped for that date instead of stopping the run. Run a backtest (no `--rebuild` needed) to give the new models a record: existing rows are kept and only the missing ones are added.
- **Paper-trade ledger** (`paper_trades`, migration v6): every live forecast run records the forecasts it made from the newest close, for every model, with the time and whether it was the stock's assigned model (the suggestion). They are scored like any forecast. Backtests never add to it and `--rebuild` never deletes it. New dashboard page **Ledger**: what following the suggestions has made, the suggestions with their outcome, and every model's live record.
- **Catch-up:** `forecast.py run` now forecasts from every close since its last run (at most `CATCHUP_MAX_DAYS`, 30), not only the newest, so nights the Pi was off are filled in.
- **One nightly unit:** `stocks-nightly.timer` (Mon-Fri 22:15 UK, `Persistent=true`) runs `stocks-nightly.service`, which fetches and then forecasts. A failed fetch stops the forecast. It replaces `stocks-fetch.timer`, `stocks-forecast.timer` and `stocks-forecast.service`, which could fire together after a boot and forecast before the fetch; `install_stocks.sh` removes them. `test_connection` checks the new timer.
- New optional extra **`autogluon`** (`autogluon-timeseries`) in `pyproject.toml`, not installed by `pi_sync` and not used yet (next change).
- Checked: pytest 86 passed (new `tests/test_stocks_models.py` with a no-look-ahead test for every model, and `tests/test_stocks_ledger.py`); real Yahoo bars for AAPL and SHEL.L in a scratch database: the v6 migration, a 60-day backtest of all ten models (18 s on the laptop) and a live run that recorded 100 ledger rows (10 of them suggestions). Not checked: the dashboard in a browser, the units on the Pi.

## 0.21.0 - 2026-11-29

Dashboard in pounds, honest evidence, a fuller Status page. **Schema change (v5)**: every checkout that reads `stocks.db` must be on 0.21.x before the file is opened by 0.21 code, because older code refuses a newer schema. After pulling, run `pi_sync` dependencies is not needed (no dependency change); restart the stocks dashboard service if it is installed. No timer change.

- **Prices in GBP.** New table `fx_1d` (migration v5, append-only) holds daily GBP exchange rates (`GBPUSD=X`, `GBPEUR=X`, `GBPCAD=X` from Yahoo through yfinance, no new dependency). `fetch` and `backfill` update it, best effort (a failure logs a warning and never fails the run). Suggestions and Decide show entry, median and band prices in pounds with the local price in brackets, for example `£163.74 (195.64 EUR)` or `£36.43 (3,643.00 pence)`, converted at the rate on the day the forecast was issued. Pence need no rate. With no rate stored the local price is shown alone. Profit, cost and What-if were already in pounds. The forecast and its scoring are still in the local currency, so a pound investor in a dollar stock also carries the exchange-rate move; the page does not model that.
- **Stake default is £10** (`STAKE_GBP`) on Suggestions, Decide and What if (the boxes defaulted to £100). Idea 10.
- **Evidence on Suggestions** is now the assigned model's record on that stock over the 120-day assignment window, with the trade count in the badge (for example "unproven (38 trades)") and a line saying how many stocks have an assigned model; it needs 30 scored trades (`CHAMPION_STOCK_MIN_SAMPLE`) to read "backed", the same bar the assignment used. Before, it used the pooled all-history record, a different number from the one that chose the model. Ideas 6 and 37.
- **Status page** shows when the last fetch, forecast run and backtest ran, and each stock's newest bar and newest forecast with their age and a STALE mark past `STALE_BAR_DAYS`. Idea 38.
- Ideas 6, 10, 37, 38 and 41 in `debug/stocks/4-stocks-future-ideas.md` are done.
- Checked on real data (scratch database, not `data/stocks.db`): real Yahoo bars and rates for AAPL, SHEL.L, SAP and CSU (GBPUSD 1.30 to 1.38, GBPEUR 1.13 to 1.20, GBPCAD 1.81 to 1.90), a 120-day backtest, then the Suggestions, Decide and Status pages rendered from it (SHEL 3,643 pence shows as £36.43, SAP 195.64 EUR as £163.74, CSU 3,070 CAD as £1,644.46). pytest 67 passed (6 new in `tests/test_stocks_gbp.py`), ruff clean on the changed files. Not checked: in a browser, on a phone, or on the Pi.

## 0.20.3 - 2026-11-29

Data-check fix found by running it on real Yahoo bars for the whole 21-ticker watchlist (scratch database, not `data/stocks.db`). **No schema, timer or dependency change.**

- The 0.20.2 rule flagged every 20%+ day as a serious "jump", which on real data is almost entirely earnings (NFLX -35% on 2022-04-20 and -22% on 2022-01-21, DUOL's results days, CRM, INTU: 11 flags in all), so `check` failed on healthy data. Now a big move is **serious (`split`) only when its ratio is within 1.5% of a common split (1.5, 2, 3, 4, 5, 8, 10, 20 : 1)**; anything else is a minor `big_move` note. Pence-vs-pounds, restated, bad-OHLC are unchanged.
- Real-data result: all 21 tickers pass, with no split, pence/pounds, bad-price or restated problems; 11 minor big-move notes (NFLX 2, CRM 1, DUOL 7, INTU 1). New thresholds `CHECK_SPLIT_FACTORS` and `CHECK_SPLIT_TOLERANCE` in `collector/config.py`.
- Checked: pytest (61 passed), ruff on the changed files, `check` against live Yahoo bars for all 21 tickers.

## 0.20.2 - 2026-11-29

Data checks on the stocks bars. **No schema, timer or dependency change**; nothing to install after pulling.

- **`stocks_collect` job `check`** (and `collect.py check`): a read-only audit of the stored daily bars for jumps over 20% (possible split), a ~100x move (pence vs pounds), bad prices, zero-volume days and gaps over 7 days. It fails on a serious issue and lists up to 10 lines, serious first. Run it for each new ticker after its backfill.
- **Fetch and backfill now check what they download**, including a comparison with the stored close for the days re-downloaded: a change over 0.5% means Yahoo restated history (a split), which would otherwise leave old and new bars on different bases. Problems are printed (and shown in the `stocks_collect` and `stocks_update` details) and logged. The bars are still written (warn, not block).
- Thresholds are `CHECK_JUMP_PCT`, `CHECK_RESTATED_PCT` and `CHECK_GAP_DAYS` in `collector/config.py`. New module `collector/checks.py`.
- Idea 29 in `debug/stocks/4-stocks-future-ideas.md` is done. Checked: pytest (59 passed, 10 new in `tests/test_stocks_checks.py`), ruff on the changed files. Not checked: against real Yahoo data or the real `stocks.db` (run **check** on AAPL, MSFT and SHEL.L from the Stocks tab).

## 0.20.1 - 2026-11-29

Forecast-run safety and a one-tap update. **No schema, timer or dependency change**; after pulling there is nothing to install or restart (the new task appears on the Stocks tab).

- **Stale-bar guard** (`forecast.py run`, the nightly timer and `stocks_forecast` run): a ticker whose newest daily bar is more than 5 calendar days old (`STALE_BAR_DAYS`) is no longer forecast; it is named in the output. If every ticker is stale the run fails. Older forecasts still get scored. Backtests are unaffected.
- **Backup before a rebuild**: `--rebuild` (and "Replace old rows = yes") copies `stocks.db` to `data/backups/pre-rebuild-<stamp>.db` first (newest 3 kept) and aborts without deleting if the copy fails. The weekly backup job now shares the same helper (`db.backup`) and is unchanged in behaviour.
- **`stocks_update` task** (Stocks tab): fetch then forecast run for the tickers you list, in the right order; a failed fetch stops before the forecast.
- Ideas 21, 22 and 23 in `debug/stocks/4-stocks-future-ideas.md` are done. Checked: pytest (49 passed, 9 new in `tests/test_stocks_safety.py`), ruff on the changed files. Not checked: a real `stocks_update` run (needs the network and the Pi).

## 0.20.0 - 2026-11-29

The Google Sheet is gone, and `test_connection` is now a Pi health check. **Dependencies change** (`gspread`, `oauth2client` removed; `uv.lock` updated, 12 packages fewer): after pulling, run `pi_sync` dependencies, then restart `remote-worker-web.service` (the `restart_pi` script, web). An older `pulse-sample.timer` that still passes `--no-sheet` keeps working (the flag is ignored); nothing needs re-installing.

- **Removed:** `scripts/utils/control_panel.py` (`ControlPanel`, `ScriptStatus`), the web engine's best-effort Sheet mirror and the `PI_CONTROL_SHEET_LOG` setting, the `System Health` / Log writes in `pulse_monitor.py`, and `--sheet-log` in `tools/dev.py`. `pulse_monitor.py --sample` now only stores the reading in `data/pulse_monitor.db`.
- **`test_connection` now checks the Pi** (it moved to the Pi tab): CPU temperature, power (under-voltage and throttling), load, memory, free disk, that `data/` and `logs/` can be written, clock sync and the Europe/London timezone, internet reachability, and that `remote-worker-web.service` and `pulse-sample.timer` (plus any installed notebooks, grid or stocks units) are active. Each line is ok, warn or FAIL; any FAIL fails the run. Off the Pi it says the system checks were skipped.
- Docs and the `.claude` guidance no longer describe the Sheet, `ControlPanel` or `credentials.json`; `docs/improvements.md` item 5 is marked done.
- **Not touched** (sudo or Pi-side scripts, ask first): `raspi-helper.sh` and `setup_initial.sh` still mention copying `credentials.json`, and `install_web.sh --stop-sheet-runner` stays for a Pi that still has the retired runner service. `credentials.json` itself, if it exists locally or on the Pi, is no longer used and can be deleted.
- Checked: pytest (40 passed), ruff on the changed files, `test_connection` and `pulse_monitor --sample --no-sheet` run locally on Windows. Not checked: `test_connection` on the Pi (the systemd and throttle checks only run there).

## 0.19.1 - 2026-11-29

A nightly forecaster timer. **Timer change**: after pulling, run `pi_sync` install_stocks (it installs `stocks-forecast.service` and `.timer` and re-installs the others); nothing else to restart.

- **`stocks-forecast.timer`** runs `forecast.py run` Mon-Fri 22:45 UK, 30 minutes after the fetch, through the new `stocks-forecast.service` (oneshot, same sandbox as the collector). It issues the day's forecasts, scores what has matured and re-assigns each stock's model, so the dashboard stays current without opening the control panel. Persistent, so a night the Pi was off is caught up; the forecaster never issues the same forecast twice, so an extra run is harmless.
- **`forecast.py run` without `--symbol`** now covers the whole watchlist (stocks without enough daily history are skipped and listed). `backtest` still needs `--symbol`.
- `install_stocks.sh` installs and removes the new units; the `OnCalendar` check covers the new timer.
- Checked: `bash -n` on the install script, `forecast.py run` over the whole watchlist locally (issued 0, 6 assignments kept, 18 stocks skipped for too little history), pytest. Not checked: the units on a real systemd (`systemd-analyze` and the install run only on the Pi).

## 0.19.0 - 2026-11-29

Daily prices only, and one assigned model per stock. **Schema v4** and a **timer change**: after pulling, run `pi_sync` (dependencies is not needed; install_stocks re-installs the changed fetch timer), and update every checkout of the repo that reads `stocks.db` (older code refuses a v4 file with "schema v4, code only knows v3").

- **Daily-only collector.** `collect.py fetch` no longer downloads 5-minute bars (`BAR_INTERVAL` and `FETCH_LOOKBACK_DAYS` removed, `fetch.rows_5m` is now unused). `stocks-fetch.timer` runs once a night, Mon-Fri 22:15 UK, instead of 17:15 and 22:15; each run asks for every daily bar missing since the newest stored, so a missed night heals itself. The Status page counts daily bars, and Decide's no-forecast view shows the daily trend instead of the 5-minute chart. Existing `bars_5m` rows are left alone.
- **One model per stock and hold length.** New tables `champions` and `champion_history` (migration 4, additive). `forecast.py` re-ranks after every run (`forecaster/champions.py`): per stock, a real model needs 30 scored trades in 120 days, a positive average after costs and a lead over always-long and naive; the sitting model keeps the title unless beaten by 20%; nobody qualifying clears it. Suggestions use each stock's own model, falling back to the pooled winner, and list stocks with neither. Decide and What if use it for Winner (auto). The Models page has an "Assigned model per stock" table. Constants: `CHAMPION_STOCK_WINDOW_DAYS`, `CHAMPION_STOCK_MIN_SAMPLE`.
- **No model retention** needed: the baselines hold no fitted state. Noted in `docs/stocks.md` for when a trained model arrives.
- `tests/test_stocks_champions.py` (5 tests): assignment, qualification rules, stickiness, vacating, window.
- Checked: pytest (40 passed); ran the migration and `forecast.py run` on the local real database (6 assignments for AAPL, MSFT, SHEL.L); called every dashboard page's callback on it without error. Not checked: in a browser, or on the Pi (nothing installed or run there). The assignments come from a 120-day backtest, so treat them as candidates.

## 0.18.3 - 2026-11-29

Demo data removed; the dashboards use real data only. Nothing to install or restart on the Pi (these are laptop-side files).

- **Removed** `scripts/stocks/seed_demo.py` and `scripts/grid/seed_demo.py`, the "DEMO DATA" banner on the stocks dashboard, and `--demo` / `--reseed` from `tools/dev.py`. `python tools/dev.py stocks|grid` always reads the real database (and says so when it is missing). Empty-state messages now point at `stocks_forecast` / the collector instead of `--demo`.
- The "An experiment, not financial advice..." footer on the stocks dashboard and the "Not financial advice" line in `stocks_predictability` are removed (known).
- Docs updated (`docs/stocks.md`, `docs/grid.md`, `docs/notebooks.md`, repository structure).
- Real data for the stocks subset (AAPL, MSFT, SHEL.L): about six years of daily bars were already in the local `data/stocks.db`; this refreshed them to the latest close (`collect.py fetch`) and `forecast.py run` found nothing new to issue. The dashboard imports and lists the three stocks with all five hold lengths.
- Checked: pytest (35 passed). Not checked: the dashboard in a browser. The Pi still has no stocks data (nothing was installed or run there).

## 0.18.2 - 2026-11-29

The two stocks notebooks now say what they mean. Nothing to install or restart: pull, and reload the Marimo tab.

- **Bottom line first.** `stocks_predictability` shows a plain-words verdict above the charts (no signal found, or which hold lengths to check and whether moves continue or reverse) with a "What to do" line. `stocks_sample_size` leads each part with one (months needed for a 20 bps edge; which models are clear of zero).
- **Hideable description.** An "About this page" box, closed by default, explains the question, how to read the charts, what you can decide, and that the widgets are live (app mode: interactive, code hidden, nothing written).
- **Phone layout.** Controls wrap onto new lines instead of running off the edge (the cut-off "Scatter horizon"), chart titles moved into the text so the chart toolbar no longer sits on top of them, and the autocorrelation axis now always shows the dashed noise band.
- Card titles and descriptions are unchanged (they still come from the first markdown cell). `pulse` is untouched.
- Checked: pytest (35 passed); both notebooks run end to end (`marimo export html`) on the demo stocks database and with no database. Not checked: on a phone or with real stocks data.

## 0.18.1 - 2026-11-29

Phone fixes from using the control panel and stocks dashboard on a phone. Restart `remote-worker-web.service` (the `restart_pi` script, web) and `stocks-dashboard.service` after pulling.

- **No more "Run it?" dialog.** The Run button now just runs. The `CONFIRM` script setting, the page's confirm box and the server's refusal without confirmation are removed, and `git_pull_update`, `pi_sync` and `restart_pi` no longer set it. Old pages that still send `confirm` are fine (the field is ignored).
- **Suggestions only use the winning model.** The model dropdown is gone from Suggestions (it let you pick a model with a negative track record and showed a red warning). Decide and Models still let you compare models. A `model=` in a Suggestions link is ignored.
- **Dropdown lists are tighter.** A phone rule (`.ctl input`, 44 px minimum) also hit the hidden inputs inside each dropdown option, so every row was about 60 px tall. Rows are now compact.
- **Phone menu** opens below the brand as a wrapped row of pill links instead of a tall column.
- Checked: pytest (35 passed), both apps import, no script reports a confirm any more. Not checked: the dropdown and menu CSS in a real browser or on a phone (Dash 4.5 option classes were read from the bundle, not seen rendered).

## 0.18.0 - 2026-11-28

Two exploration notebooks for the stocks forecasting work. Nothing to install or restart: pull, and the Marimo tab shows two new cards (they need the `stocks` extra for numpy, which the Pi already has).

- **`stocks_predictability`**: is there any signal in daily closes to forecast? Autocorrelation with a white-noise band, variance ratios and "does the last h days predict the next h" (the bet `momentum_20` makes), each against a shuffled-returns control, with the momentum hit rate next to always-long's.
- **`stocks_sample_size`**: how long until we can tell? Part 1 needs no forecasts: months of data needed to see a given net edge per hold length, from volatility and the number of roughly independent stocks. Part 2 puts block-bootstrap intervals on each model's scored net gain per trade (and always-long), so overlapping forecasts are not counted as independent.
- **`scripts/stocks/explore.py`**: the maths behind both (numpy, no writes). `tests/test_stocks_explore.py` adds 7 tests.
- Read only: both open `data/stocks.db` with `mode=ro`, and say so when it is missing or empty.
- Checked: `uv run pytest tests` (35 passed), ruff, and both notebooks run end to end (`marimo export html`) against a synthetic demo database, plus the empty state with no database. Not checked: on real stocks data (the Pi has none yet), in a browser or on a phone.

## 0.17.0 - 2026-11-28

A Docs tab in the control panel. Restart `remote-worker-web.service` after pulling; nothing else to install.

- **Docs tab** (after Marimo): the README and every `docs/*.md` as a collapsed card, in reading order. Opening one loads it and shows each `##` section as its own collapsible block, so long pages are usable on a phone. Links between docs open the target card. Tables scroll sideways, code blocks scroll.
- **`scripts/web/docs.py`** and `GET /api/docs`, `GET /api/docs/{name}`: read only, offers only `README.md` and top-level `docs/*.md` by a fixed name pattern (no paths), and never `docs/notes.md`. The markdown is rendered in the page by a small built-in renderer (no new dependency) that HTML-escapes everything first and only turns `http(s)` links into links.
- **Marimo cards** now show a description read from the notebook (its docstring, or the first markdown cell, without running it; the `# Title` there becomes the card title, so Pulse reads "Pi health"). The "Show here" inline view is removed: Open takes you to the notebook full screen, which works better on a phone.
- **Notebooks now live in `scripts/marimo/`** (was `notebooks/`, which was only in 0.16.0): drop a `.py` there and it gets a card. `scripts/marimo/pulse.py` moved with it; the server, installer and docs follow the new path. Nothing on the Pi has to change except pulling.
- `tests/test_docs.py` adds 3 tests and `tests/test_notebooks.py` 2 more.
- Checked: `uv run pytest tests`, ruff, the page script parses, every doc renders through the page's renderer with no stray tags, and a script tag or `javascript:` link in a doc is neutralised. Not checked in a browser or on a phone.

## 0.16.0 - 2026-11-28

A Marimo tab in the control panel ([docs/notebooks.md](docs/notebooks.md)). Restart `remote-worker-web.service` after pulling, then run `git_pull_update` (or `pi_sync` action `dependencies`) and `pi_sync` action `install_notebooks` (or `bash scripts/web/deploy/install_notebooks.sh` over SSH).

- **New optional extra `notebooks`** (`marimo`, `plotly`). `git_pull_update` and `pi_sync` now sync it too (`SYNC_EXTRAS`), because a plain sync would strip it again; `raspi-helper.sh` likewise. `setup_initial.sh` is unchanged and does not install it.
- **`notebooks/`** holds read-only marimo apps. One **Marimo** tab on the page (after General, Pi, Grid, Stocks) shows whether the notebook server is running and whether it starts at boot, then one card per notebook with an Open link (full screen) and a Show here button (inline iframe), so more notebooks only add cards. First notebook: `pulse.py`, charts of the Pi health samples (CPU temperature, load, memory, disk) with a range selector, read-only from `data/pulse_monitor.db`.
- **`pi_sync` has a new action `install_notebooks`** (runs `install_notebooks.sh`), so the service is installed from the page.
- **`scripts/web/notebooks.py`** lists the notebooks and the server status (`GET /api/notebooks`: running, enabled at boot) and is the notebook server (one process, `/nb/<name>/`, localhost:2718).
- **New unit `scripts/web/deploy/notebooks.service`** (sandboxed, 400 MB cap) and `install_notebooks.sh`, which publishes it with `tailscale serve --https=2718` like the dashboards. The server is separate from the web UI, so a heavy notebook cannot stop the Run page. Not installed on the Pi yet.
- `tools/dev.py notebooks` runs the notebook server locally. `tests/test_notebooks.py` adds 7 tests.
- Checked: `uv run pytest tests` (22 passed), ruff on the changed files, the page script parses, the server serves `/nb/pulse/` in app mode (no editing) and refuses odd paths, the notebook's cells run against a synthetic database and show the empty state when it is missing. Not checked: the page in a browser or on a phone, the Pi, `tailscale serve`, memory use on the Pi.

## 0.15.0 - 2026-11-28

Web UI tidy-up from `debug/ui/notes.md`. Restart the web service after pulling.

- **DB Report's script name is a dropdown** of the databases in `data/` (blank lists all). `choice` parameters accept `options_from: "databases"` as a live list (`utils/params.py`); the form and the validation both read it. Optional choice fields get a "(none / all)" entry.
- Script descriptions are collapsed under "About" on each card. Order: Test Connection, Git Pull, Pi Sync, Restart Pi.
- Test Connection's text now calls the Sheet mirror deprecated. Removing the mirror is a separate change.
- Recent runs: tapping a row shows that run's output under it.
- Stocks dashboard: dark mode is the default, the phone summary boxes are smaller, and the Model and Hold-for boxes say "No forecasts yet" instead of looking blank.
- Checked: `uv run pytest` (15 passed), the new option list and validation, the empty-forecast dropdowns. Not checked on a phone or the Pi.

## 0.14.0 - 2026-11-28

Clean-up from the 2026-11-28 repo review (`debug/repo-review/findings-2026-11-28.md`). No new features; restart `remote-worker-web.service` after pulling (`restart_pi`, mode `web`) and run `uv sync --locked --extra grid --extra stocks`.

- **The Sheet runner is retired and deleted.** `scripts/runner.py` and `setup_systemd.sh` are gone, and `ControlPanel` keeps only what the web UI still uses: login, the `Log` tab (`log_execution`) and `_get_or_create_sheet` for the `System Health` tab. The `Config` tab is no longer read or created. `ScriptStatus` is now just `SUCCESS` and `FAILED`. The old `remote-worker.service` may still be installed on the Pi: `install_web.sh --stop-sheet-runner` stops it, and removing it is a separate step (see `docs/improvements.md`). `restart_pi` modes are now `web` (default) and `reboot`; `service` is gone. `git_pull_update` only reports "restart needed" for `scripts/web/`, `scripts/utils/` and `pulse_monitor.py`.
- The "read `Parameter-N` from the Sheet" branches are removed from `prime_hunter`, `db_report`, `restart_pi` and `pulse_monitor`; `test_connection` now has a real `main()` and the `test_sheet_connection` special case is gone. `utils/list_sheets.py` is deleted.
- **`pulse_monitor.py` is a thin sampler.** The readings moved to `utils/health_metrics.py` (also used by `web/health.py`, which no longer imports the whole script). The transient `pulse-monitor` systemd timer code and its `interval` parameter are removed; `pulse-sample.timer` (unchanged) runs `pulse_monitor.py --sample --no-sheet`.
- **Grid and stocks collectors share `utils/collector_base.py`**: the UTC timestamp format and parse/local helpers, SQLite connect, read-only connect, upsert and run recording, `JobLock` and the rotating log. Both products keep their own schemas, config and fetchers; no database or timer changes. The time helpers copied across the dashboards, `summarise.py`, `fetch_gsp.py` and the demo seeders now use it too. `TRANSMISSION_UNITS` moved to `grid/collector/gsp_units.py` (still `config.TRANSMISSION_UNITS`).
- **One list of non-task scripts**: `NOT_TASK_SCRIPTS` in `utils/params.py`, used by the web UI and `run_script.py` (`run_script.py` now also refuses `pulse_monitor`).
- Fix: `stocks/dashboard/pages/decide.py` used an f-string that only parses on Python 3.12 and later, which would stop the stocks dashboard starting on Python 3.10 or 3.11 (the project says `>=3.10`).
- Dependencies: `matplotlib` and the unused `[build-system]` / hatch section are removed (`[tool.uv] package = false`), and `pandas` moves from the core dependencies to the `stocks` extra (`numpy` still arrives through pandas and yfinance). `uv.lock` is regenerated.
- `tools/dev.py` replaces `debug_control.py`, `debug_grid.py` and `debug_stocks.py`: `python tools/dev.py control|grid|stocks [--demo|--reseed|--sheet-log]`.
- `tests/` adds an offline pytest suite (15 tests: parameter parsing, script discovery, health thresholds, the shared collector code). Run with `uv run pytest`.
- Small clean-ups: unused imports and variables removed, the collect scripts log a failed run-summary lookup instead of ignoring it, `setup_initial.sh` says "Step N/4", installs the extras and prints the right `scp` hint, `raspi-helper.sh` points at `remote-worker-web.service`, the web service file no longer says "DRAFT".
- Docs rewritten for the web UI: README, `docs/scripts.md`, `setup.md`, `faq.md`, `web-ui.md`, `improvements.md` (now only open ideas), and the `.claude/` guidance.
- Checked: `uv run pytest` (15 passed), `ruff check --select F,E9` clean for Python 3.10, the web script list and the collectors against scratch databases, `run_script.py` with `prime_hunter` and `db_report` on a scratch data folder. Not run: anything against the live Sheet or the Pi (`pulse_monitor`, `test_connection`, `restart_pi`, `git_pull_update`), and the stocks and grid dashboards were only import-checked.

## 0.13.0 - 2026-11-28

- **Real data, first forecasts.** `scripts/stocks/forecast.py` is a daily forecaster and evaluator with three baseline models that need no new dependency: `naive` (no move, never trades: the bar to beat), `drift_60` (the last 60 sessions' average daily return carried forward) and `momentum_20` (the last 20 sessions' pace carried forward). Each forecasts 1, 2, 5, 10 and 21 trading days ahead using only closes up to its issue date, with a q10 to q90 band from recent volatility, and is scored as a simulated trade of the stake net of cost against always-long. Writes the existing `forecasts` and `forecast_evals` tables (no schema change), so the dashboard shows real results. `backtest --symbol ... --holdout-days 120` issues on each of the last 120 trading days (overlapping, so samples are not independent; the dashboard already says so) and scores those whose target has a bar; `run` does one new issue date, which is what a nightly timer would do. `--rebuild` replaces this forecaster's rows. Re-running is safe (no duplicates). A target that lands on an exchange holiday is scored `skipped_no_bar`.
- `collect.py backfill --symbol ... --days N` loads years of daily bars for chosen tickers in one go (Yahoo returns about N trading days). Loaded locally: AAPL, MSFT and SHEL.L, about six years each.
- **History once, then only what is missing.** `backfill` is the one-off history load for a ticker. After that the nightly `fetch` only asks Yahoo for daily bars back to each ticker's newest stored bar (at least the usual 10 days, at most `DAILY_BACKFILL_MAX_DAYS` = 1500), so a stopped timer or a Pi that was off for weeks fills the gap by itself on the next run instead of leaving it. A ticker with no daily bars yet is not backfilled automatically: run `backfill` for it. Checked on a scratch copy by deleting 40 days of AAPL bars: the next fetch asked for 43 days and restored them.
- **Manual runs from the control panel, no timer.** The Pi may not be on overnight, so nothing is scheduled. On the Stocks tab, `stocks_collect` now also has a **backfill** job (the one-off history load, with a History parameter) next to fetch (the up-to-date check for the tickers you list), and a new `stocks_forecast` task runs the baseline models: **run** (forecast from the latest close and score what has matured) or **backtest** (replay the last N trading days, optionally replacing earlier rows), for the tickers you list (default AAPL MSFT SHEL.L). It reads stored bars only and downloads nothing, so the usual order is fetch, then forecast run. The model run is the stand-in for model training: when AutoGluon training exists it becomes another job choice here. No systemd unit, install script or Config sheet change; the tasks appear on the page by themselves. Checked locally on a scratch copy: every parameter path returns a (success, message, details) tuple, including bad tickers, blank and non-numeric values.
- Fix: the header "last bar" badge only looked at 5-minute bars and said "no bars" on a database with daily bars only; it now uses the newest of either.
- Checked: synthetic bars with hand-calculated profit and loss, a look-ahead test (a forecast is identical when every later bar is removed), idempotence and rebuild, and the holiday skip; then the real backtest on scratch copy and on `data/stocks.db` (5,400 forecasts issued, 5,073 scored, identical both times). Local only: nothing installed or run on the Pi, no timer for the forecaster yet.

## 0.12.2 - 2026-11-28

- Stocks dashboard phone redesign, checked in a headless-Chrome screenshot on demo data. The page order is now **Suggestions** (the home page, `/`), **Decide** (`/decide`, the detail view), What if, Models, Status. Old bookmarks to Decide at `/` now land on Suggestions; deep links become `/decide?symbol=AAPL&horizon=1d:5&model=naive` and `/?horizon=1d:5&model=naive` (Suggestions).
- The navbar collapses into a menu button on phones (brand, freshness badge and menu on one line; choosing a page closes it).
- Selectors sit behind a one-line button that names the current choices ("AAPL · model · 2 days · £100") on phones and are always shown on wider screens.
- **Winning model.** Suggestions, Decide and What if now default to "Winner (auto)": the model that currently ranks first for the chosen hold length, shown in a line under the controls ("X is the winner for 2 days: ..."). Winner = highest net P&L per trade over the last 60 days (`CHAMPION_WINDOW_DAYS`), all stocks pooled, among non-naive models with at least 100 scored trades in that window, a positive average after costs, and ahead of always-long and naive. If nobody qualifies the pages say "No winning model yet" and suggest nothing (they no longer fall back to an unproven model). A lead over the runner-up under 20% (`CHAMPION_MARGIN`) is flagged as narrow. You can still pick any model by hand; the Models page shows the winner and the all-history leaderboard. It is worked out from the scored forecasts each time the page loads, so there is no schema change and no stored "winner" row (and so no record of when it changed, and no stickiness beyond the 60-day window and the narrow-lead flag).
- Fix: deep links crashed the page ("Cannot read properties of undefined"), because Dash passes the URL query string to each page's `layout()` and none accepted it. They do now.
- Decide leads with the answer: verdict, then the trade idea (buy or sell, when, chance, profit), then the forecast numbers, chart and longer trend, then the recent forecasts as cards on phones (table on wider screens). Suggestions cards show the expected profit large with a "Details" link to Decide.

## 0.12.1 - 2026-11-28

- Fix: `pi_sync` install actions failed on the Pi with "dirname: command not found" because the web service's PATH is the venv only; the install scripts now run with a normal system PATH.

## 0.12.0 - 2026-11-28

- Web control panel links to the dashboards. The Grid and Stocks tabs get an "Open dashboard" button, and a script that sets `DASHBOARD = "/status"` (a path on its tab's dashboard) shows a "View result" link on its card (`grid_collect` and `stocks_collect` link to `/status`). Links are built in the browser from the address you opened the panel at, so they work from the phone over Tailscale with no setup: same host, grid on port 8050, stocks on port 8052. `GRID_DASHBOARD_URL` / `STOCKS_DASHBOARD_URL` in the web service's environment override the address. Links go from the panel to the dashboards only. The grid dashboard has no Pi service yet, so its link does nothing until one exists.
- Stocks dashboard on the Pi: `stocks-dashboard.service` (gunicorn, one worker, localhost:8052, hardened, read-only on the db), `install_stocks_dashboard.sh` (installs it and publishes `https://<pi>.<tailnet>.ts.net:8052` to the tailnet only), and a `pi_sync` action `install_stocks_dashboard`. Not installed or run on a Pi yet (gunicorn does not run on Windows); the unit and script are syntax-checked only. The control panel links use https on the panel's own host when the panel is served over https.
- Stocks dashboard phone pass: controls stack full width with 16 px inputs below 576 px, Suggestions shows one card per idea on phones (table on desktop), tighter chart margins, and deep links: `/?symbol=AAPL&horizon=1d:5&model=naive` on Decide and `/suggestions?horizon=...&model=...`. Checked on demo data (all pages answer, callbacks run); not looked at in a browser.

## 0.11.0 - 2026-11-27

- Stocks dashboard (Dash, `scripts/stocks/dashboard/`, read-only, copied from the grid dashboard's structure). **Decide** page: pick a stock, a model and a horizon and see the model's latest forecast (median, q10 to q90 band, chance it rises), a plain verdict (long, short or no trade) that only says "backed by track record" when at least 100 scored trades are positive after costs and ahead of always-long, a trade idea for a stake you choose (buy or short now, close by the target time, chance of a gain, optimistic, expected and pessimistic profit), a longer-term trend section from the daily bars (30 days to a year), and the latest calls. **Suggestions**: upcoming trade ideas across every stock, ranked by expected profit. **Models**: a best-model call-out, a chart and a leaderboard of every model per horizon and per stock (hit rate with 95% range, net P&L per trade, band coverage), with "too few to judge" flags. **What if**: replay a model's scored forecasts as trades of a chosen stake over a chosen time frame (net result, return on staked, wins, best/worst trade, worst dip, curve against always-long and naive). The price chart lives on Decide, which still shows it before any forecasts exist. **Status**: bars per stock, model versions, collector runs.
- `stocks.db` schema v3: `forecasts.bar_size` (`5m` or `1d`) so forecast horizons can be multi-day (1, 2, 5, 10, 21 trading days). The dashboard is now framed around holding for days ("Hold for", default 2 days), draws multi-day forecasts on the daily chart, and `seed_demo.py` seeds a year of daily history with daily forecasts.
- `stocks.db` schema v2: `forecasts` and `forecast_evals` tables (the forecaster and evaluator will fill them; nothing writes them yet). Settings for stake, cost, threshold and session hours added to `stocks/collector/config.py`.
- `scripts/stocks/seed_demo.py` builds a synthetic database with invented model skill; `python debug_stocks.py --demo` runs the dashboard on it (port 8052). The dashboard shows a DEMO banner on any database with "demo" in its name. Not served on the Pi yet (no service or gunicorn unit); it needs the `grid` extra for Dash.

## 0.10.0 - 2026-11-27

- New `scripts/stocks/` (first of five planned stocks features; specs in `debug/stocks/`): a collector that downloads 5-minute and daily bars for a 21-ticker watchlist from Yahoo Finance (`yfinance`, no key) into `data/stocks.db`. Modelled on `scripts/grid`: `collect.py fetch [--symbol T ...] [--dump T]`, one run per job at a time, every run recorded in `collector_runs`. A bad ticker is skipped; exit 1 only if no ticker returns data. Re-running is idempotent (upserts).
- Timers `stocks-fetch` (Mon-Fri 17:15 and 22:15 UK, re-fetching the last 5 days so a missed run self-heals), `stocks-backup` (Sundays 04:00, SQLite online backup to `data/backups/`, newest 4 kept) and `stocks-prune`, installed with `bash scripts/stocks/deploy/install_stocks.sh`. Not installed on the Pi yet.
- New optional extra `stocks` (`yfinance`). On the Pi: `uv sync --extra stocks`. AutoGluon is not added yet; it comes with the forecaster after a timing check on the Pi.
- Web UI: the page now has four tabs, General, Pi, Grid and Stocks, instead of Scripts and Pi tools. A script picks its tab with `SECTION` (a literal, default `general`). New task scripts `grid_collect` and `stocks_collect` run one collector job on demand from the page (the timers still run them on schedule); the stocks one can fetch a chosen ticker.
- `git_pull_update` now syncs with `--extra grid --extra stocks`, because a plain `uv sync` removes the extras' packages. The first pull that brings this in still runs the old code, so run `uv sync --locked --extra grid --extra stocks` once on the Pi (or `install_stocks.sh` will tell you yfinance is missing).
- New `pi_sync` task (Pi tab): status of the grid and stocks timers, `uv sync` with the extras, and installing the stocks or grid timers, so a deploy no longer needs SSH. `git_pull_update` now notes when a pull changed timer units. Run `pi_sync` `dependencies` then `install_stocks` after the first pull (restart the web service first if the pull says so). Not run on the Pi yet.
- `debug_ui.py` is renamed `debug_grid.py` (grid dashboard, port 8050); new `debug_stocks.py` is ready for the stocks dashboard (port 8052, exits with a message until it exists).
- Verified against live Yahoo with `--dump`: UTC bar times, `.L` prices in pence, daily bars keyed by trading day.

## 0.9.3 - 2026-11-15

- Pi health sampling is now a permanent background job instead of a script you start: `pulse-sample.timer` runs `pulse_monitor.py --sample --no-sheet` every 5 minutes from boot, so the health card and graph fill in by themselves and survive reboots. `install_web.sh` installs it (and stops the old temporary `pulse-monitor` timer). Run `bash scripts/web/deploy/install_web.sh` on the Pi after pulling.
- `pulse_monitor` is no longer listed on the web page. The health card's "sampling" badge now watches `pulse-sample.timer`. `pulse_monitor.py` gains `--no-sheet` (store in the database, never contact the Sheet); the Sheet-started behaviour is unchanged.

## 0.9.2 - 2026-11-15

- New `scripts/web/deploy/install_web.sh`: installs the web UI on the Pi in one run (dependencies, `remote-worker-web.service`, Tailscale, `tailscale serve`), safe to repeat, with `--stop-sheet-runner` and `--uninstall`. Replaces the hand-typed steps; [docs/setup.md](docs/setup.md#8-web-ui-service) now describes it and what happens after a power cut. `uv` is run from `.venv/bin/uv` (it is not on PATH on the Pi).
- The web UI is live on the Pi over Tailscale and `prime_hunter` ran from a phone. No code changes to the runner or the scripts. Pull on the Pi; no restart needed for this change.

## 0.9.1 - 2026-11-15

- Going-live prep for the web UI; nothing installed or run on the Pi. `restart_pi` has a new mode `web` that restarts `remote-worker-web.service`. `git_pull_update` now reports "restart needed" for the web UI as well when `scripts/web/`, `scripts/utils/` or `pulse_monitor.py` changed, and says which `restart_pi` mode to use.
- Draft unit `scripts/web/deploy/remote-worker-web.service` (localhost only, same user as the runner, not sandboxed because its scripts need sudo) and setup steps in [docs/setup.md](docs/setup.md#8-web-ui-service), including publishing it with `tailscale serve` and stopping the Sheet polling once the web UI is in use.
- The runner needs a restart on the Pi only if you still use the Sheet runner (`runner.py` is unchanged); `restart_pi` itself changed, so pull before using the new mode.

## 0.9.0 - 2026-11-15

- Web UI (`scripts/web/`): run, stop and watch the task scripts from a browser, without the Sheet. One card per script: a status badge, its parameters in a collapsible section (the collapsed line shows the current values), Run and Stop, the last result, and that script's own live output inside the card. Recent runs are listed at the bottom; tapping one opens its output in the script's card. Plain HTML/CSS/JS page and a small FastAPI JSON API; no front-end framework. Design and status: [docs/web-ui.md](docs/web-ui.md).
- Scripts are found by reading the files (nothing is imported): any `scripts/*.py` with `main` except `runner` and `run_script`. Each runs through `run_script.py` as its own process, so Stop ends the whole process tree. One run per script at a time (lock file plus database), a 30 minute timeout (override with `TIMEOUT_S`), the last 20 runs and logs kept per script, and `CONFIRM` scripts need confirmation (enforced by the server, not just the page).
- State is in `data/pi_control/state.db` (saved parameter values, history) and logs in `logs/`. The per-script `runs` tables are unchanged, so Sheet runs and web runs show in one history. A run still going when Pi Control restarts is picked up again.
- Each finished web run is also appended to the Sheet Log tab, best effort (never affects the run). Not verified against the live Sheet.
- `python debug_control.py` runs the app on localhost with hot reload, using the real scripts and the real `data/` folder (there is no demo mode). Nothing is written to the Sheet unless `--sheet-log` is given.
- Pi health card at the top of the page: live CPU temperature, load, memory, disk, uptime and power status, a "sampling" badge for the background timer, and a graph of the samples Pulse Monitor has stored (1h, 6h, 24h, 7d; CPU temp, load, or memory and disk). Reads `data/pulse_monitor.db`; no Sheet needed. New `scripts/web/health.py` and `GET /api/health`.
- Every script explains itself on its card: a `DESCRIPTION` (what it is for and what it changes) and a `help` sentence on each parameter. Both must be literals, like `PARAMS`.
- `pulse_monitor` skips the System Health tab when started from the web UI with `PI_CONTROL_SHEET_LOG=0` (what `debug_control.py` sets), so a laptop sample cannot land in the Pi's chart.
- Safety: changing requests need an `X-Pi-Control` header (stops other web pages firing runs), only discovered scripts can run, parameters are validated on the server and passed as JSON, no shell. Binds to 127.0.0.1 unless `PI_CONTROL_HOST` is set. Not yet installed as a service on the Pi, and Tailscale is not set up there, so nothing is reachable from outside the laptop.
- New dependencies: `fastapi` and `uvicorn`. The Pi needs `uv sync` (`git_pull_update` does it). Nothing to restart: the web app is not a service yet and `runner.py` is unchanged.
- `db_report.py`'s `PARAMS` uses literal values so the app can read it without running the file; `run_script.py` honours `PI_CONTROL_DATA` (optional, to keep databases elsewhere).

## 0.8.1 - 2026-11-15

- Pi Control step 2: the remaining Sheet scripts can now take parameters without the Sheet. `db_report`, `restart_pi` and `pulse_monitor` declare `PARAMS` and accept `main(params=None)`; with `None` they read the Sheet exactly as before. `restart_pi` and `git_pull_update` set `CONFIRM`, which Pi Control will use for an "Are you sure?" step.
- `pulse_monitor` run with parameters still takes and stores the sample and tries the System Health tab, but carries on with a note if the Sheet is unreachable.
- `run_script.py` also runs `test_connection.py` (it has only the legacy `test_sheet_connection`, as in `runner.py`).
- `runner.py` is unchanged and nothing was verified against the live Sheet, so the Sheet paths of the edited scripts are untested here. No new dependencies. No service restart needed.

## 0.8.0 - 2026-11-15

- First step towards Pi Control, a web UI that does what the Sheet does (scope in `debug/pi-control/scope.md`). Nothing in the UI exists yet.
- New `scripts/run_script.py`: runs one task script as its own process (`python scripts/run_script.py prime_hunter --params '{"start": 1, "end": 50}'`), validates the parameters, records the run in the script's `runs` table and exits 0 (success), 1 (failed) or 2 (could not start). It refuses `runner` and itself, and forces UTF-8 output so emoji in script logs do not crash a run on Windows.
- New `scripts/utils/params.py`: a script can declare a module-level `PARAMS` list (name, label, type, default, required, min, max, options) that is validated and converted before `main` runs.
- Script contract extended, not broken: `main(params=None)` may take a `params` dict; with `None` it reads the Sheet as before. `main()` with no argument still works. `prime_hunter.py` is the first script converted; the rest follow.
- The Sheet runner (`runner.py`) is unchanged. No new dependencies. No service restart needed.

## 0.7.1 - 2026-11-15

- Grid dashboard: the region selector moved out of the header into the pages that use it (Overview, Prices, and above the price chart on History). It is one shared choice, remembered in the browser. Generation, Status and Glossary no longer show one.
- Regional page: a date range picker limited to the days stored (opens on the newest 7 days; a single day is allowed) replaces the day buttons and calendar. Period averages are tiles above the chart, as on Overview. It has its own Southern or Northern Scotland choice. The empty state shows a message instead of a blank chart, and the controls line up.
- History only offers date ranges the stored daily history can fill, plus "All (N days)", instead of always listing 90 days and 1 year.
- Prices: removed the negative-prices-per-day chart.
- Dashboard only: no collector, schema or timer changes, no new dependencies, no service restart needed.

## 0.7.0 - 2026-11-15

- Grid dashboard: dark mode switch (remembered per browser), one-line overview tiles, dates on the Agile and price time axes, a collapsed "About this chart" box on every chart, a Glossary page, a searchable region dropdown (names only), a navbar that follows the theme, and dark hover labels. The weekday heatmap on Prices is now a typical weekday and weekend line chart. The Status page no longer shows CPU temperature.
- New Regional page: metered output for Southern and Northern Scotland by fuel, from Elexon B1610 and the BM unit reference. New `gsp` collector job and `gsp_generation` table (schema v3; existing `grid.db` files migrate on the next connect). Transmission-connected plants have no GSP group in Elexon's data, so `TRANSMISSION_UNITS` in `config.py` assigns them by hand. Elexon publishes this about a week late. Timer `grid-gsp` runs it daily at 04:00.
- New `prune` job: raw half-hourly tables keep the last `RETENTION_DAYS` (30) days; `daily_summary` and `agile_daily` are kept so History still shows a year. Timer `grid-prune` runs it daily at 03:30.
- `install_grid.sh` now installs the `grid-gsp` and `grid-prune` timers too, and the collector service timeout is 30 minutes (the first `gsp` run can take a while). Not installed on the Pi yet: re-run `install_grid.sh` there after pulling.
- `python debug_ui.py` runs the dashboard locally with hot reload on `data/grid.db` (`--demo` for synthetic data).
- No new dependencies. No service restart needed; nothing here touches `runner.py` or the sheet.

## 0.6.0 - 2026-11-15

- Added the GB grid subsystem in `scripts/grid/` (see [docs/grid.md](docs/grid.md)): a collector for Elexon generation, demand and system prices and Octopus Agile rates (all 14 regions) into `data/grid.db`, and a Dash dashboard with a region selector. It runs from systemd timers, not from the sheet, and does not change `runner.py`, `ControlPanel` or any existing script.
- `scripts/grid/deploy/install_grid.sh` installs and removes the timers on the Pi (`--uninstall`). Not run yet.
- `scripts/grid/seed_demo.py` fills `data/grid_demo.db` with synthetic data so the dashboard can be tested locally without the Pi or network.
- New optional dependency group `grid` (`dash`, `plotly`, `gunicorn`, `dash-bootstrap-components`, `requests`). The collector needs none of them on the Pi; the dashboard does (`uv sync --extra grid`). No service restart needed.

## 0.5.2 - 2026-11-14

- `db_report.py`: when `Parameter-1` is blank (so it lists all databases), the result now ends with the parameters it actually received. Makes a value typed in the wrong column visible.

## 0.5.1 - 2026-11-14

- `pulse_monitor.py`: it kept sampling after `Parameter-1` was set to `0` because the row had not been set to `START` again (not a bug; a change only applies on `START`). Made this easier to diagnose: the timer and sample service are now stopped in separate calls; every start/stop result shows what `Parameter-1` was read as and what systemd still has loaded; a blank `Parameter-1` while a schedule runs now says so in the result.

## 0.5.0 - 2026-11-14

- Implemented `scripts/pulse_monitor.py` (was a notes file): snapshot of CPU temperature, load, memory, disk, uptime and power/throttle flags, saved to `data/pulse_monitor.db` and appended to a new `System Health` tab in the sheet. Standard library only, no new dependency.
- `Parameter-1` = interval in minutes: blank takes one sample, `N` starts a background sample every N minutes (transient systemd timer via sudo, so the runner is not blocked), `0` stops it. `Parameter-2` = max CPU temperature, `Parameter-3` = min free disk %. A breach returns FAILED "Health warning" (single sample) or writes a FAILED row to the Log tab (scheduled).

## 0.4.0 - 2026-11-14

- Added `scripts/restart_pi.py`: restart the runner service (default) or reboot the Pi from a Config sheet cell (`Parameter-1` = `service` or `reboot`). The restart is scheduled via systemd so the script can still report SUCCESS first. Needs passwordless sudo for the service user.
- `prime_hunter.py` now stores every prime it finds in a `primes` table in `data/prime_hunter.db` (duplicates ignored) and reports how many were new.

## 0.3.0 - 2026-11-14

- Added per-script SQLite databases (`data/<script>.db`, gitignored) via `scripts/utils/script_db.py` (standard library only). The runner now records every execution (parameters, success, message, details, duration) in the script's `runs` table. Scripts can add their own tables with `connect()`.
- Added `scripts/db_report.py`: lists the databases, or shows the latest runs for one script. Runs from the sheet (`Parameter-1` = script, `Parameter-2` = row limit) or from the command line.
- Runner change: needs a service restart after the update. Recording is best effort and never changes a script's result.

## 0.2.0 - 2026-11-14

- Added `scripts/git_pull_update.py`: update the Pi from a Config sheet cell (pull, `uv sync` if dependencies changed, "restart needed" report). Works when the service PATH lacks `git`.
- Update messages now show the version change (`v0.1.0 -> v0.2.0`).
- Docs consolidated into README, `docs/setup.md`, `docs/scripts.md`, `docs/faq.md`; added `docs/script_ideas.md` and `docs/improvements.md`.
- `raspi-helper.sh` now uses the real Pi path `~/Desktop/RaspPi-Remote-Worker` and prints the version after an update.
- Added `.claude/` project guidance and skills.

## 0.1.0

- Initial release: runner, `ControlPanel`, `test_connection.py`, `prime_hunter.py`, setup scripts and helper script.
