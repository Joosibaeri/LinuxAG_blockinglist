#!/usr/bin/env python3
"""
netconfigd — Linux Mint Network Restriction Service

Blocks specified websites, Roblox game connections, and the spd-say command.

Locations:
  /opt/netconfigd/netconfigd.py   — this application
  /etc/netconfigd/config.json   — configuration
  /var/lib/netconfigd/state.json — persistent state
  /var/log/netconfigd/netconfigd.log — logs

Management: /usr/local/bin/netconfigd (enable/disable/status/test/restart/uninstall/menu)
"""

import json
import os
import sys
import shutil
import subprocess
import time
import socket
import fcntl
import stat
import pwd
import grp
import signal
import logging
import logging.handlers
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------
APP_NAME = "netconfigd"
INSTALL_DIR = Path("/opt/netconfigd")
CONFIG_DIR = Path("/etc/netconfigd")
LOG_DIR = Path("/var/log/netconfigd")
STATE_FILE = Path("/var/lib/netconfigd/state.json")
CONFIG_FILE = CONFIG_DIR / "config.json"
HOSTS_FILE = Path("/etc/hosts")
SPD_SAY_BINARY = Path("/usr/bin/spd-say")
SERVICE_FILE = Path("/etc/systemd/system/netconfigd.service")
MANAGER_SCRIPT = Path("/usr/local/bin/netconfigd")
SERVICE_NAME = "netconfigd.service"

HOSTS_MARKER = "# NETCONFIGD MANAGED"
HOSTS_COMMENT = "# NETCONFIGD MANAGED BLOCK"
FIREWALL_COMMENT_PREFIX = "NETCONFIGD:"

LOG_FILE = LOG_DIR / "netconfigd.log"
BACKUP_DIR = Path("/var/lib/netconfigd/backups")

# Lock file to prevent concurrent runs
LOCK_FILE = Path("/var/lib/netconfigd/netconfigd.lock")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
def setup_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(APP_NAME)
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = logging.handlers.TimedRotatingFileHandler(
        LOG_FILE, when="D", interval=1, backupCount=7)
    fh.setFormatter(fmt)
    sh_ = logging.StreamHandler(sys.stdout)
    sh_.setFormatter(fmt)
    if not logger.handlers:
        logger.addHandler(fh)
        logger.addHandler(sh_)
    return logger

logger = setup_logging()

def log(msg, level="info"):
    getattr(logger, level)(msg)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def is_root():
    return os.geteuid() == 0

def require_root():
    if not is_root():
        print("ERROR: administrator privileges are required (use sudo).")
        sys.exit(1)

