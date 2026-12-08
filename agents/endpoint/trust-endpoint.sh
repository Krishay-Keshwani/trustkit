#!/usr/bin/env bash
# trust-endpoint.sh - READ-ONLY endpoint posture collector for macOS and Linux.
#
# Prints one JSON object matching the trustkit "devices" dataset contract:
#   device_id, email, os, os_version, encrypted, screen_lock, antimalware, firewall,
#   auto_update, last_seen
# Every posture value is true, false or null. null = could not be determined (tool missing,
# no permission, not configured). Values are never guessed to be true.
#
# This script only READS. It never changes settings, services or files.
# Works unprivileged; some probes (ufw, nft, fdesetup) are more complete as root and
# degrade to null otherwise.
#
# Usage:
#   trust-endpoint.sh [--email you@example.com] [--post-url https://portal.example.com] [--pretty]
#   Env: TRUST_ENDPOINT_EMAIL (owner), TRUST_INGEST_SECRET (HMAC key, required with --post-url)
# The record is POSTed as a JSON list with header "X-Trust-Signature: sha256=<hex HMAC of body>".
set -u
set -o pipefail 2>/dev/null || true

EMAIL="${TRUST_ENDPOINT_EMAIL:-}"
POST_URL=""
PRETTY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --email) EMAIL="${2:-}"; shift 2 ;;
    --post-url) POST_URL="${2:-}"; shift 2 ;;
    --pretty) PRETTY=1; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "trust-endpoint: unknown argument $1" >&2; exit 64 ;;
  esac
done

have() { command -v "$1" >/dev/null 2>&1; }
OS_NAME="$(uname -s 2>/dev/null)"

# ------------------------------------------------------------------ helpers
sha256_hex() {   # stdin -> hex digest
  if have sha256sum; then sha256sum | cut -d' ' -f1
  elif have shasum; then shasum -a 256 | cut -d' ' -f1
  elif have openssl; then openssl dgst -sha256 | sed 's/^.*= //'
  else return 1; fi
}

json_bool() { case "$1" in true) printf 'true' ;; false) printf 'false' ;; *) printf 'null' ;; esac; }

json_str() {     # escape \ and " and control chars; empty -> null
  if [ -z "${1:-}" ]; then printf 'null'; return; fi
  local s="$1"
  s="${s//\\/\\\\}"; s="${s//\"/\\\"}"; s="${s//$'\n'/ }"; s="${s//$'\r'/ }"; s="${s//$'\t'/ }"
  printf '"%s"' "$s"
}

lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }

# ------------------------------------------------------------------ macOS
mac_machine_uuid() { ioreg -rd1 -c IOPlatformExpertDevice 2>/dev/null | awk -F'"' '/IOPlatformUUID/{print $4}'; }

mac_encrypted() {
  have fdesetup || { echo null; return; }
  local out; out="$(fdesetup status 2>/dev/null)" || { echo null; return; }
  case "$out" in
    *"FileVault is On"*) echo true ;;
    *"FileVault is Off"*) echo false ;;
    *) echo null ;;
  esac
}

mac_firewall() {
  local fw=/usr/libexec/ApplicationFirewall/socketfilterfw
  [ -x "$fw" ] || { echo null; return; }
  local out; out="$("$fw" --getglobalstate 2>/dev/null)" || { echo null; return; }
  case "$out" in
    *"enabled"*|*"State = 1"*|*"State = 2"*) echo true ;;
    *"disabled"*|*"State = 0"*) echo false ;;
    *) echo null ;;
  esac
}

mac_screen_lock() {
  have defaults || { echo null; return; }
  local ask delay
  # Configuration-profile (MDM) values take precedence; they appear in the same defaults domain.
  ask="$(defaults read com.apple.screensaver askForPassword 2>/dev/null)"
  delay="$(defaults read com.apple.screensaver askForPasswordDelay 2>/dev/null)"
  local idle
  idle="$(defaults -currentHost read com.apple.screensaver idleTime 2>/dev/null)"
  [ -z "$ask" ] && { echo null; return; }
  if [ "$ask" = "1" ] && [ "${delay:-0}" -le 60 ] 2>/dev/null && [ -n "$idle" ] && [ "$idle" -gt 0 ] 2>/dev/null && [ "$idle" -le 900 ] 2>/dev/null; then
    echo true
  elif [ "$ask" = "0" ]; then echo false
  elif [ -n "$idle" ]; then echo false
  else echo null; fi
}

mac_antimalware() {
  # XProtect + MRT/XProtect Remediator are built in; presence of the bundle is the only no-root signal.
  if [ -d /Library/Apple/System/Library/CoreServices/XProtect.bundle ] || \
     [ -d /System/Library/CoreServices/XProtect.bundle ]; then echo true; else echo null; fi
}

