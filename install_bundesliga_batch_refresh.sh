#!/bin/bash
set -euo pipefail
cd /home/botadmin/volodymyr_bot
# Refresh the audited OpenLigaDB state chain before consuming it. Do not waive
# quarantine, fabricate finals, or reset the systemd failure without a real run.
directory=/etc/systemd/system/bubus-v8-batch.service.d
install -d -m 0755 "$directory"
cat > "$directory/30-bundesliga-refresh.conf" <<'EOF'
[Service]
ExecStartPre=/usr/bin/flock -w 120 /home/botadmin/volodymyr_bot/state/bundesliga-refresh.lock /usr/bin/python3 -B /home/botadmin/volodymyr_bot/football_europe_bundesliga_monitor_v3.py --write
EOF
# The same lock prevents overlap with the existing calendar timer.
directory=/etc/systemd/system/bubus-bundesliga-calendar.service.d
install -d -m 0755 "$directory"
cat > "$directory/30-refresh-lock.conf" <<'EOF'
[Service]
ExecStart=
ExecStart=/usr/bin/flock -w 120 /home/botadmin/volodymyr_bot/state/bundesliga-refresh.lock /usr/bin/python3 -B /home/botadmin/volodymyr_bot/football_europe_bundesliga_monitor_v3.py --write
EOF
systemctl daemon-reload
systemctl start bubus-v8-batch.service
systemctl start bubus-health.service
systemctl show bubus-v8-batch.service -p Result -p ExecMainStatus
