# FAQ

Short answers to questions that keep coming up. Add new ones at the bottom of the relevant section. Detail lives in [setup.md](setup.md) and [scripts.md](scripts.md); this page links rather than repeats.

## Deployment

### Does the Pi update automatically when I change the repo?

No. The Pi has its own clone. A change reaches it only after you push to GitHub and then pull on the Pi. Nothing automates this; `git_pull_update` (Pi tab of the web page) does the pull.

Three ways to update, after pushing: run `git_pull_update` from the web page, run `update_raspi_repo` from the helper script on your PC, or run the commands on the Pi. See [setup.md](setup.md#4-updating).

### Does `git_pull_update` restart the service?

No, on purpose: restarting from inside the web UI would kill it before it could record the result. It tells you "restart needed" when `scripts/web/`, `scripts/utils/` or `pulse_monitor.py` changed. Restart with `restart_pi` (mode `web`; it schedules the restart, so the result is recorded first), or with `restart_raspi_service` or `sudo systemctl restart remote-worker-web.service`. A script-only change needs no restart.

### Why did `git_pull_update` fail with "No such file or directory: 'git'"?

The systemd unit's `PATH` can be short, so a script cannot see system tools by name. `git_pull_update` searches `/usr/local/bin`, `/usr/bin` and `/bin` as a fallback. Any new script that shells out to a system tool has the same limit: use the full path or the same fallback.

### What version is the Pi on?

The update message shows it (`Updated v0.2.0 -> v0.3.0 ...` or `Already up to date (v0.3.0)`), and `update_raspi_repo` prints it. On the Pi: `grep -m1 '^version' pyproject.toml`. History is in [CHANGELOG.md](../CHANGELOG.md); how to bump is in [scripts.md](scripts.md#versioning). Note this is the version of the code on disk; the running web service only picks up `scripts/web/` and `utils/` changes after a restart.

### Why did the update say "uv sync failed (run `uv lock` and push?)"?

The version was edited in `pyproject.toml` by hand and `uv.lock` was not regenerated (`uv version --bump ... --no-sync` avoids this). The pull succeeded and the Pi's checkout is untouched. On your PC run `uv lock`, commit `uv.lock`, push, and run the update again.

### Why else might `git_pull_update` fail?

`git pull failed` with "local changes would be overwritten" means someone edited files on the Pi; with "Not possible to fast-forward" the Pi has commits GitHub does not. The script changes nothing in either case. Fix on the Pi by hand (`git status`).

### After pulling, do I need to restart the service?

| What changed | Needed |
|--------------|--------|
| A task script in `scripts/` | Nothing. It is read from disk on every run |
| `scripts/web/`, `scripts/utils/` or `pulse_monitor.py` | Restart `remote-worker-web.service` (loaded once at startup) |
| `pyproject.toml` dependencies | `uv sync --locked --extra stocks --extra notebooks`, then restart (`pi_sync` action `dependencies`) |
| A new or changed file in `scripts/marimo/` | Nothing (read on each visit). `scripts/utils/` changes a notebook imports: restart `notebooks.service` |
| `scripts/web/deploy/notebooks.service` | `pi_sync` action `install_notebooks` (or `bash scripts/web/deploy/install_notebooks.sh`) |
| Timer or service units in `scripts/stocks/deploy/` | Run `pi_sync` with the matching `install_*` action |

### Which files never sync through git?

`.env`, `logs/`, `data/` (the per-script databases), `.raspi-config` (your Pi's IP for the helper script) and `docs/notes.md` are gitignored. (`credentials.json` is also ignored, in case an old copy is lying around: it is no longer used.)

### Does a push to `main` deploy?

No, it only makes the change available. The Pi still has to pull.

## Using the web page

### How do I run a script?

Open the page (see [web-ui.md](web-ui.md)), pick the tab, fill in the form and tap Run.

### Why is a run shown as failed after the Pi restarted?

The script was ended by the restart. On startup the web UI settles any run left "running" by the previous process and shows it as failed (or picks it up again if the script is still alive).

### Why did a run fail with "Script returned invalid format"?

The script's `main()` returned something other than `(success, message, details)`, for example `None`. See [scripts.md](scripts.md#writing-a-script).

### Can I run a script on a schedule?

Not from the web page: every run is started by a person. The stocks collector has its own systemd timers ([stocks.md](stocks.md)), and `pulse-sample.timer` takes a Pi health sample every 5 minutes.

### Can two scripts run at once?

Yes, different scripts can run at the same time, each as its own process. The same script cannot be started twice. Each run has a timeout (30 minutes by default).

### Is the Google Sheet still used?

No. It used to start scripts, then only received a copy of each result; both are removed, along with `gspread`, `oauth2client` and `credentials.json`. See [scripts.md](scripts.md#the-google-sheet-removed).

## Stored data

### Where are results and inputs stored?

In one SQLite file per script, `data/<script>.db` on the Pi, created on the first run of that script. The `runs` table has one row per execution (parameters, success, message, details, duration); scripts can add their own tables. See [scripts.md](scripts.md#included-scripts).

### How do I see what is in the databases?

Run `db_report` from the General tab: leave `script` blank to list every database, or give a script name to see its latest runs (`limit` is how many, default 20). Or run `python scripts/db_report.py [script] [--limit N]` on the Pi.

### Why does `db_report` say "No databases yet" or not show its own run?

No database exists until a script has finished. A run is recorded after it finishes, so `db_report` never shows itself until its next run.

### Are the databases backed up?

No. `data/` is gitignored and not copied anywhere. Copy the `.db` files off the Pi (`scp`) if they matter.

### Why are the stocks forecasts daily if the models read hourly bars?

Forecasts stay 1 to 21 trading days ahead and are scored on daily closes, so scoring, assignments, the ledger and the dashboard are unchanged. The hourly bars are only inputs to the ridge models (how choppy each day was, how it ended). A ridge model skips a day with fewer than 4 hourly bars; see [models.md](models.md).

## Project

### Where do new ideas and review findings go?

All of them in [ideas.md](ideas.md): scripts, the web UI, energy data and stocks. An idea is deleted there once it is built, and documented where it belongs ([scripts.md](scripts.md) for a task script). Review findings that need doing go to the local `debug/todo.md`.
