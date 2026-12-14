#!/bin/bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Запустите с sudo'; exit 1; }
cd /home/botadmin/volodymyr_bot
target=/etc/systemd/system/bubus-rpl-update.service.d
install -d -m 0755 "$target"
install -o root -g root -m 0755 rpl_source_route.py /usr/local/bin/bubus-rpl-route.py
install -d -m 0755 /etc/systemd/system/bubus-rpl-route.service.d
printf '[Service]\nTimeoutStartSec=420\n' > /etc/systemd/system/bubus-rpl-route.service.d/40-network-retry.conf
cat > "$target/40-delayed-network-retry.conf" <<'EOF'
[Unit]
After=bubus-rpl-route.service
[Service]
Environment=BUBUS_RPL_SCHEDULED=1
TimeoutStartSec=1200
Restart=no
EOF
systemd-analyze verify /etc/systemd/system/bubus-rpl-{route,update,verify}.service
systemctl daemon-reload
systemctl start bubus-rpl-route.service
# Verification pulls in the updater via Requires, exactly once.
systemctl start bubus-rpl-verify.service
systemctl start bubus-health.service
systemctl show bubus-rpl-{route,update,verify}.service -p Id -p Result -p ExecMainStatus
