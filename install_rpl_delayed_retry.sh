#!/bin/bash
set -euo pipefail
cd /home/botadmin/volodymyr_bot
target=/etc/systemd/system/bubus-rpl-update.service.d
install -d -m 0755 "$target"
cat > "$target/40-delayed-network-retry.conf" <<'EOF'
[Unit]
# Normal timer interval is 30 minutes: its next run is outside this window.
StartLimitIntervalSec=900
StartLimitBurst=3
[Service]
Restart=on-failure
RestartPreventExitStatus=1
RestartSec=120
EOF
systemd-analyze verify /etc/systemd/system/bubus-rpl-update.service
systemctl daemon-reload
systemctl start bubus-rpl-update.service
systemctl start bubus-health.service
systemctl show bubus-rpl-update.service -p Result -p ExecMainStatus
