#!/usr/bin/env bash
set -euo pipefail

BASE="/home/botadmin/volodymyr_bot"
LOCK="$BASE/state/football_live/calendars/seriea_auto.lock"

cd "$BASE"

exec /usr/bin/flock -n "$LOCK" /bin/bash -c '
    set -euo pipefail

    cd /home/botadmin/volodymyr_bot

    echo "=== BUBUS SERIE A AUTOMATIC MONITOR ==="
    date -u

    echo ""
    echo "=== PRE-UPDATE AUDIT ==="

    /usr/bin/python3 \
        football_europe_seriea_observations_audit_v1.py

    echo ""
    echo "=== CALENDAR AND STATES UPDATE ==="

    /usr/bin/python3 \
        football_europe_seriea_monitor_v3.py --write

    echo ""
    echo "=== POST-UPDATE AUDIT ==="

    /usr/bin/python3 \
        football_europe_seriea_observations_audit_v1.py

    echo ""
    echo "=== COMPLETED ==="
    date -u
'
