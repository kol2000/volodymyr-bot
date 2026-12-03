#!/bin/bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo'; exit 1; }
cd /home/botadmin/volodymyr_bot
# Immutable baseline prevents old exact scores being announced on activation.
runuser -u botadmin -- python3 -B forecast_notifications.py init
for name in daily bingo; do
  install -m 0644 bubus-forecast-$name.service /etc/systemd/system/
  install -m 0644 bubus-forecast-$name.timer /etc/systemd/system/
done
systemctl daemon-reload
systemctl enable --now bubus-forecast-daily.timer bubus-forecast-bingo.timer
systemctl list-timers bubus-forecast-daily.timer bubus-forecast-bingo.timer bubus-forecast-weekly.timer --no-pager
