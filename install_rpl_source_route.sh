#!/bin/bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo'; exit 1; }
cd /home/botadmin/volodymyr_bot
# Root-owned helper: only a fixed public source and LAN gateway are allowed.
install -o root -g root -m 0755 rpl_source_route.py /usr/local/bin/bubus-rpl-route.py
# Probe first. Failed probe rolls back new routes and does not install timers.
python3 /usr/local/bin/bubus-rpl-route.py
cat > /etc/systemd/system/bubus-rpl-route.service <<'EOF'
[Unit]
Description=Verified direct LAN route for RPL source
Wants=network-online.target
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /usr/local/bin/bubus-rpl-route.py
TimeoutStartSec=420
EOF
cat > /etc/systemd/system/bubus-rpl-route.timer <<'EOF'
[Unit]
Description=Refresh RPL source route after DNS changes
[Timer]
OnBootSec=30s
OnUnitActiveSec=15min
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now bubus-rpl-route.timer
systemctl start bubus-rpl-update.service
systemctl start bubus-health.service
