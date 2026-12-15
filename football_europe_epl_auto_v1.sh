#!/usr/bin/env bash
set -euo pipefail

BASE="/home/botadmin/volodymyr_bot"
LOCK="$BASE/state/football_live/calendars/epl_monitor.lock"

cd "$BASE"

exec /usr/bin/flock -n "$LOCK" /bin/bash -c '
    set -euo pipefail

    echo "=== EPL AUTOMATIC MONITOR ==="
    date -u

    echo ""
    echo "=== PRE-UPDATE AUDIT ==="

    /usr/bin/python3 football_europe_epl_observations_audit_v1.py

    echo ""
    echo "=== CALENDAR UPDATE ==="

    /usr/bin/python3 football_europe_epl_monitor_v2.py --write

    echo ""
    echo "=== POST-UPDATE AUDIT ==="

    /usr/bin/python3 football_europe_epl_observations_audit_v1.py

    echo ""
    echo "=== COMPLETED ==="
    date -u
'
