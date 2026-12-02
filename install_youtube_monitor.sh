#!/bin/bash
set -euo pipefail
cd /home/botadmin/volodymyr_bot
sudo -u botadmin /usr/bin/python3 -B youtube_setup.py
# Never reset the baseline or the sent/uncertain delivery journal on reinstall.
sudo -u botadmin /usr/bin/python3 -B -c 'from youtube_monitor import Monitor, bound_chat, feed, listing; m=Monitor(); m.initialize(bound_chat(),feed(),listing()) if m.get("started") is None else None; assert m.get("chat_id")==bound_chat(), "Bound chat changed"'
backup="state/maintenance_backups/youtube-systemd-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup"
if test -f /etc/systemd/system/bubus-youtube-monitor.service; then
    cp -a /etc/systemd/system/bubus-youtube-monitor.service "$backup/"
fi
install -m 0644 bubus-youtube-monitor.service /etc/systemd/system/bubus-youtube-monitor.service
systemctl daemon-reload
systemctl enable bubus-youtube-monitor.service
systemctl restart bubus-youtube-monitor.service
systemctl is-active bubus-youtube-monitor.service volodymyr-bot
# The main bot needs no restart; this worker uses its existing bound chat/token.
