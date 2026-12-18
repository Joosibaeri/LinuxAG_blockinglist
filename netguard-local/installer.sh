#!/bin/bash
# netguard-local installer
# Run: cd ~/Downloads/netguard-local && chmod +x installer.sh && ./installer.sh

set -u

APP_NAME="netguard-local"
INSTALL_DIR="/opt/netguard-local"
CONFIG_DIR="/etc/netguard-local"
LOG_DIR="/var/log/netguard-local"
STATE_DIR="/var/lib/netguard-local"
SERVICE_FILE="/etc/systemd/system/netguard-local.service"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

log()   { echo -e "${GREEN}[netguard-local]${NC} $1"; }
warn()  { echo -e "${YELLOW}[netguard-local]${NC} $1"; }
err()   { echo -e "${RED}[netguard-local ERROR]${NC} $1"; }

require_root() {
    if [ "$(id -u)" -ne 0 ]; then
        err "Administrator privileges are required."
        echo "Please run: sudo $0"
        exit 1
    fi
}

echo "========================================"
echo "  netguard-local installer"
echo "========================================"
echo

# 1. Detect Linux Mint
if grep -qi "linux mint" /etc/os-release 2>/dev/null; then
    log "Linux Mint detected."
else
    warn "This installer is designed for Linux Mint. Continuing anyway."
fi

# 2. Check Python 3
if ! command -v python3 >/dev/null 2>&1; then
    err "Python 3 is not installed. Installing python3..."
    if command -v apt-get >/dev/null 2>&1; then
        apt-get update -y && apt-get install -y python3
    else
        err "Cannot install Python 3 automatically."
        exit 1
    fi
fi
log "Python 3 available: $(python3 --version)"

# 3. Check for service conflict
if [ -f "$SERVICE_FILE" ]; then
    err "A conflicting service already exists: $SERVICE_FILE"
    err "Aborting installation to avoid interference with existing services."
    exit 1
fi

# 4. Request administrator privileges
if [ "$(id -u)" -ne 0 ]; then
    warn "Requesting administrator privileges..."
    exec sudo "$0" "$@"
fi

require_root

# 5. Install dependencies (only what's needed; mostly stdlib)
log "Checking Python dependencies..."
if [ -f "$SCRIPT_DIR/requirements.txt" ]; then
    if [ -s "$SCRIPT_DIR/requirements.txt" ]; then
        pip3 install -r "$SCRIPT_DIR/requirements.txt" 2>/dev/null || \
            warn "Some pip dependencies could not be installed (non-fatal)."
    fi
fi

# 6. Create directories
log "Creating installation directories..."
mkdir -p "$INSTALL_DIR" "$CONFIG_DIR" "$LOG_DIR" "$STATE_DIR" /var/lib/netguard-local/backups

# 7. Install application files
log "Installing application files..."
cp "$SCRIPT_DIR/netguard.py" "$INSTALL_DIR/netguard.py"
chmod 755 "$INSTALL_DIR/netguard.py"

if [ -f "$SCRIPT_DIR/config.json" ] && [ ! -f "$CONFIG_DIR/config.json" ]; then
    cp "$SCRIPT_DIR/config.json" "$CONFIG_DIR/config.json"
    log "Installed config.json"
fi

cp "$SCRIPT_DIR/uninstaller.sh" "$INSTALL_DIR/uninstaller.sh"
chmod 755 "$INSTALL_DIR/uninstaller.sh"

# 8. Install systemd service
log "Installing systemd service..."
cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=netguard-local Network Restriction Service
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/python3 $INSTALL_DIR/netguard.py --apply
ExecStop=/usr/bin/python3 $INSTALL_DIR/netguard.py --remove
WorkingDirectory=$INSTALL_DIR
User=root
Group=root
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
chmod 644 "$SERVICE_FILE"

# 9. Install manager script
log "Installing management command..."
cat > /usr/local/bin/netguard-local <<'MANAGER'
#!/bin/bash
set -e
INSTALL_DIR="/opt/netguard-local"
SERVICE="netguard-local.service"

case "$1" in
  enable)
    sudo systemctl enable --now "$SERVICE"
    sudo python3 "$INSTALL_DIR/netguard.py" --apply
    echo "netguard-local enabled and blocking applied."
    ;;
  disable)
    sudo systemctl disable --now "$SERVICE" 2>/dev/null || true
    sudo python3 "$INSTALL_DIR/netguard.py" --remove
    echo "netguard-local disabled and blocking removed."
    ;;
  status)
    echo "--- netguard-local status ---"
    systemctl is-active "$SERVICE" 2>/dev/null || echo "service: inactive"
    systemctl is-enabled "$SERVICE" 2>/dev/null || echo "service: not enabled"
    sudo python3 "$INSTALL_DIR/netguard.py" --check
    ;;
  test)
    sudo python3 "$INSTALL_DIR/netguard.py" --test
    ;;
  restart)
    sudo systemctl restart "$SERVICE" 2>/dev/null || true
    sudo python3 "$INSTALL_DIR/netguard.py" --apply
    echo "netguard-local restarted."
    ;;
  uninstall)
    sudo "$INSTALL_DIR/uninstaller.sh"
    ;;
  menu)
    sudo python3 "$INSTALL_DIR/netguard.py" --menu
    ;;
  *)
    echo "Usage: sudo netguard-local {enable|disable|status|test|restart|uninstall|menu}"
    exit 1
    ;;
esac
MANAGER
chmod 755 /usr/local/bin/netguard-local

# 10. Reload systemd
log "Reloading systemd..."
systemctl daemon-reload

# 11. Apply blocking rules
log "Applying blocking rules..."
python3 "$INSTALL_DIR/netguard.py" --apply

# 12. Enable service at boot
log "Enabling automatic startup..."
systemctl enable --now netguard-local.service 2>/dev/null || true

# 13. Verification report
echo
echo "========================================"
echo "  Installation report"
echo "========================================"
echo
log "Application: $INSTALL_DIR"
log "Config: $CONFIG_DIR/config.json"
log "Logs: $LOG_DIR/netguard.log"
log "State: $STATE_DIR/state.json"
log "Service: netguard-local.service"
log "Manager: sudo netguard-local <command>"
echo
echo "Blocked websites: youtube.com, myinstants.com, poki.com (+ subdomains)"
echo "Blocked: Roblox game connections (hosts + firewall)"
echo "Restricted: spd-say execution for ordinary users"
echo
echo "To manage:   sudo netguard-local status"
echo "To test:     sudo netguard-local test"
echo "To uninstall: sudo netguard-local uninstall"
echo
echo "Installation complete."