mac_auto_update() {
  have softwareupdate || { echo null; return; }
  local out; out="$(softwareupdate --schedule 2>/dev/null)" || { echo null; return; }
  case "$out" in
    *"turned on"*) echo true ;;
    *"turned off"*) echo false ;;
    *) echo null ;;
  esac
}

# ------------------------------------------------------------------ Linux
linux_machine_id() { cat /etc/machine-id 2>/dev/null || cat /var/lib/dbus/machine-id 2>/dev/null; }

linux_os_version() {
  if [ -r /etc/os-release ]; then
    ( . /etc/os-release 2>/dev/null; printf '%s' "${PRETTY_NAME:-${NAME:-linux} ${VERSION_ID:-}}" )
  else uname -sr 2>/dev/null; fi
}

linux_encrypted() {
  # true if the root filesystem sits on a dm-crypt (LUKS) device, false if lsblk shows no crypt
  # layer anywhere, null if lsblk is unavailable.
  have lsblk || { echo null; return; }
  local root_src types
  root_src="$(findmnt -n -o SOURCE / 2>/dev/null)"
  if [ -n "$root_src" ] && [ -b "${root_src%%[*}" ]; then
    types="$(lsblk -s -n -o TYPE "${root_src%%[*}" 2>/dev/null)"
    if [ -n "$types" ]; then
      case "$types" in *crypt*) echo true; return ;; esac
    fi
  fi
  types="$(lsblk -n -o TYPE 2>/dev/null)" || { echo null; return; }
  [ -z "$types" ] && { echo null; return; }
  case "$types" in
    *crypt*) [ -n "$root_src" ] && echo false || echo null ;;   # crypt exists but not under /
    *) echo false ;;
  esac
}

linux_firewall() {
  if have ufw; then
    local s; s="$(ufw status 2>/dev/null)"
    case "$s" in *"Status: active"*) echo true; return ;; *"Status: inactive"*) echo false; return ;; esac
  fi
  if have firewall-cmd; then
    local s; s="$(firewall-cmd --state 2>/dev/null)"
    case "$s" in running) echo true; return ;; esac
  fi
  if have systemctl; then
    systemctl is-active --quiet firewalld 2>/dev/null && { echo true; return; }
    systemctl is-active --quiet ufw 2>/dev/null && { echo true; return; }
    systemctl is-active --quiet nftables 2>/dev/null && { echo true; return; }
  fi
  if have nft; then
    local rules; rules="$(nft list ruleset 2>/dev/null)"
    if [ -n "$rules" ]; then
      case "$rules" in *"hook input"*) echo true; return ;; esac
    fi
  fi
  # Nothing reported active. Only say false if at least one firewall tool exists to ask.
  if have ufw || have firewall-cmd || have nft; then echo false; else echo null; fi
}

linux_screen_lock() {
  have gsettings || { echo null; return; }
  local lock idle
  lock="$(gsettings get org.gnome.desktop.screensaver lock-enabled 2>/dev/null)" || { echo null; return; }
  idle="$(gsettings get org.gnome.desktop.session idle-delay 2>/dev/null)"        # e.g. "uint32 300"
  idle="${idle##* }"
  case "$lock" in
    true)
      if [ -n "$idle" ] && [ "$idle" -gt 0 ] 2>/dev/null && [ "$idle" -le 900 ] 2>/dev/null; then echo true
      elif [ -n "$idle" ] 2>/dev/null; then echo false
      else echo null; fi ;;
    false) echo false ;;
    *) echo null ;;
  esac
}

linux_antimalware() {
  # ClamAV daemon, or a commercial/EDR agent service running. Absence is "false" only when
  # systemctl can enumerate services; otherwise null.
  have systemctl || { echo null; return; }
  local svc
  for svc in clamav-daemon clamd@scan clamd falcon-sensor mdatp sentinelone wazuh-agent sophos-spl; do
    systemctl is-active --quiet "$svc" 2>/dev/null && { echo true; return; }
  done
  echo false
}

linux_auto_update() {
  if have systemctl; then
    systemctl is-enabled --quiet unattended-upgrades 2>/dev/null && { echo true; return; }
    systemctl is-enabled --quiet dnf-automatic.timer 2>/dev/null && { echo true; return; }
    systemctl is-enabled --quiet dnf-automatic-install.timer 2>/dev/null && { echo true; return; }
    systemctl is-enabled --quiet dnf5-automatic.timer 2>/dev/null && { echo true; return; }
  fi
  if [ -r /etc/apt/apt.conf.d/20auto-upgrades ]; then
    grep -Eq 'APT::Periodic::Unattended-Upgrade[[:space:]]+"1"' /etc/apt/apt.conf.d/20auto-upgrades 2>/dev/null && { echo true; return; }
    echo false; return
  fi
  if have unattended-upgrade || [ -f /etc/dnf/automatic.conf ]; then echo false; return; fi
  echo null
}

