# Candidate forecasting models

Models under exploration. Nothing here is live, nothing here runs on the Pi, and nothing here writes to
`data/stocks.db`. The harness is `tools/stocks_candidates.py`; it copies the database to a scratch file,
issues candidate forecasts through the **real** pipeline (`engine.write_forecast`, `engine.evaluate`) and
reports them beside the live models on the same days.

Measuring through the real pipeline is the point. Cost, stake, direction threshold, always-long and band
coverage then mean exactly what they mean on the dashboard, so a candidate that wins here has won on the
measure the ledger will apply — and graduating it is a move, not a rewrite.

```bash
python tools/stocks_candidates.py --selftest                     # look-ahead check first, always
python tools/stocks_candidates.py --candidate analogue --window 252
python tools/stocks_candidates.py --window 126 252 504 0         # sweep the training window
python tools/stocks_candidates.py --candidate analogue --explain AAPL --hold 21
```

## Reading the report

| Column | What it means |
|---|---|
| `skill_%` | error skill against `naive`, **paired on identical (stock, day, hold) rows**. Positive beats "no change" |
| `band_%` | mean q10-q90 width as a share of the issue price |
| `cover_%` | share of outcomes that landed inside it. Should be 80 |
| `band80_%` | `band_%` rescaled to honest 80% coverage. **This is the band comparison.** A narrow band that only holds 64% of outcomes is not tight, it is wrong |
| `indep` | non-overlapping trades: the real sample size. Below about 30, read nothing into the P&L |
| `p&l/sugg` | GBP per suggestion after costs, no-trades counted as the £0 they earn |

## Writing a new candidate

1. A module here with a class answering the `Candidate` protocol in `__init__.py` (`fit`, `predict`,
   and `name` / `version` / `needs_hourly` / `horizons`).
2. Add it to `build_registry()`.
3. `--selftest` before believing any score it earns.

`fit` and `predict` are separate so the harness can refit on a schedule, exactly as the live run does —
a candidate can never be measured with a model fitted on data it would not have had. Read only rows
`0..i` of the `Series`. Return `nan` for `q10`/`q90` to borrow the shared volatility band; return real
quantiles if the model has a band of its own, because that is the only route to a band tighter than the
shared one.

An `explain()` method is optional but worth writing: when two candidates score alike, the one whose
forecast can be put into a sentence is the one to graduate.

## Graduating a candidate into `scripts/stocks/`

`forecaster/ag.py` is the precedent: a model with its own module, its own walk-forward and its own
`NAMES`, writing to the same tables through `engine.write_forecast`. Follow it.

1. **Module.** `scripts/stocks/forecaster/<name>.py`, with `NAMES` and a `walk_forward(...)` that issues
   through `engine.write_forecast`. Simple closes-only models can instead join `models.MODELS`, which
   gets registration for free.
2. **Register the name** so the plumbing sees it:
   - `forecast.py:204` — add to `expected`, or `status` reports it MISSING forever
   - `engine.rebuild_clear(conn, symbols, NAMES)` — pass your own names, as `ag.py:141` does
   - `engine.catch_up_from(conn, e, bars, NAMES)` — so a live run fills days it missed
3. **Fits into `model_params`** on live runs only. `engine.save_params` is ridge-shaped; write your own
   alongside it. The dashboard's "trained" column reads this table.
4. **Version.** Pick a `model_version` and bump it whenever the maths changes, so old and new forecasts
   can be told apart in a table that is never rewritten.
5. **Tests.** `tests/test_stocks_models.py` is where the no-look-ahead check goes — including the price
   spike after the issue date that the existing models are tested against.
6. **Docs.** A section in `docs/models.md` in the same shape as the others (what it is, how it works,
   strengths, weaknesses, key parameters, when to trust it), and the row in the contents table.
7. **Version bump and CHANGELOG**, per `.claude/WORKFLOW.md`.
8. Delete its row from the "Stocks: more models" table in `docs/ideas.md`.

### The one change that needs agreeing first

`engine.issue` builds every model's band itself, from the shared volatility estimate: the model supplies
a median and nothing else. A candidate with a band of its own cannot keep it without changing `issue` to
let a model return its own quantiles — which changes documented behaviour for *every* model and makes
stored bands incomparable with the old ones, so it needs a `model_version` bump on all of them and a
rebuild. That is an ask-first change (`.claude/CLAUDE.md`). Until it is agreed, a graduated candidate
wears the shared band and loses whatever its own band was worth.
