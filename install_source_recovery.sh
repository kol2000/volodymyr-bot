#!/bin/bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo 'Run with sudo'; exit 1; }
cd /home/botadmin/volodymyr_bot
backup="state/maintenance_backups/source-recovery-$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 0700 "$backup"
systemctl cat bubus-v8-batch.service > "$backup/bubus-v8-batch.before.txt"
target=/etc/systemd/system/bubus-v8-batch.service.d
install -d -m 0755 "$target"
if [ -f "$target/20-source-retry.conf" ]; then cp -p "$target/20-source-retry.conf" "$backup/"; fi
cat > "$target/20-source-retry.conf" <<'EOF'
[Unit]
StartLimitIntervalSec=14400
StartLimitBurst=3
[Service]
Restart=on-failure
RestartSec=3600
EOF
systemctl daemon-reload
systemctl restart volodymyr-bot
# Failure remains visible until a real successful run. No reset-failed or fake success.
systemctl start --no-block bubus-v8-batch.service
systemctl is-active volodymyr-bot
echo 'Batch scheduled: up to three attempts per four hours; source Retry-After is respected.'