# ------------------------------------------------------------------ collect
case "$OS_NAME" in
  Darwin)
    OS=macos
    OS_VERSION="$(sw_vers -productVersion 2>/dev/null)"
    RAW_ID="$(mac_machine_uuid)"
    ENCRYPTED="$(mac_encrypted)"; SCREEN_LOCK="$(mac_screen_lock)"; ANTIMALWARE="$(mac_antimalware)"
    FIREWALL="$(mac_firewall)"; AUTO_UPDATE="$(mac_auto_update)" ;;
  Linux)
    OS=linux
    OS_VERSION="$(linux_os_version)"
    RAW_ID="$(linux_machine_id)"
    ENCRYPTED="$(linux_encrypted)"; SCREEN_LOCK="$(linux_screen_lock)"; ANTIMALWARE="$(linux_antimalware)"
    FIREWALL="$(linux_firewall)"; AUTO_UPDATE="$(linux_auto_update)" ;;
  *)
    echo "trust-endpoint: unsupported OS '$OS_NAME' (use trust-endpoint.ps1 on Windows)" >&2
    exit 65 ;;
esac

DEVICE_ID=""
if [ -n "${RAW_ID:-}" ]; then
  # Stable, one-way: hash of the machine id; the raw id/serial is never emitted.
  DEVICE_ID="$(printf 'trust-endpoint/v1:%s' "$(lower "$RAW_ID")" | sha256_hex)"
fi
EMAIL="$(lower "$(printf '%s' "$EMAIL" | tr -d '[:space:]')")"
LAST_SEEN="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

build_json() {   # $1 = 1 for pretty output
  local sep=',' open='{' close='}'
  [ "$1" = 1 ] && { sep=$',\n  '; open=$'{\n  '; close=$'\n}'; }
  printf '%s"device_id": %s%s"email": %s%s"os": "%s"%s"os_version": %s%s"encrypted": %s%s"screen_lock": %s%s"antimalware": %s%s"firewall": %s%s"auto_update": %s%s"last_seen": "%s"%s' \
    "$open" "$(json_str "$DEVICE_ID")" "$sep" "$(json_str "$EMAIL")" "$sep" "$OS" "$sep" "$(json_str "$OS_VERSION")" "$sep" \
    "$(json_bool "$ENCRYPTED")" "$sep" "$(json_bool "$SCREEN_LOCK")" "$sep" "$(json_bool "$ANTIMALWARE")" "$sep" \
    "$(json_bool "$FIREWALL")" "$sep" "$(json_bool "$AUTO_UPDATE")" "$sep" "$LAST_SEEN" "$close"
}
printf '%s\n' "$(build_json "$PRETTY")"

# ------------------------------------------------------------------ optional signed POST
if [ -n "$POST_URL" ]; then
  if [ -z "${TRUST_INGEST_SECRET:-}" ]; then
    echo "trust-endpoint: TRUST_INGEST_SECRET is not set; refusing to send an unsigned record" >&2
    exit 3
  fi
  case "$POST_URL" in
    https://*|http://localhost*|http://127.0.0.1*) ;;
    *) echo "trust-endpoint: post url must be https" >&2; exit 64 ;;
  esac
  case "$POST_URL" in *\?*) echo "trust-endpoint: post url must not carry a query string" >&2; exit 64 ;; esac
  case "$POST_URL" in */api/ingest/*) URL="$POST_URL" ;; *) URL="${POST_URL%/}/api/ingest/endpoint-agent/devices" ;; esac
  have curl && have openssl || { echo "trust-endpoint: curl and openssl are required for --post-url" >&2; exit 69; }
  # Portal expects a JSON list; sign the exact bytes that are sent (compact form).
  COMPACT_BODY="[$(build_json 0)]"
  # Note: openssl takes the HMAC key as an argument, so it is visible in the process list of a
  # multi-user host for the few milliseconds it runs. Run the agent as the device owner/root only.
  SIG="$(printf '%s' "$COMPACT_BODY" | openssl dgst -sha256 -hmac "$TRUST_INGEST_SECRET" 2>/dev/null | sed 's/^.*= //')"
  [ -n "$SIG" ] || { echo "trust-endpoint: could not compute signature" >&2; exit 70; }
  STATUS="$(printf '%s' "$COMPACT_BODY" | curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -X POST \
    -H 'Content-Type: application/json' -H "X-Trust-Signature: sha256=$SIG" --data-binary @- "$URL" 2>/dev/null)" || STATUS=000
  echo "trust-endpoint: POST status=$STATUS bytes=${#COMPACT_BODY}" >&2
  case "$STATUS" in 2*) ;; *) exit 4 ;; esac
fi
