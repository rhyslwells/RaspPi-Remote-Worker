# Notebooks (marimo apps in the control panel)

Each file in `notebooks/` is a [marimo](https://marimo.io) notebook shown as its own tab on the control panel, in app mode: you can use its widgets (dropdowns, sliders) on the phone, but the code is hidden and cannot be edited there. The first one is `notebooks/pulse.py`, a read-only view of the Pi health samples in `data/pulse_monitor.db` (CPU temperature, load, memory, disk, with a range selector).

## How it fits together

```mermaid
flowchart LR
    P[Phone, Tailscale] -->|https :443| W[control panel<br/>remote-worker-web.service]
    P -->|https :2718, in an iframe| N[notebook server<br/>notebooks.service]
    W -. GET /api/notebooks .-> L[notebooks/*.py]
    N --> L
    N -->|read only| D[(data/*.db)]
```

- `scripts/web/notebooks.py` lists the notebooks (`GET /api/notebooks`) and is also the notebook server: one process, every notebook at `/nb/<name>/`. New files in `notebooks/` appear without restarting the server; the page picks them up within a minute (or on reload).
- The server is its own systemd service (`notebooks.service`), separate from the web UI, so a heavy notebook can never stop the Run page. It listens on `127.0.0.1:2718` and is published to the tailnet only, at `https://<pi-name>.<tailnet>.ts.net:2718`, with `tailscale serve` (never Funnel), the same way as the dashboards. The service is capped at 400 MB of memory.
- The page loads each notebook in an iframe from that address. If the server is not reachable the tab says so. "Open full screen" opens the notebook on its own, which is often nicer on a phone.

## Adding a notebook

1. Create `notebooks/<name>.py`. The name may use letters, digits, `_` and `-`; files starting with `_` are ignored. The tab title is the name with spaces and capitals (`my_notes` shows as "My Notes").
2. Start from `notebooks/pulse.py`: it puts `scripts/` on the path (`mo.notebook_dir().parent / "scripts"`) so it can use `utils/`.
3. Read data read-only: `collector_base.connect_ro(path)` opens SQLite with `mode=ro`. Never write to `data/`, and never read `credentials.json` or the Sheet from a notebook.
4. Push. Nothing needs restarting for a new notebook; restart `notebooks.service` after a change to `scripts/utils/` that a notebook imports.

Extra packages a notebook needs go in the `notebooks` extra in `pyproject.toml` (marimo and plotly are in it; plotly is also in `grid`).

## Setup on the Pi (done once)

```bash
cd ~/Desktop/RaspPi-Remote-Worker
git pull                              # git_pull_update also syncs the notebooks extra
bash scripts/web/deploy/install_notebooks.sh
```

If marimo is missing, run `uv sync --locked --extra grid --extra stocks --extra notebooks` first (`pi_sync` action `dependencies` does the same). The script installs and starts `notebooks.service`, checks it answers on localhost and publishes port 2718 with `tailscale serve`. Safe to run again. `--uninstall` removes the service and the Serve route; `notebooks/` and `data/` stay. Logs: `logs/notebooks.log`.

## Trying it on a laptop

```
python tools/dev.py notebooks      # http://127.0.0.1:2718/nb/pulse/
python tools/dev.py control        # in a second terminal: the Notebooks tabs now work
```

Needs `uv sync --extra notebooks`. The pulse notebook reads the real `data/pulse_monitor.db` if it exists, otherwise it shows "No samples yet".

## Safety

- App mode is read-only for viewers, and the server is only reachable over Tailscale. As with the rest of the panel, being on the tailnet is the control.
- The unit is sandboxed like the dashboards (`ProtectSystem=strict`, home read-only, only `data/` and `logs/` writable because SQLite WAL needs it for read-only connections).
- A notebook is code that runs on the Pi: only commit notebooks you wrote or reviewed.

## Not part of this

- Editing notebooks from the phone (`marimo edit`), or running a notebook as a scheduled task: use a task script in `scripts/` for that.
- Authentication beyond Tailscale.
