# Setup and operations

Placeholders: `<pi-user>` is the Pi login name, `<pi-ip>` its address. The repo lives at `~/Desktop/RaspPi-Remote-Worker` on the Pi (this is the path the service files are written for).

## 1. Google Cloud and the sheet (optional mirror)

The Sheet is only a copy of finished runs now (the `Log` tab) and of Pi health (the `System Health` tab). Skip this section if you do not want the copy: set `PI_CONTROL_SHEET_LOG=0` for the web service.


1. In Google Cloud Console enable the **Google Sheets API** and **Google Drive API**.
2. Create a **service account** and download its key as `credentials.json`.
3. Create the spreadsheet `RaspPI-Remote-Worker` and share it with the service account's email (Editor).
4. The `Log` tab is created with headers on first run if missing. What is written: [scripts.md](scripts.md#the-google-sheet-mirror).

`credentials.json` is gitignored. Never commit or paste it.

## 2. Flash and connect to the Pi

1. Flash **Raspberry Pi OS (64-bit)** with [Raspberry Pi Imager](https://www.raspberrypi.com/software/). In the Imager settings set the hostname, user, password, Wi-Fi and enable SSH.
2. Find the Pi's IP from your router's device list (or use [Raspberry Pi Connect](https://connect.raspberrypi.com/devices) for browser access).
3. Connect: `ssh <pi-user>@<pi-ip>`.

Card will not format on Windows: [knowledge/SD_CARD_FORMAT.md](knowledge/SD_CARD_FORMAT.md).

### VS Code Remote SSH (optional)

Install the "Remote - SSH" extension, run **Remote-SSH: Add New SSH Host** with `ssh <pi-user>@<pi-ip>`, connect, then open `~/Desktop/RaspPi-Remote-Worker`. For password-free logins: `ssh-keygen -t ed25519` then `ssh-copy-id <pi-user>@<pi-ip>`.

## 3. Install on the Pi

```bash
cd ~/Desktop
git clone https://github.com/rhyslwells/RaspPi-Remote-Worker.git
cd RaspPi-Remote-Worker
bash setup_initial.sh                      # apt packages, venv, uv, uv sync (about 5-10 minutes)
bash scripts/web/deploy/install_web.sh     # web UI service, health timer, Tailscale (section 8)
```

Run both as the normal user (not root); they ask for `sudo` when needed.

Manual dependency install, if you skip the script: `uv venv .venv && source .venv/bin/activate && uv sync --extra grid --extra stocks --extra notebooks`.

## 4. Deploy credentials

From your main machine:

```bash
scp credentials.json <pi-user>@<pi-ip>:~/Desktop/RaspPi-Remote-Worker/
```

## 5. Run and manage the service

```bash
sudo systemctl status remote-worker-web.service
sudo systemctl restart remote-worker-web.service
sudo systemctl stop remote-worker-web.service
journalctl -u remote-worker-web.service -f      # live logs
tail -n 50 ~/Desktop/RaspPi-Remote-Worker/logs/web-service.log
```

Run the web app in the foreground for debugging (stop the service first):

```bash
cd ~/Desktop/RaspPi-Remote-Worker
source .venv/bin/activate
python3 scripts/web/app.py
```

## 6. Updating

The Pi does not update itself: push to GitHub first, then use any one of these.

| Method | How | Restarts the service? |
|--------|-----|-----------------------|
| From the web page | Run `git_pull_update` (Pi tab) | No; the result says "restart needed" when `scripts/web/` or `utils/` changed. Then run `restart_pi` with mode `web` |
| From your PC | `update_raspi_repo` (helper script, below) | Yes |
| On the Pi | the commands below | Yes |

Manual commands:

```bash
cd ~/Desktop/RaspPi-Remote-Worker
git pull origin main
source .venv/bin/activate && uv sync --locked --extra grid --extra stocks --extra notebooks
sudo systemctl restart remote-worker-web.service
```

`update_raspi_repo` in the helper script does the same over SSH. If `git pull` is denied, set up SSH keys for GitHub or use HTTPS with a personal access token (`git remote -v` shows the current URL).

## 7. Helper script (`raspi-helper.sh`)

Run from the repo root in Git Bash, WSL or any bash shell:

```bash
source raspi-helper.sh
save_raspi_config <pi-ip>     # once; stored in .raspi-config (gitignored)
```

| Command | Purpose |
|---------|---------|
| `connect_raspi` | SSH into the Pi |
| `test_raspi_connection` | Ping, SSH, repo, credentials and service checks |
| `copy_credentials_to_raspi <file>` | Deploy `credentials.json` |
| `start_raspi_service`, `stop_raspi_service`, `restart_raspi_service`, `get_raspi_service_status` | Service control |
| `watch_raspi_logs` | Live journal (Ctrl+C to exit) |
| `get_raspi_logs [dir]` | Download `logs/` |
| `update_raspi_repo` | Pull, `uv sync`, restart |
| `get_raspi_info` | OS, Python, disk, memory, IP, service state |
| `show_help` | List commands |

The SSH user is set by `PI_USER` at the top of the script. All remote paths are `~/Desktop/RaspPi-Remote-Worker`.

## 8. Web UI service

The web UI (see [web-ui.md](web-ui.md)) is the service that runs the task scripts. It listens on localhost only and is published to your tailnet with Tailscale, so it is never reachable from the internet. One script does the whole install and is safe to run again:

```bash
cd ~/Desktop/RaspPi-Remote-Worker
git pull
bash scripts/web/deploy/install_web.sh
```

It installs the dependencies (`.venv/bin/uv sync --locked`; `uv` lives in the venv, not on PATH), installs and starts `remote-worker-web.service` and `pulse-sample.timer` (a Pi health sample every 5 minutes, database only), installs Tailscale if missing, then prints a login link (open it on your phone, same account as the phone's Tailscale app) and publishes the page with `tailscale serve`. If Serve is not yet enabled on your tailnet it prints a link to enable it; open it and run the script again. The final address looks like `https://<pi-name>.<tailnet>.ts.net`; open it on any device with Tailscale on and use Share, Add to Home Screen on the phone.

Options: `--stop-sheet-runner` stops the retired Sheet runner service if an older install still has it (`sudo systemctl disable --now remote-worker.service`), and `--uninstall` removes the web service. Never use `tailscale funnel` for this page.

**After a power cut or reboot** nothing needs doing: `tailscaled` and `remote-worker-web.service` are both enabled at boot and the `tailscale serve` setting is remembered. Anything that was running when the power went is ended and shows as failed, and the 5-minute health sampling timer (`pulse-sample.timer`) starts again by itself. Tailscale keys expire after 180 days by default; if the Pi drops off the tailnet one day, run `sudo tailscale up` once or disable key expiry for the Pi in the Tailscale admin console.

Check it with `systemctl status remote-worker-web.service` and `tail -n 50 logs/web-service.log`. After pulling new code, run `restart_pi` with mode `web` (or `sudo systemctl restart remote-worker-web.service`).

### Marimo tab (optional)

The control panel can show marimo notebooks in a Marimo tab ([notebooks.md](notebooks.md)). They run in their own service. After `git pull` (which syncs the `notebooks` extra), run `bash scripts/web/deploy/install_notebooks.sh` once (or Pi Sync, action `install_notebooks`, from the page): it installs `notebooks.service` (localhost:2718) and publishes it to the tailnet on https port 2718, the same way as the dashboards. `--uninstall` removes it.

## Troubleshooting

| Symptom | Check |
|---------|-------|
| Web service will not start | `journalctl -u remote-worker-web.service -n 50`; paths in the unit match the real location |
| `Credentials file not found` | Only matters for the Sheet mirror: the service must run from the repo root with `credentials.json` there |
| `Could not find spreadsheet` | Name must match `RaspPI-Remote-Worker`; sheet must be shared with the service account |
| Service restarts repeatedly | Look for missing dependencies in `logs/web-service.log` (`uv sync --locked --extra grid --extra stocks --extra notebooks`) |
| A run shows failed after a reboot | The reboot ended it; run it again |
| `Please don't run this script as root` | Run the setup scripts without `sudo` |
