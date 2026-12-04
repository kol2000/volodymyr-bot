#!/bin/bash
set -euo pipefail
cd /home/botadmin/volodymyr_bot
install -m 0644 bubus-chat-memory.timer /etc/systemd/system/bubus-chat-memory.timer
systemctl daemon-reload
systemctl enable bubus-chat-memory.timer
systemctl restart bubus-chat-memory.timer
systemctl list-timers bubus-chat-memory.timer --no-pager
