# Deployment and Operations (rules for Claude)

Setup steps, service commands, update flow and helper-script commands are in [docs/setup.md](../docs/setup.md). Rules to apply on top:

All Pi-facing actions are outward-facing and affect a live service. Run them only when the user asks.

- Do not run `ssh`, `scp`, anything from `raspi-helper.sh`, `systemctl`, or the web service (`scripts/web/app.py`) against the live Sheet unprompted. Do not run anything that constructs `ControlPanel` against the live sheet unprompted.
- `credentials.json`, `.raspi-config`, `.env*` and `docs/notes.md` are private. Do not read, print, copy or commit them. If a key is ever committed or pasted somewhere, tell the user to rotate it.
- Do not put the Pi's IP, login name, passwords or Wi-Fi details in docs; use placeholders like `<pi-ip>`.
- The web service runs from the repo root as `.venv/bin/python3 scripts/web/app.py` (`remote-worker-web.service`); the repo is at `~/Desktop/RaspPi-Remote-Worker` on the Pi.
- A push to `main` is effectively a deploy (`update_raspi_repo` pulls it). Commit or push only when asked.
- Low-power hardware: avoid heavy dependencies; prefer the standard library.
- `restart_pi.py`, `git_pull_update.py` and anything that runs `sudo` act on the live Pi. Do not trigger them or mock-test with real `sudo`; test with mocked `subprocess` as was done for `restart_pi.py`.
- A change to `scripts/web/`, `scripts/utils/` or `pulse_monitor.py` needs a restart of `remote-worker-web.service` after the pull; say so when proposing the deploy (`restart_pi` with mode `web`). A change under a `deploy/` folder needs `pi_sync` to re-run the installer.
- The retired Sheet runner (`remote-worker.service`) may still exist on the Pi; `install_web.sh --stop-sheet-runner` stops it. Do not remove it unasked.
- `data/*.db` holds run parameters and results: treat as private, never commit (gitignored) or paste. It is not backed up.
- `*.sh` files must keep LF line endings and stay executable.
