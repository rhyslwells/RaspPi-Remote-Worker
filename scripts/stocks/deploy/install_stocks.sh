#!/bin/bash

# Stocks collector - install or remove the systemd timers on the Pi.
# Run from the repo on the Pi, as the normal user (it asks for sudo):
#   bash scripts/stocks/deploy/install_stocks.sh              # install and enable (asks first)
#   bash scripts/stocks/deploy/install_stocks.sh --yes        # same, no prompt (unattended)
#   bash scripts/stocks/deploy/install_stocks.sh --uninstall  # stop and remove
#
# The unit files in this folder use __USER__ and __REPO__ placeholders; they are
# filled in from the current user and the location of this checkout.

set -e

GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
NC='\033[0m'

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"
RUN_USER="$(id -un)"
UNIT_DIR=/etc/systemd/system
TIMERS="stocks-nightly stocks-backup stocks-prune stocks-notify"
OLD_TIMERS="stocks-fetch stocks-forecast"  # replaced by stocks-nightly in 0.22.0

if [ "$EUID" -eq 0 ]; then
    echo -e "${YELLOW}Run as the normal user, not root (the script uses sudo itself).${NC}"
    exit 1
fi

ASSUME_YES=""
UNINSTALL=""
for arg in "$@"; do
    case "$arg" in
        --yes|-y) ASSUME_YES=1 ;;
        --uninstall) UNINSTALL=1 ;;
        *) echo -e "${YELLOW}Unknown argument: $arg${NC}"; exit 1 ;;
    esac
done

if [ -n "$UNINSTALL" ]; then
    echo -e "${BLUE}Removing stocks timers...${NC}"
    for t in $TIMERS $OLD_TIMERS; do
        sudo systemctl disable --now "$t.timer" 2>/dev/null || true
        sudo rm -f "$UNIT_DIR/$t.timer"
    done
    sudo rm -f "$UNIT_DIR/stocks-collector@.service" "$UNIT_DIR/stocks-nightly.service" "$UNIT_DIR/stocks-notify.service" "$UNIT_DIR/stocks-forecast.service"
    sudo systemctl daemon-reload
    echo -e "${GREEN}Removed. data/stocks.db and logs are left in place.${NC}"
    exit 0
fi

if [ ! -x "$REPO/.venv/bin/python3" ]; then
    echo -e "${YELLOW}No virtualenv at $REPO/.venv. Run 'uv sync --extra stocks' first.${NC}"
    exit 1
fi

if ! "$REPO/.venv/bin/python3" -c "import yfinance, pandas" 2>/dev/null; then
    echo -e "${YELLOW}yfinance is not installed in the venv. Run: uv sync --extra stocks${NC}"
    exit 1
fi

TZ_NOW="$(timedatectl show -p Timezone --value 2>/dev/null || true)"
if [ "$TZ_NOW" != "Europe/London" ]; then
    echo -e "${YELLOW}Pi timezone is '${TZ_NOW:-unknown}', not Europe/London.${NC}"
    echo "The timers follow the system timezone. Fix with:"
    echo "  sudo timedatectl set-timezone Europe/London"
    exit 1
fi

echo -e "${BLUE}This will install the stocks collector timers for user '$RUN_USER'${NC}"
echo "  repo: $REPO"
echo "  timers: $TIMERS"
if [ -n "$ASSUME_YES" ]; then
    echo "Proceeding (--yes)."
else
    read -p "Proceed? (y/n) " -n 1 -r
    echo ""
    [[ $REPLY =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 1; }
fi

# Check the OnCalendar expressions parse before touching /etc.
grep -h "^OnCalendar=" "$HERE"/*.timer 2>/dev/null | cut -d= -f2- | while read -r expr; do
    systemd-analyze calendar "$expr" > /dev/null || { echo "Bad OnCalendar: $expr"; exit 1; }
done

mkdir -p "$REPO/data" "$REPO/logs"

render() {  # render <file> -> stdout
    sed -e "s#__USER__#$RUN_USER#g" -e "s#__REPO__#$REPO#g" "$HERE/$1"
}

# Older installs had separate fetch and forecast timers, which could fire together after a boot.
for t in $OLD_TIMERS; do
    if [ -f "$UNIT_DIR/$t.timer" ]; then
        sudo systemctl disable --now "$t.timer" 2>/dev/null || true
        sudo rm -f "$UNIT_DIR/$t.timer"
        echo "Removed old $t.timer (replaced by stocks-nightly.timer)"
    fi
done
sudo rm -f "$UNIT_DIR/stocks-forecast.service"

render "stocks-collector@.service" | sudo tee "$UNIT_DIR/stocks-collector@.service" > /dev/null
render "stocks-nightly.service" | sudo tee "$UNIT_DIR/stocks-nightly.service" > /dev/null
render "stocks-notify.service" | sudo tee "$UNIT_DIR/stocks-notify.service" > /dev/null
for t in $TIMERS; do
    render "$t.timer" | sudo tee "$UNIT_DIR/$t.timer" > /dev/null
done

sudo systemctl daemon-reload
for t in $TIMERS; do
    sudo systemctl enable --now "$t.timer"
done

echo ""
echo -e "${GREEN}Installed.${NC} Next runs:"
systemctl list-timers 'stocks-*' --no-pager
echo ""
echo "Run the nightly update once now (optional):"
echo "  sudo systemctl start stocks-nightly.service"
echo "Logs: journalctl -u stocks-nightly -u 'stocks-collector@*' -n 50   and   $REPO/logs/stocks_collector.log"
