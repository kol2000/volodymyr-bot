#!/bin/bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo 'Run with sudo'; exit 1; }
cd /home/botadmin/volodymyr_bot
base="$PWD"
# Uses the existing official Node runtime installed for YouTube; no credentials.
test -x "$base/state/youtube_monitor/bin/node"
runuser -u botadmin -- python3 -m venv "$base/state/pinnacle-venv"
runuser -u botadmin -- "$base/state/pinnacle-venv/bin/pip" install 'playwright==1.65.3'
runuser -u botadmin -- env PLAYWRIGHT_NODEJS_PATH="$base/state/youtube_monitor/bin/node" PLAYWRIGHT_BROWSERS_PATH="$base/state/pinnacle-browsers" "$base/state/pinnacle-venv/bin/python" -m playwright install firefox
runuser -u botadmin -- mkdir -p "$base/state/pinnacle"
runuser -u botadmin -- touch "$base/state/pinnacle.lock"
backup="$base/state/maintenance_backups/pinnacle-$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 0700 "$backup"
for unit in bubus-pinnacle.service bubus-pinnacle.timer; do
  if [ -f "/etc/systemd/system/$unit" ]; then cp -p "/etc/systemd/system/$unit" "$backup/"; fi
  install -m 0644 "$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
# Validate a real collection under the service restrictions before enabling replies.
systemctl start bubus-pinnacle.service
runuser -u botadmin -- python3 -c 'import json,time; from pathlib import Path; p=Path("state/pinnacle"); d=json.loads((p/"latest.json").read_text()); assert any(time.time()-r["checked"]<600 for r in d["matches"]), "No fresh line"; t=p/"enabled.tmp"; t.write_text("{\"enabled\":true}\n"); t.replace(p/"enabled.json")'
systemctl enable --now bubus-pinnacle.timer
systemctl restart volodymyr-bot
systemctl is-active bubus-pinnacle.timer volodymyr-bot

