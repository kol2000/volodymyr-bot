#!/bin/bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo 'Run with sudo'; exit 1; }
units=(bubus-ucl-fetch bubus-ligue1-calendar bubus-v8-epl-results bubus-v8-results)
backup=/home/botadmin/volodymyr_bot/state/maintenance_backups/network-retry-$(date -u +%Y%m%dT%H%M%SZ)
install -d -m 0700 "$backup"
for unit in "${units[@]}"; do
  systemctl cat "$unit.service" > "$backup/$unit.before.txt"
  target="/etc/systemd/system/$unit.service.d"
  install -d -m 0755 "$target"
  if [ -f "$target/network-retry.conf" ]; then cp -p "$target/network-retry.conf" "$backup/$unit.network-retry.conf"; fi
  cat > "$target/network-retry.conf" <<'EOF'
[Unit]
StartLimitIntervalSec=1800
StartLimitBurst=3
[Service]
Restart=on-failure
RestartSec=60
EOF
done
systemctl daemon-reload
for unit in "${units[@]}"; do
  systemctl reset-failed "$unit.service" || true
  systemctl start "$unit.service"
done
systemctl --failed --no-pager
