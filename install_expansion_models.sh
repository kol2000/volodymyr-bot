#!/bin/bash
set -euo pipefail
cd /home/botadmin/volodymyr_bot
# Validate the evaluated model and its immutable data before touching services.
sudo -u botadmin /usr/bin/python3 -B -c 'from football_expansion_model import check_ready; check_ready()'
backup="state/maintenance_backups/expansion-systemd-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup"
for file in bubus-expansion-refresh.service bubus-expansion-refresh.timer; do
    if test -f "/etc/systemd/system/$file"; then cp -a "/etc/systemd/system/$file" "$backup/"; fi
    install -m 0644 "$file" "/etc/systemd/system/$file"
done
systemctl daemon-reload
systemctl enable --now bubus-expansion-refresh.timer
systemctl restart volodymyr-bot
systemctl is-active volodymyr-bot bubus-expansion-refresh.timer bubus-forecast-cycle.timer
# No historical predictions or Telegram test posts are generated here.