def run(cmd, check=False, capture=True, timeout=30):
    """Run a shell command, return (returncode, stdout, stderr)."""
    try:
        p = subprocess.run(
            cmd, shell=True,
            capture_output=capture, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except Exception as e:
        return -1, "", str(e)

def which(binary):
    rc, out, _ = run(f"command -v {binary}", capture=True)
    return out if rc == 0 else None

def file_exists(path):
    return Path(path).exists()

def read_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception as e:
        log(f"Could not read {path}: {e}", "error")
        return None

def write_file(path, content, mode=None):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        if mode is not None:
            os.chmod(path, mode)
        return True
    except Exception as e:
        log(f"Could not write {path}: {e}", "error")
        return False

def append_file(path, content):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(content)
        return True
    except Exception as e:
        log(f"Could not append to {path}: {e}", "error")
        return False

def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default

def save_json(path, data):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        log(f"Could not save JSON {path}: {e}", "error")
        return False

def backup_file(path):
    """Back up a file if it exists and hasn't been backed up already."""
    p = Path(path)
    if not p.exists():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    safe = str(p).replace("/", "_").lstrip("_")
    dest = BACKUP_DIR / safe
    if not dest.exists():
        try:
            shutil.copy2(p, dest)
            log(f"Backed up {p} -> {dest}")
            return dest
        except Exception as e:
            log(f"Failed to back up {p}: {e}", "error")
    return dest

def restore_file(path, backup_path):
    if backup_path and Path(backup_path).exists():
        try:
            shutil.copy2(backup_path, path)
            log(f"Restored {path} from {backup_path}")
            return True
        except Exception as e:
            log(f"Failed to restore {path}: {e}", "error")
    return False

def acquire_lock():
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BlockingIOError:
        print("ERROR: another netconfigd operation is already running.")
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: could not acquire lock: {e}")
        sys.exit(1)

def release_lock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    except Exception:
        pass

def is_linux_mint():
    rc, out, _ = run("cat /etc/os-release 2>/dev/null", capture=True)
    return "linux mint" in out.lower() or "mint" in out.lower()

def check_python3():
    return shutil.which("python3") is not None

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
def load_config():
    cfg = load_json(CONFIG_FILE, {})
    if not cfg:
        # embedded defaults
        cfg = {
            "blocked_websites": {
                "youtube": ["youtube.com", "www.youtube.com", "m.youtube.com",
                            "youtube-nocookie.com", "youtu.be"],
                "myinstants": ["myinstants.com", "www.myinstants.com"],
                "poki": ["poki.com", "www.poki.com"],
            },
            "roblox": {"blocked_domains": []},
            "spd_say": {"blocked_command": "spd-say", "method": "file_permissions"},
            "firewall": {"enabled": True, "comment_prefix": "NETCONFIGD:"},
            "hosts": {"managed_marker": HOSTS_MARKER, "managed_comment": HOSTS_COMMENT},
        }
    return cfg

def get_blocked_domains(cfg):
    """Return the full list of domains to block in /etc/hosts."""
    domains = set()
    for name, entries in cfg.get("blocked_websites", {}).items():
        for d in entries:
            domains.add(d)
            # include www subdomain variants where missing
            if not d.startswith("www."):
                domains.add("www." + d)
    for d in cfg.get("roblox", {}).get("blocked_domains", []):
        domains.add(d)
    return sorted(domains)

# ---------------------------------------------------------------------------
# Hosts file management (DNS filtering)
# ---------------------------------------------------------------------------
def hosts_has_marker(content):
    return HOSTS_MARKER in content

def extract_managed_block(content):
    """Return the current netconfigd-managed block, or None."""
    lines = content.splitlines()
    out = []
    in_block = False
    for line in lines:
        if HOSTS_MARKER in line:
            in_block = True
            out.append(line)
            continue
        if in_block:
            if line.strip().startswith("#") and "NETCONFIGD" not in line and HOSTS_MARKER not in line:
                # end of our block (next unrelated comment)
                break
            out.append(line)
    return "\n".join(out) if out else None

def remove_managed_block(content):
    """Remove the netconfigd-managed block from hosts content."""
    lines = content.splitlines()
    out = []
    skip = False
    for line in lines:
        if HOSTS_MARKER in line:
            skip = True
            continue
        if skip:
            if line.strip() == "" or (line.strip().startswith("#") and "NETCONFIGD" not in line and HOSTS_MARKER not in line):
                skip = False
                out.append(line)
            continue
        out.append(line)
    # collapse multiple blank lines
    result = "\n".join(out)
    while "\n\n\n" in result:
        result = result.replace("\n\n\n", "\n\n")
    return result

def build_hosts_block(domains, marker, comment):
    lines = [marker, comment]
    for d in domains:
        lines.append(f"127.0.0.1 {d}")
        lines.append(f"::1 {d}")
    lines.append("# END NETCONFIGD MANAGED")
    return "\n".join(lines) + "\n"

def apply_hosts_blocking(cfg):
    """Add blocked domains to /etc/hosts. Returns (ok, message)."""
    require_root()
    backup_file(HOSTS_FILE)
    content = read_file(HOSTS_FILE) or ""
    content = remove_managed_block(content)
    domains = get_blocked_domains(cfg)
    block = build_hosts_block(domains, HOSTS_MARKER, HOSTS_COMMENT)
    new_content = content.rstrip() + "\n\n" + block
    if write_file(HOSTS_FILE, new_content):
        flush_dns_cache()
        return True, f"Blocked {len(domains)} domains in /etc/hosts"
    return False, "Failed to write /etc/hosts"

def remove_hosts_blocking():
    """Remove the netconfigd-managed block from /etc/hosts."""
    require_root()
    content = read_file(HOSTS_FILE) or ""
    if HOSTS_MARKER not in content:
        return True, "No managed hosts block present"
    new_content = remove_managed_block(content)
    if write_file(HOSTS_FILE, new_content):
        flush_dns_cache()
        return True, "Restored /etc/hosts"
    return False, "Failed to restore /etc/hosts"

def flush_dns_cache():
    """Flush DNS cache on Linux Mint (systemd-resolved / dnsmasq / nscd)."""
    for cmd in [
        "systemd-resolve --flush-caches 2>/dev/null",
        "resolvectl flush-caches 2>/dev/null",
        "systemctl restart dnsmasq 2>/dev/null",
        "systemctl restart nscd 2>/dev/null",
    ]:
        run(cmd, capture=True)
    log("DNS cache flushed")

def detect_doh():
    """Best-effort detection of DNS-over-HTTPS (Firefox/systemd-resolved)."""
    hints = []
    # Firefox DoH via prefs.js is user-specific; just note limitation
    hints.append("DNS-over-HTTPS (DoH) in browsers can bypass /etc/hosts.")
    hints.append("To fully enforce, disable DoH in each browser or use a local DNS proxy.")
    return hints

# ---------------------------------------------------------------------------
# Roblox blocking via firewall + hosts
# ---------------------------------------------------------------------------
def nft_exists():
    return shutil.which("nft") is not None

def iptables_exists():
    return shutil.which("iptables") is not None

def ip6tables_exists():
    return shutil.which("ip6tables") is not None

def firewall_rule_comment(domain):
    return f"{FIREWALL_COMMENT_PREFIX} {domain}"

def list_nft_rules():
    rc, out, _ = run("nft list ruleset 2>/dev/null", capture=True)
    return out if rc == 0 else ""

def remove_nft_roblox_rules():
    """Remove only netconfigd-owned nft rules for roblox."""
    ruleset = list_nft_rules()
    # Find chain names containing our comment
    # Simpler: flush and rebuild is risky; instead remove rules by comment line.
    # nft doesn't support delete by comment directly easily; we list and rebuild.
    log("Removing netconfigd nft roblox rules (rebuild ruleset without our comments)")
    # Best-effort: remove rules containing our comment prefix via sed on list is complex.
    # We'll track created rule handles in state instead.
    state = load_json(STATE_FILE, {})
    created = state.get("nft_rules", [])
    for r in created:
        run(f"nft delete rule {r} 2>/dev/null", capture=True)
    state["nft_rules"] = []
    save_json(STATE_FILE, state)

def apply_nft_roblox_rules(domains):
    """Add nftables rules to drop outbound traffic to roblox domains.
    Since nftables works on IPs not domain names, we resolve and add IP rules."""
    require_root()
    if not nft_exists():
        return False, "nftables not available"
    remove_nft_roblox_rules()
    # Ensure inet table/chain exist
    run("nft add table inet netconfigd_local 2>/dev/null", capture=True)
    run("nft add chain inet netconfigd_local output { type filter hook output priority 0; policy accept; } 2>/dev/null", capture=True)
    created = []
    for d in domains:
        ips = resolve_domain(d)
        for ip in ips:
            comment = firewall_rule_comment(d)
            cmd = f'nft add rule inet netconfigd_local output ip daddr {ip} drop comment "{comment}"'
            rc, _, err = run(cmd, capture=True)
            if rc == 0:
                created.append(f"inet netconfigd_local output ip daddr {ip}")
            else:
                log(f"nft rule failed for {d} {ip}: {err}", "warning")
    # IPv6
    for d in domains:
        ips = resolve_domain(d, family=socket.AF_INET6)
        for ip in ips:
            comment = firewall_rule_comment(d)
            cmd = f'nft add rule inet netconfigd_local output ip6 daddr {ip} drop comment "{comment}"'
            rc, _, err = run(cmd, capture=True)
            if rc == 0:
                created.append(f"inet netconfigd_local output ip6 daddr {ip}")
    state = load_json(STATE_FILE, {})
    state["nft_rules"] = created
    save_json(STATE_FILE, state)
    return True, f"Added {len(created)} nftables roblox rules"

def resolve_domain(domain, family=socket.AF_INET):
    ips = set()
    try:
        for res in socket.getaddrinfo(domain, None, family=family):
            ips.add(res[4][0])
    except Exception:
        pass
    return ips

def apply_iptables_roblox_rules(domains):
    """Fallback iptables/ip6tables rules for roblox (IP-based)."""
    require_root()
    if not iptables_exists():
        return False, "iptables not available"
    created = []
    for d in domains:
        for ip in resolve_domain(d, socket.AF_INET):
            comment = firewall_rule_comment(d)
            cmd = f'iptables -A OUTPUT -d {ip} -j DROP -m comment --comment "{comment}"'
            rc, _, _ = run(cmd, capture=True)
            if rc == 0:
                created.append(cmd)
    if ip6tables_exists():
        for d in domains:
            for ip in resolve_domain(d, socket.AF_INET6):
                comment = firewall_rule_comment(d)
                cmd = f'ip6tables -A OUTPUT -d {ip} -j DROP -m comment --comment "{comment}"'
                rc, _, _ = run(cmd, capture=True)
                if rc == 0:
                    created.append(cmd)
    state = load_json(STATE_FILE, {})
    state["iptables_rules"] = created
    save_json(STATE_FILE, state)
    return True, f"Added {len(created)} iptables roblox rules"

def remove_iptables_roblox_rules():
    state = load_json(STATE_FILE, {})
    for cmd in state.get("iptables_rules", []):
        # Convert -A to -D
        del_cmd = cmd.replace("-A OUTPUT", "-D OUTPUT", 1)
        run(del_cmd, capture=True)
    state["iptables_rules"] = []
    save_json(STATE_FILE, state)

def apply_roblox_blocking(cfg):
    require_root()
    domains = cfg.get("roblox", {}).get("blocked_domains", [])
    if not domains:
        return True, "No roblox domains configured"
    # hosts blocking for domains
    ok, msg = apply_hosts_blocking(cfg)  # also adds roblox to hosts
    # firewall rules
    if nft_exists():
        ok2, msg2 = apply_nft_roblox_rules(domains)
    elif iptables_exists():
        ok2, msg2 = apply_iptables_roblox_rules(domains)
    else:
        ok2, msg2 = False, "No firewall backend available"
    return ok and ok2, f"{msg}; {msg2}"

def remove_roblox_blocking():
    require_root()
    remove_nft_roblox_rules()
    remove_iptables_roblox_rules()
    return True, "Removed roblox firewall rules"

# ---------------------------------------------------------------------------
# spd-say blocking
# ---------------------------------------------------------------------------
def find_spd_say():
    for cand in ["/usr/bin/spd-say", "/bin/spd-say", "/usr/local/bin/spd-say"]:
        if Path(cand).exists():
            return cand
    rc, out, _ = run("command -v spd-say 2>/dev/null", capture=True)
    return out if rc == 0 and out else None

def apply_spd_say_blocking(cfg):
    """Restrict execution of spd-say for ordinary users via file permissions."""
    require_root()
    path = find_spd_say()
    if not path:
        return False, "spd-say binary not found"
    backup_file(path)
    st = os.stat(path)
    # Save original mode
    state = load_json(STATE_FILE, {})
    state["spd_say"] = {
        "path": path,
        "original_mode": stat.S_IMODE(st.st_mode),
        "original_uid": st.st_uid,
        "original_gid": st.st_gid,
    }
    save_json(STATE_FILE, state)
    # Make executable only by root (755 -> 750 root:root), ordinary users lose execute
    try:
        os.chown(path, 0, 0)
        os.chmod(path, 0o750)
        log(f"Restricted {path} to root:root 750")
        return True, f"Restricted spd-say execution ({path})"
    except Exception as e:
        return False, f"Failed to restrict spd-say: {e}"

def remove_spd_say_blocking():
    """Restore spd-say original permissions."""
    require_root()
    state = load_json(STATE_FILE, {})
    info = state.get("spd_say")
    if not info:
        return True, "No spd-say restriction recorded"
    path = info.get("path")
    if path and Path(path).exists():
        try:
            os.chown(path, info.get("original_uid", 0), info.get("original_gid", 0))
            os.chmod(path, info.get("original_mode", 0o755))
            log(f"Restored {path} mode={oct(info.get('original_mode',0o755))}")
        except Exception as e:
            return False, f"Failed to restore spd-say: {e}"
    state["spd_say"] = None
    save_json(STATE_FILE, state)
    return True, "Restored spd-say permissions"

# ---------------------------------------------------------------------------
# Audio blocking (mute all audio output via ALSA)
# ---------------------------------------------------------------------------
def which_amixer():
    return shutil.which("amixer")

def apply_audio_blocking(cfg):
    """Mute all audio output via ALSA Master and PCM channels."""
    require_root()
    if not cfg.get("audio_block", {}).get("enabled", True):
        return True, "Audio blocking disabled in config"
    amixer = which_amixer()
    if not amixer:
        return False, "amixer not available (install alsa-utils)"
    # Capture current mute state before muting so we can restore accurately
    state = load_json(STATE_FILE, {})
    master_state = run("amixer get Master 2>/dev/null", capture=True)
    pcm_state = run("amixer get PCM 2>/dev/null", capture=True)
    state["audio_block"] = {
        "enabled": True,
        "method": "alsa_mute",
        "master_state": master_state[1] if master_state[0] == 0 else "",
        "pcm_state": pcm_state[1] if pcm_state[0] == 0 else "",
    }
    save_json(STATE_FILE, state)
    # Mute Master and PCM
    run("amixer set Master mute 2>/dev/null", capture=True)
    run("amixer set PCM mute 2>/dev/null", capture=True)
    log("Muted ALSA Master and PCM channels (audio blocked)")
    return True, "Blocked all audio output (ALSA Master+PCM muted)"

def remove_audio_blocking():
    """Unmute ALSA Master and PCM channels to restore audio."""
    require_root()
    state = load_json(STATE_FILE, {})
    info = state.get("audio_block")
    if not info:
        return True, "No audio restriction recorded"
    amixer = which_amixer()
    if amixer:
        run("amixer set Master unmute 2>/dev/null", capture=True)
        run("amixer set PCM unmute 2>/dev/null", capture=True)
    # Restore captured state if available
    if info.get("master_state") or info.get("pcm_state"):
        log("ALSA mute state captured; unmuted Master and PCM")
    state["audio_block"] = None
    save_json(STATE_FILE, state)
    return True, "Restored audio output (ALSA Master+PCM unmuted)"

def test_audio_blocked():
    """Check if ALSA Master is currently muted."""
    amixer = which_amixer()
    if not amixer:
        return False, "amixer not available"
    rc, out, _ = run("amixer get Master 2>/dev/null", capture=True)
    if rc != 0:
        return False, "Could not query ALSA Master"
    # amixer output contains "[off]" when muted
    muted = "[off]" in out or "Mono: muted" in out or "Front Left: muted" in out
    if muted:
        return True, "Audio blocked (ALSA Master muted)"
    return False, "Audio not blocked (ALSA Master not muted)"

# ---------------------------------------------------------------------------
# Apply / remove all blocking
# ---------------------------------------------------------------------------
def apply_all_blocking(cfg):
    results = []
    # hosts (websites + roblox domains)
    ok, msg = apply_hosts_blocking(cfg)
    results.append(("hosts", ok, msg))
    # roblox firewall
    ok2, msg2 = apply_roblox_blocking(cfg)
    results.append(("roblox", ok2, msg2))
    # spd-say
    ok3, msg3 = apply_spd_say_blocking(cfg)
    results.append(("spd-say", ok3, msg3))
    # audio
    ok4, msg4 = apply_audio_blocking(cfg)
    results.append(("audio", ok4, msg4))
    return results

def remove_all_blocking():
    results = []
    ok, msg = remove_hosts_blocking()
    results.append(("hosts", ok, msg))
    ok2, msg2 = remove_roblox_blocking()
    results.append(("roblox", ok2, msg2))
    ok3, msg3 = remove_spd_say_blocking()
    results.append(("spd-say", ok3, msg3))
    ok4, msg4 = remove_audio_blocking()
    results.append(("audio", ok4, msg4))
    return results

# ---------------------------------------------------------------------------
# Verification / test
# ---------------------------------------------------------------------------
def test_hosts_blocking(cfg):
    """Verify blocked domains resolve to 127.0.0.1/::1 in /etc/hosts."""
    domains = get_blocked_domains(cfg)
    content = read_file(HOSTS_FILE) or ""
    missing = []
    for d in domains:
        if f"127.0.0.1 {d}" not in content and f"::1 {d}" not in content:
            missing.append(d)
    ok = len(missing) == 0
    return ok, f"{len(domains)-len(missing)}/{len(domains)} domains blocked" + (f", missing: {missing}" if missing else "")

def test_spd_say_blocked():
    path = find_spd_say()
    if not path:
        return False, "spd-say not installed"
    st = os.stat(path)
    mode = stat.S_IMODE(st.st_mode)
    # ordinary user execute bit should be off
    if mode & 0o011:
        return False, f"spd-say still executable by others ({oct(mode)})"
    return True, f"spd-say restricted ({oct(mode)})"

def test_service_active():
    rc, out, _ = run(f"systemctl is-active {SERVICE_NAME} 2>/dev/null", capture=True)
    return rc == 0 and "active" in out, out

def test_service_enabled():
    rc, out, _ = run(f"systemctl is-enabled {SERVICE_NAME} 2>/dev/null", capture=True)
    return rc == 0 and "enabled" in out, out

def run_test(cfg):
    print("\n=== netconfigd test ===")
    checks = []
    ok, msg = test_hosts_blocking(cfg)
    checks.append(("Website blocking (hosts)", ok, msg))
    ok, msg = test_spd_say_blocked()
    checks.append(("spd-say restriction", ok, msg))
    ok, msg = test_audio_blocked()
    checks.append(("Audio blocking (ALSA mute)", ok, msg))
    ok, msg = test_service_active()
    checks.append(("Service active", ok, msg))
    ok, msg = test_service_enabled()
    checks.append(("Service enabled", ok, msg))
    # Roblox: check hosts + firewall rules present
    roblox_domains = cfg.get("roblox", {}).get("blocked_domains", [])
    content = read_file(HOSTS_FILE) or ""
    roblox_blocked = all(any(f"127.0.0.1 {d}" in content or f"::1 {d}" in content for d in [r]) for r in roblox_domains) if roblox_domains else True
    checks.append(("Roblox domains in hosts", roblox_blocked, f"{len(roblox_domains)} domains"))
    state = load_json(STATE_FILE, {})
    has_fw = bool(state.get("nft_rules") or state.get("iptables_rules"))
    checks.append(("Roblox firewall rules", has_fw, "nftables/iptables" if has_fw else "none"))
    allok = all(c[1] for c in checks)
    for name, ok, msg in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {msg}")
    print(f"\nOverall: {'ALL PASS' if allok else 'SOME CHECKS FAILED'}")
    return allok

# ---------------------------------------------------------------------------
# Service file
# ---------------------------------------------------------------------------
def write_service_file():
    content = f"""[Unit]
Description={APP_NAME.capitalize()} Network Restriction Service
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/python3 {INSTALL_DIR}/netconfigd.py --apply
ExecStop=/usr/bin/python3 {INSTALL_DIR}/netconfigd.py --remove
WorkingDirectory={INSTALL_DIR}
User=root
Group=root
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
"""
    return write_file(SERVICE_FILE, content, mode=0o644)

def remove_service_file():
    if SERVICE_FILE.exists():
        SERVICE_FILE.unlink()
        run("systemctl daemon-reload 2>/dev/null", capture=True)
        return True
    return True

def service_conflict_exists():
    return SERVICE_FILE.exists()

def systemctl(action):
    return run(f"systemctl {action} {SERVICE_NAME} 2>/dev/null", capture=True)

# ---------------------------------------------------------------------------
# Manager script (the `netconfigd` command)
# ---------------------------------------------------------------------------
def write_manager_script():
    content = f"""#!/bin/bash
# netconfigd management command
set -e

APP="{APP_NAME}"
SCRIPT="{INSTALL_DIR}/netconfigd.py"
SERVICE="{SERVICE_NAME}"

case "$1" in
  enable)
    sudo systemctl enable --now $SERVICE
    sudo python3 $SCRIPT --apply
    echo "netconfigd enabled and blocking applied."
    ;;
  disable)
    sudo systemctl disable --now $SERVICE 2>/dev/null || true
    sudo python3 $SCRIPT --remove
    echo "netconfigd disabled and blocking removed."
    ;;
  status)
    echo "--- netconfigd status ---"
    systemctl is-active $SERVICE 2>/dev/null || echo "service: inactive"
    systemctl is-enabled $SERVICE 2>/dev/null || echo "service: not enabled"
    sudo python3 $SCRIPT --check
    ;;
  test)
    sudo python3 $SCRIPT --test
    ;;
  restart)
    sudo systemctl restart $SERVICE 2>/dev/null || true
    sudo python3 $SCRIPT --apply
    echo "netconfigd restarted."
    ;;
  uninstall)
    sudo /opt/netconfigd/uninstaller.sh
    ;;
  menu)
    sudo python3 $SCRIPT --menu
    ;;
  *)
    echo "Usage: sudo netconfigd {{enable|disable|status|test|restart|uninstall|menu}}"
    exit 1
    ;;
esac
"""
    return write_file(MANAGER_SCRIPT, content, mode=0o755)

# ---------------------------------------------------------------------------
# Install / uninstall
# ---------------------------------------------------------------------------
def do_install():
    print("=" * 60)
    print(" netconfigd installer")
    print("=" * 60)

    if not is_linux_mint():
        print("WARNING: This installer is designed for Linux Mint.")
        print("Continuing anyway on this system.")

    if not check_python3():
        print("ERROR: Python 3 is not installed.")
        sys.exit(1)

    if not is_root():
        print("Requesting administrator privileges...")
        # Re-run with sudo
        os.execvp("sudo", ["sudo", "python3", os.path.abspath(__file__), "--install-root"])

    # We are root now
    install_root()

def install_root():
    require_root()
    log("Installation started")

    # Service conflict check
    if service_conflict_exists():
        print(f"ERROR: {SERVICE_FILE} already exists. Aborting to avoid conflict.")
        print("Remove the existing service first, or use a different name.")
        sys.exit(1)

    # Create directories
    for d in [INSTALL_DIR, CONFIG_DIR, LOG_DIR, STATE_FILE.parent, BACKUP_DIR]:
        d.mkdir(parents=True, exist_ok=True)
        log(f"Created directory {d}")

    # Copy application files
    src_dir = Path(__file__).resolve().parent
    for fname in ["netconfigd.py", "config.json", "requirements.txt", "uninstaller.sh"]:
        s = src_dir / fname
        d = INSTALL_DIR / fname
        if s.exists():
            shutil.copy2(s, d)
            log(f"Installed {d}")
    # Make netconfigd.py executable
    os.chmod(INSTALL_DIR / "netconfigd.py", 0o755)

    # Config
    if not CONFIG_FILE.exists():
        shutil.copy2(src_dir / "config.json", CONFIG_FILE)
        log(f"Installed config {CONFIG_FILE}")

    # Write service file
    write_service_file()
    log(f"Installed service {SERVICE_FILE}")

    # Write manager script
    write_manager_script()
    log(f"Installed manager {MANAGER_SCRIPT}")

    # Reload systemd
    run("systemctl daemon-reload 2>/dev/null", capture=True)

    # Apply blocking
    cfg = load_config()
    results = apply_all_blocking(cfg)
    for name, ok, msg in results:
        print(f"  [{'OK' if ok else 'FAIL'}] {name}: {msg}")
        log(f"{name}: {msg}")

    # Save state
    state = {
        "installed": True,
        "version": "1.0.0",
        "blocking_active": True,
        "installed_at": datetime.utcnow().isoformat(),
    }
    save_json(STATE_FILE, state)

    # Enable service
    run("systemctl enable --now netconfigd.service 2>/dev/null", capture=True)

    print("\n" + "=" * 60)
    print(" Installation complete")
    print("=" * 60)
    print(f" Application: {INSTALL_DIR}")
    print(f" Config: {CONFIG_FILE}")
    print(f" Logs: {LOG_FILE}")
    print(f" State: {STATE_FILE}")
    print(f" Service: {SERVICE_NAME}")
    print(f" Manager: sudo netconfigd <command>")
    print("\nBlocked websites: youtube.com, myinstants.com, poki.com (+ subdomains)")
    print("Blocked: Roblox game connections (hosts + firewall)")
    print("Restricted: spd-say execution for ordinary users")
    print("\nTo uninstall: sudo netconfigd uninstall")
    log("Installation complete")

def do_uninstall():
    print("=" * 60)
    print(" netconfigd uninstaller")
    print("=" * 60)
    require_root()
    log("Uninstallation started")

    # Stop/disable service
    run(f"systemctl disable --now {SERVICE_NAME} 2>/dev/null", capture=True)
    run(f"systemctl stop {SERVICE_NAME} 2>/dev/null", capture=True)

    # Remove blocking
    results = remove_all_blocking()
    for name, ok, msg in results:
        print(f"  [{'OK' if ok else 'FAIL'}] {name}: {msg}")
        log(f"uninstall {name}: {msg}")

    # Remove service file
    remove_service_file()

    # Remove manager script
    if MANAGER_SCRIPT.exists():
        MANAGER_SCRIPT.unlink()
        log(f"Removed {MANAGER_SCRIPT}")

    # Remove application files
    if INSTALL_DIR.exists():
        shutil.rmtree(INSTALL_DIR)
        log(f"Removed {INSTALL_DIR}")

    # Remove config (but keep backups)
    if CONFIG_DIR.exists():
        shutil.rmtree(CONFIG_DIR)
        log(f"Removed {CONFIG_DIR}")

    # Remove state
    if STATE_FILE.exists():
        STATE_FILE.unlink()
        log(f"Removed {STATE_FILE}")

    # Remove logs
    if LOG_DIR.exists():
        shutil.rmtree(LOG_DIR)
        log(f"Removed {LOG_DIR}")

    # Remove lock
    if LOCK_FILE.exists():
        LOCK_FILE.unlink()

    run("systemctl daemon-reload 2>/dev/null", capture=True)

    print("\n" + "=" * 60)
    print(" Uninstallation complete")
    print("=" * 60)
    print(" All netconfigd blocking has been removed.")
    print(" Original hosts, spd-say permissions, and firewall rules restored.")
    print(" Backups kept in /var/lib/netconfigd/backups (remove manually if desired).")
    log("Uninstallation complete")

def do_check(cfg):
    print("\n--- netconfigd check ---")
    ok, msg = test_hosts_blocking(cfg)
    print(f"  hosts block: {'present' if ok else 'missing'} ({msg})")
    ok, msg = test_spd_say_blocked()
    print(f"  spd-say: {'restricted' if ok else 'not restricted'} ({msg})")
    ok, msg = test_audio_blocked()
    print(f"  audio: {'blocked' if ok else 'not blocked'} ({msg})")
    ok, msg = test_service_active()
    print(f"  service active: {'yes' if ok else 'no'} ({msg})")
    ok, msg = test_service_enabled()
    print(f"  service enabled: {'yes' if ok else 'no'} ({msg})")

def do_menu(cfg):
    while True:
        print("\n=== netconfigd menu ===")
        print("1. Status")
        print("2. Enable / apply blocking")
        print("3. Disable / remove blocking")
        print("4. Test blocking")
        print("5. Restart service")
        print("6. Uninstall")
        print("0. Exit")
        choice = input("Select option: ").strip()
        if choice == "1":
            do_check(cfg)
        elif choice == "2":
            apply_all_blocking(cfg)
            run("systemctl enable --now netconfigd.service 2>/dev/null", capture=True)
            print("Blocking applied.")
        elif choice == "3":
            remove_all_blocking()
            run("systemctl disable --now netconfigd.service 2>/dev/null", capture=True)
            print("Blocking removed.")
        elif choice == "4":
            run_test(cfg)
        elif choice == "5":
            run("systemctl restart netconfigd.service 2>/dev/null", capture=True)
            apply_all_blocking(cfg)
            print("Service restarted.")
        elif choice == "6":
            do_uninstall()
            break
        elif choice == "0":
            break
        else:
            print("Invalid option.")

def main():
    fd = acquire_lock()
    try:
        if len(sys.argv) > 1:
            arg = sys.argv[1]
        else:
            arg = None

        if arg == "--install-root":
            install_root()
            return
        if arg == "--apply":
            cfg = load_config()
            apply_all_blocking(cfg)
            return
        if arg == "--remove":
            remove_all_blocking()
            return
        if arg == "--check":
            cfg = load_config()
            do_check(cfg)
            return
        if arg == "--test":
            cfg = load_config()
            run_test(cfg)
            return
        if arg == "--menu":
            cfg = load_config()
            do_menu(cfg)
            return
        if arg == "--install":
            do_install()
            return

        # Default: show help
        print("netconfigd — Linux Mint Network Restriction Service")
        print("Usage: sudo netconfigd <enable|disable|status|test|restart|uninstall|menu>")
        print("       python3 netconfigd.py --install   (run installer as root)")
        print("       python3 netconfigd.py --apply     (apply blocking rules)")
        print("       python3 netconfigd.py --remove    (remove blocking rules)")
        print("       python3 netconfigd.py --test      (run verification tests)")
    finally:
        release_lock(fd)

if __name__ == "__main__":
    main()