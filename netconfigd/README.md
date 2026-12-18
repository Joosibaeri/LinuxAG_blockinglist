# netconfigd — Linux Mint Network Restriction Service

A locally-installed, fully reversible Python application that blocks specified
websites, Roblox game connections, the `spd-say` command, and all audio output
on Linux Mint.

## Files

- `netconfigd.py`   — Main Python application
- `installer.sh`  — Installation script
- `uninstaller.sh` — Uninstallation script
- `config.json`   — Application configuration
- `requirements.txt` — Python dependencies
- `README.md` — This file

## Quick install

```bash
cd ~/Downloads/netconfigd
chmod +x installer.sh
./installer.sh
```

## Management commands

```bash
sudo netconfigd enable
sudo netconfigd disable
sudo netconfigd status
sudo netconfigd test
sudo netconfigd restart
sudo netconfigd uninstall
```

Or run `sudo netconfigd menu` for an interactive terminal menu.

## Locations

- Application: `/opt/netconfigd/`
- Config: `/etc/netconfigd/config.json`
- State: `/var/lib/netconfigd/state.json`
- Logs: `/var/log/netconfigd/netconfigd.log`
- Service: `/etc/systemd/system/netconfigd.service`

## Safety & reversibility

- Backs up original `/etc/hosts`, `spd-say` permissions, audio mute state, and firewall rules.
- Only modifies rules created by this application (unique markers).
- Fully reversible via `sudo netconfigd uninstall`.
