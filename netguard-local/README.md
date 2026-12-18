# netguard-local — Linux Mint Network Restriction Service

A locally-installed, fully reversible Python application that blocks specified
websites, Roblox game connections, and the `spd-say` command on Linux Mint.

## Files

- `netguard.py`   — Main Python application
- `installer.sh`  — Installation script
- `uninstaller.sh` — Uninstallation script
- `config.json`   — Application configuration
- `requirements.txt` — Python dependencies
- `README.md` — This file

## Quick install

```bash
cd ~/Downloads/netguard-local
chmod +x installer.sh
./installer.sh
```

## Management commands

```bash
sudo netguard-local enable
sudo netguard-local disable
sudo netguard-local status
sudo netguard-local test
sudo netguard-local restart
sudo netguard-local uninstall
```

Or run `sudo netguard-local menu` for an interactive terminal menu.

## Locations

- Application: `/opt/netguard-local/`
- Config: `/etc/netguard-local/config.json`
- State: `/var/lib/netguard-local/state.json`
- Logs: `/var/log/netguard-local/netguard.log`
- Service: `/etc/systemd/system/netguard-local.service`

## Safety & reversibility

- Backs up original `/etc/hosts`, `spd-say` permissions, and firewall rules.
- Only modifies rules created by this application (unique markers).
- Fully reversible via `sudo netguard-local uninstall`.
