# Improvements

Open ideas for the web UI and the task scripts. Status of everything here: **proposed, not implemented**.

The earlier list (2026-11-14) was written for the Sheet runner (`runner.py`), which was retired and deleted in v0.14.0. Its findings either no longer apply (sheet-controlled paths, rows stuck on `RUNNING`, wrong row updated, `Description` column drift, the runner launching itself) or were fixed by the web UI (each script is its own process with a timeout, per-run log files under `logs/`, runs left "running" are settled on startup, parameters are validated). The history is in git and [CHANGELOG.md](../CHANGELOG.md).

## Worth adding

1. **Scheduling for task scripts.** Today every run needs a person to press Run. A script could declare a literal `SCHEDULE` and the web service (or a small systemd timer written by `pi_sync`) run it when due. This would unlock monitoring and ETL scripts.
2. **Failure notification.** Email or push when a run fails, so an unattended job failing is noticed without opening the page.
3. **Automatic restart after an update.** `git_pull_update` reports "restart needed" but cannot restart the service from inside it. `restart_pi` mode `web` does it as a second step; doing it automatically after an update that touched `scripts/web/` or `utils/` is still open.
4. **Truncate bulky output.** A Sheets cell holds at most 50,000 characters. The web UI trims what it mirrors to the Log tab to 40,000, but `prime_hunter` still returns every prime in `details`; large ranges should write a file instead.
5. **Drop the Sheet completely (optional).** If the Log and System Health copies are no longer wanted, `gspread`, `oauth2client`, `control_panel.py`, `test_connection.py` and the `System Health` writes in `pulse_monitor.py` can all go.
6. **Systemd `PATH`.** The web unit's `PATH` is only `.venv/bin`, so scripts cannot run system tools such as `git` by name (`git_pull_update` searches `/usr/bin` as a workaround). Adding `/usr/local/bin:/usr/bin:/bin` to the unit's `Environment="PATH=..."` and re-running `install_web.sh` would fix it for every script (a systemd change: ask first).

## Repo hygiene

- `docs/notes.md` (gitignored) holds a password hint, the Wi-Fi network name, an account email and the Pi's IP. It is not tracked, but it should not live in the repo folder.
- Tests are in `tests/` (offline, `uv run pytest`) but cover only the shared collector code, parameter parsing, script discovery and the health thresholds. The stocks forecaster's no-look-ahead rule and `find_primes` are the next worth covering.
- On the Pi, the old `remote-worker.service` can be removed once `--stop-sheet-runner` has been run: `sudo systemctl disable remote-worker.service && sudo rm /etc/systemd/system/remote-worker.service`.
