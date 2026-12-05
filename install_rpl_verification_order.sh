#!/bin/bash
set -euo pipefail
cd /home/botadmin/volodymyr_bot
target=/etc/systemd/system/bubus-rpl-verify.service.d
install -d -m 0755 "$target"
cat > "$target/40-update-before-verify.conf" <<'EOF'
[Unit]
# After alone orders simultaneous jobs but does not start the updater.
Requires=bubus-rpl-update.service
After=bubus-rpl-update.service
EOF
systemd-analyze verify /etc/systemd/system/bubus-rpl-verify.service
systemctl daemon-reload
systemctl start bubus-rpl-verify.service
systemctl restart volodymyr-bot
systemctl start bubus-health.service
systemctl show bubus-rpl-update.service bubus-rpl-verify.service -p Id -p Result -p ExecMainStatus
systemctl is-active volodymyr-bot
