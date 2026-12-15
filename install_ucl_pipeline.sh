#!/bin/bash
# Reproduce the verified December 2 deployment. Run only on the configured VM.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo 'Run with sudo'; exit 1; }
root=/home/botadmin/volodymyr_bot
[ -f "$root/football_ucl_settlement_v33.py" ]
[ -f "$root/state/football_forward/forward_v14.sqlite3" ]
backup="$root/state/maintenance_backups/ucl-units-$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 0700 "$backup"
for name in fetch verify; do
  for kind in service timer; do
    unit="bubus-ucl-$name.$kind"
    if [ -f "/etc/systemd/system/$unit" ]; then cp -p "/etc/systemd/system/$unit" "$backup/$unit"; fi
    install -m 0644 "$root/$unit" "/etc/systemd/system/$unit"
  done
done
# Existing drop-ins are preserved; the current pipeline drop-in is equivalent.
systemctl daemon-reload
if [ -f /etc/systemd/system/bubus-football-v21.timer ]; then
    systemctl disable --now bubus-football-v21.timer
fi
systemctl enable --now bubus-ucl-fetch.timer bubus-ucl-verify.timer
systemctl list-timers bubus-ucl-fetch.timer bubus-ucl-verify.timer --no-pager
