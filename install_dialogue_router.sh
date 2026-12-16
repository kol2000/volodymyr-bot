#!/bin/bash
# Enable or remove only our own override, leaving all other model settings intact.
set -Eeuo pipefail
unit=volodymyr-bot.service
dir=/etc/systemd/system/$unit.d
file=$dir/90-bubus-dialogue.conf
content=$'[Service]\nEnvironment=BUBUS_AI_ROUTE_DIALOGUE=1'
case "${1:-enable}" in
    enable|disable) mode=${1:-enable} ;;
    *) echo "Use enable or disable" >&2; exit 2 ;;
esac
if [[ $EUID != 0 ]]; then echo "Run via sudo" >&2; exit 1; fi
if [[ -L $file ]] || [[ -e $file && $(cat "$file") != "$content" ]]; then
    echo "Unexpected override. No changes made." >&2
    exit 1
fi
had=0
if [[ -e $file ]]; then had=1; fi
install_override() {
    mkdir -p "$dir"
    printf '%s\n' "$content" > "$file"
    chmod 644 "$file"
}
restore_previous() {
    trap - ERR
    if (( had )); then install_override; else rm -f -- "$file"; fi
    systemctl daemon-reload
    systemctl restart "$unit"
}
trap restore_previous ERR
if [[ $mode == enable ]]; then install_override; else rm -f -- "$file"; fi
systemctl daemon-reload
systemd-analyze verify "$unit"
systemctl restart "$unit"
sleep 4
systemctl is-active --quiet "$unit"
pid=$(systemctl show "$unit" -p MainPID --value)
if grep -zqx 'BUBUS_AI_ROUTE_DIALOGUE=1' "/proc/$pid/environ"; then
    [[ $mode == enable ]]
else
    [[ $mode == disable ]]
fi
trap - ERR
echo "Dialogue routing: $mode. Bot active."
