---
name: notebook-snapshot
description: Export every stocks marimo notebook to static HTML in a dated folder with an index, for a one-off review of what the models are doing. Use when the user says "get the notebook snapshot" or wants to look over all the stocks notebooks.
---

# Notebook snapshot

A one-off review aid, not a nightly job.

## Steps

1. Run `uv run python tools/notebook_snapshot.py` (add `--out <folder>` for another parent folder, `--only results/ledger ...` for some notebooks - a bare file name like `ledger` or a folder like `results` also works). It writes `scripts/marimo/html/<today>/` (gitignored) with `index.html`.
2. It reads the stocks database that is in use (`data/stocks.db`, or `STOCKS_DB`) read-only. Do not open or print the database yourself; the index shows row counts per table.
3. Report the last lines of its output: how many exported, any FAILED notebook with its error. A failed notebook is marked FAILED on the index and the exit code is 1. Do not "fix" a failing notebook unless asked.
4. Tell the user the index path. Open it only if asked.
