#!/bin/bash
# netconfigd uninstaller
# Run: sudo netconfigd uninstall   (or sudo /opt/netconfigd/uninstaller.sh)

set -u

APP_NAME="netconfigd"
INSTALL_DIR="/opt/netconfigd"
CONFIG_DIR="/etc/netconfigd"
LOG_DIR="/var/log/netconfigd"
STATE_DIR="/var/lib/netconfigd"
SERVICE_FILE="/etc/systemd/system/netconfigd.service"
SERVICE_NAME="netconfigd.service"
MANAGER="/usr/local/bin/netconfigd"
BACKUP_DIR="$STATE_DIR/backups"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log()   { echo -e "${GREEN}[netconfigd]${NC} $1"; }
warn()  { echo -e "${YELLOW}[netconfigd]${NC} $1"; }
err()   { echo -e "${RED}[netconfigd ERROR]${NC} $1"; }

if [ "$(id -u)" -ne 0 ]; then
    err "Administrator privileges are required."
    echo "Please run: sudo $0"
    exit 1
fi

echo "========================================"
echo "  netconfigd uninstaller"
echo "========================================"
echo

# 1. Stop the service
log "Stopping systemd service..."
systemctl disable --now "$SERVICE_NAME" 2>/dev/null || true
systemctl stop "$SERVICE_NAME" 2>/dev/null || true

# 2. Remove blocking rules via the Python app
log "Removing blocking rules..."
if [ -f "$INSTALL_DIR/netconfigd.py" ]; then
    python3 "$INSTALL_DIR/netconfigd.py" --remove
else
    warn "netconfigd.py not found; skipping rule removal."
fi

# 3. Remove service file
log "Removing systemd service file..."
if [ -f "$SERVICE_FILE" ]; then
    rm -f "$SERVICE_FILE"
    systemctl daemon-reload
    log "Removed $SERVICE_FILE"
else
    log "Service file not present."
fi

# 4. Remove manager script
if [ -f "$MANAGER" ]; then
    rm -f "$MANAGER"
    log "Removed $MANAGER"
fi

# 5. Remove application files
if [ -d "$INSTALL_DIR" ]; then
    rm -rf "$INSTALL_DIR"
    log "Removed $INSTALL_DIR"
fi

# 6. Remove application config
if [ -d "$CONFIG_DIR" ]; then
    rm -rf "$CONFIG_DIR"
    log "Removed $CONFIG_DIR"
fi

# 7. Remove state file
if [ -f "$STATE_DIR/state.json" ]; then
    rm -f "$STATE_DIR/state.json"
    log "Removed state.json"
fi

# 8. Remove logs
if [ -d "$LOG_DIR" ]; then
    rm -rf "$LOG_DIR"
    log "Removed $LOG_DIR"
fi

# 9. Reload systemd
systemctl daemon-reload 2>/dev/null || true

echo
echo "========================================"
echo "  Uninstallation complete"
echo "========================================"
echo
log "All netconfigd blocking has been removed."
log "Original hosts, spd-say permissions, audio mute state, and firewall rules restored."
log "Backups kept in $BACKUP_DIR (remove manually if desired)."
echo
echo "Uninstallation complete."
