#!/usr/bin/env bash
# Puts the public copy of DealSkeptic on an Ubuntu server, behind HTTPS.
#
# It follows the "live" branch. GitHub moves that branch only after the tests, the quality gate
# and the container checks pass, so a bad version never gets here. A timer looks for a newer
# version every 30 minutes. No keys and no passwords are stored on the server.
#
#   sudo bash setup.sh             install, or update
#   sudo bash setup.sh --if-new    do nothing if the version has not changed
set -euo pipefail
export HOME="${HOME:-/root}" DEBIAN_FRONTEND=noninteractive

REPO="${REPO:-https://github.com/RaneemSadeh/DealSkeptic.git}" # the tests use a copy
DIR="/opt/dealskeptic"
SETTINGS="/etc/dealskeptic"

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this with sudo." >&2
  exit 1
fi

# Only one run at a time: the timer may start while the first installation is still busy.
exec 9>/run/dealskeptic.lock
flock -n 9 || { echo "Another run is busy." && exit 0; }

if ! command -v docker >/dev/null; then
  # Oracle's Ubuntu images only let SSH in. Open the web ports in the server's own firewall.
  if command -v netfilter-persistent >/dev/null; then
    iptables -I INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT
    netfilter-persistent save
  fi
  apt-get -o DPkg::Lock::Timeout=600 update -q
  apt-get -o DPkg::Lock::Timeout=600 install -yq docker.io docker-buildx docker-compose-v2 git curl
fi

# Building needs more memory than a small server has.
if [ "$(awk '/MemTotal/ {print $2}' /proc/meminfo)" -lt 4000000 ] && [ ! -e /swapfile ]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo "/swapfile none swap sw 0 0" >>/etc/fstab
fi

if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch -q --depth 1 origin live
  # "version" is written only after a successful start, so a failed update is tried again.
  if [ "${1:-}" = "--if-new" ] &&
    [ "$(cat "$SETTINGS/version" 2>/dev/null)" = "$(git -C "$DIR" rev-parse FETCH_HEAD)" ]; then
    exit 0
  fi
  git -C "$DIR" reset -q --hard FETCH_HEAD
else
  git clone -q --depth 1 --branch live "$REPO" "$DIR"
fi

# The web address. Without a domain of your own, sslip.io gives a free name for the server's
# address. To use a domain: write it in /etc/dealskeptic/site and run this script again.
mkdir -p "$SETTINGS"
if [ -n "${SITE_ADDRESS:-}" ]; then
  echo "$SITE_ADDRESS" >"$SETTINGS/site"
elif [ ! -s "$SETTINGS/site" ]; then
  ip="$(curl -fsS --retry 5 https://checkip.amazonaws.com | tr -d '[:space:]')"
  [[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "No public address found" >&2; exit 1; }
  echo "dealskeptic-${ip//./-}.sslip.io" >"$SETTINGS/site"
fi
SITE_ADDRESS="$(cat "$SETTINGS/site")"
# Listen on every address, unless a test asks for one. Remembered for the updates.
[ -z "${BIND_ADDRESS:-}" ] || echo "$BIND_ADDRESS" >"$SETTINGS/bind"
BIND_ADDRESS="$(cat "$SETTINGS/bind" 2>/dev/null || echo 0.0.0.0)"
export SITE_ADDRESS BIND_ADDRESS

# The timer comes first: if the start below fails, the server tries again by itself.
cat >/etc/systemd/system/dealskeptic-update.service <<UNIT
[Unit]
Description=Update DealSkeptic when a new version is live
After=network-online.target docker.service

[Service]
Type=oneshot
ExecStart=/bin/bash $DIR/deploy/setup.sh --if-new
UNIT
cat >/etc/systemd/system/dealskeptic-update.timer <<UNIT
[Unit]
Description=Look for a new DealSkeptic version every 30 minutes

[Timer]
OnBootSec=10min
OnUnitActiveSec=30min

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable -q --now dealskeptic-update.timer

docker compose -f "$DIR/deploy/compose.public.yaml" up -d --build --force-recreate \
  --wait --wait-timeout 300
docker image prune -f >/dev/null
git -C "$DIR" rev-parse HEAD >"$SETTINGS/version"

echo "DealSkeptic is running at https://$SITE_ADDRESS"
