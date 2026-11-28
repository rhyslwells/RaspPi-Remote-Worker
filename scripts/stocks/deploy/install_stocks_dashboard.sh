#!/bin/bash

# Stocks dashboard - install or remove the gunicorn service and its Tailscale route.
# Run from the repo on the Pi, as the normal user (it asks for sudo):
#   bash scripts/stocks/deploy/install_stocks_dashboard.sh              # install and start
#   bash scripts/stocks/deploy/install_stocks_dashboard.sh --uninstall  # stop and remove
#
# The dashboard listens on 127.0.0.1:8052 and is published to your tailnet only, at
# https://<pi-name>.<tailnet>.ts.net:8052, with `tailscale serve`. Never Funnel.
# The control panel's "Open dashboard" button points there.

set -e

GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
NC='\033[0m'

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"
RUN_USER="$(id -un)"
UNIT=/etc/systemd/system/stocks-dashboard.service
PORT=8052

if [ "$EUID" -eq 0 ]; then
    echo -e "${YELLOW}Run as the normal user, not root (the script uses sudo itself).${NC}"
    exit 1
fi

if [ "$1" = "--uninstall" ]; then
    echo -e "${BLUE}Removing the stocks dashboard...${NC}"
    sudo tailscale serve --https=$PORT off 2>/dev/null || true
    sudo systemctl disable --now stocks-dashboard.service 2>/dev/null || true
    sudo rm -f "$UNIT"
    sudo systemctl daemon-reload
    echo -e "${GREEN}Removed. data/stocks.db is left in place.${NC}"
    exit 0
fi

if [ ! -x "$REPO/.venv/bin/gunicorn" ] || ! "$REPO/.venv/bin/python3" -c "import dash, dash_bootstrap_components" 2>/dev/null; then
    echo -e "${YELLOW}gunicorn or Dash is missing from the venv. Run the dependencies step first:${NC}"
    echo "  uv sync --locked --extra grid --extra stocks"
    exit 1
fi

if ! command -v tailscale > /dev/null; then
    echo -e "${YELLOW}Tailscale is not installed. Run scripts/web/deploy/install_web.sh first.${NC}"
    exit 1
fi

echo -e "${BLUE}This will install the stocks dashboard service for user '$RUN_USER'${NC}"
echo "  repo: $REPO"
echo "  listens on 127.0.0.1:$PORT, published to the tailnet on https port $PORT"
read -p "Proceed? (y/n) " -n 1 -r
echo ""
[[ $REPLY =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 1; }

mkdir -p "$REPO/data" "$REPO/logs"
sed -e "s#__USER__#$RUN_USER#g" -e "s#__REPO__#$REPO#g" "$HERE/stocks-dashboard.service" | sudo tee "$UNIT" > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now stocks-dashboard.service
sudo systemctl restart stocks-dashboard.service

sleep 3
if ! curl -fsS -o /dev/null "http://127.0.0.1:$PORT/"; then
    echo -e "${YELLOW}The dashboard did not answer on 127.0.0.1:$PORT. See: tail -n 40 $REPO/logs/stocks-dashboard.log${NC}"
    exit 1
fi

if ! sudo tailscale serve --bg --https=$PORT "http://127.0.0.1:$PORT"; then
    echo -e "${YELLOW}Tailscale Serve is not enabled yet. Open the link above, enable it, then run this again.${NC}"
    exit 1
fi
tailscale serve status

echo ""
echo -e "${GREEN}Done.${NC} Open the https://...ts.net:$PORT address above on a device with Tailscale on."
echo "Survives a reboot: the service and the Serve setting both start by themselves."
