#!/bin/bash

# Notebooks - install or remove the marimo notebook service and its Tailscale route.
# Run from the repo on the Pi, as the normal user (it asks for sudo):
#   bash scripts/web/deploy/install_notebooks.sh              # install and start
#   bash scripts/web/deploy/install_notebooks.sh --uninstall  # stop and remove
#
# The notebook server listens on 127.0.0.1:2718 and is published to your tailnet only, at
# https://<pi-name>.<tailnet>.ts.net:2718, with `tailscale serve`. Never Funnel.
# The control panel's notebook tabs show the apps from there. Needs install_web.sh first
# (Tailscale) and `uv sync --locked --extra notebooks` (git_pull_update already does it).

set -e

GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
NC='\033[0m'

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"
RUN_USER="$(id -un)"
UNIT=/etc/systemd/system/notebooks.service
PORT=2718

if [ "$EUID" -eq 0 ]; then
    echo -e "${YELLOW}Run as the normal user, not root (the script uses sudo itself).${NC}"
    exit 1
fi

if [ "$1" = "--uninstall" ]; then
    echo -e "${BLUE}Removing the notebook service...${NC}"
    sudo tailscale serve --https=$PORT off 2>/dev/null || true
    sudo systemctl disable --now notebooks.service 2>/dev/null || true
    sudo rm -f "$UNIT"
    sudo systemctl daemon-reload
    echo -e "${GREEN}Removed. The scripts/marimo/ folder and data/ are left in place.${NC}"
    exit 0
fi

if ! "$REPO/.venv/bin/python3" -c "import marimo" 2>/dev/null; then
    echo -e "${YELLOW}marimo is missing from the venv. Install the dependencies first:${NC}"
    echo "  uv sync --locked --extra grid --extra stocks --extra notebooks"
    exit 1
fi

if ! command -v tailscale > /dev/null; then
    echo -e "${YELLOW}Tailscale is not installed. Run scripts/web/deploy/install_web.sh first.${NC}"
    exit 1
fi

echo -e "${BLUE}This will install the notebook service for user '$RUN_USER'${NC}"
echo "  repo: $REPO"
echo "  listens on 127.0.0.1:$PORT, published to the tailnet on https port $PORT"
read -p "Proceed? (y/n) " -n 1 -r
echo ""
[[ $REPLY =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 1; }

mkdir -p "$REPO/data" "$REPO/logs"
sed -e "s#__USER__#$RUN_USER#g" -e "s#__REPO__#$REPO#g" "$HERE/notebooks.service" | sudo tee "$UNIT" > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now notebooks.service
sudo systemctl restart notebooks.service

sleep 4
FIRST="$(ls "$REPO/scripts/marimo" | grep -m1 '\.py$' | sed 's/\.py$//')"
if ! curl -fsS -o /dev/null "http://127.0.0.1:$PORT/nb/$FIRST/"; then
    echo -e "${YELLOW}The notebook server did not answer on 127.0.0.1:$PORT. See: tail -n 40 $REPO/logs/notebooks.log${NC}"
    exit 1
fi

if ! sudo tailscale serve --bg --https=$PORT "http://127.0.0.1:$PORT"; then
    echo -e "${YELLOW}Tailscale Serve is not enabled yet. Open the link above, enable it, then run this again.${NC}"
    exit 1
fi
tailscale serve status

echo ""
echo -e "${GREEN}Done.${NC} Reload the control panel: each notebook has its own tab."
echo "Survives a reboot: the service and the Serve setting both start by themselves."
