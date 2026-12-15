#!/bin/bash
# Archive only superseded, already disabled services. Never stop a running job.
set -euo pipefail
cd /etc/systemd/system
names=(bubus-football-{acceptance,observe,results,shadow,v20,v21} bubus-v8-batch)
files=()
for active in bubus-forecast-cycle.timer bubus-ucl-verify.timer bubus-v8-results.timer; do
    systemctl is-active --quiet "$active"
done
for base in "${names[@]}"; do
    for kind in service timer; do
        unit="$base.$kind"
        [[ -f $unit ]] || continue
        [[ ! -L $unit && $(systemctl show "$unit" -p ActiveState --value) == inactive ]]
        [[ $(systemctl show "$unit" -p UnitFileState --value) =~ ^(static|disabled)$ ]]
        [[ -z $(systemctl show "$unit" -p RequiredBy -p WantedBy --value | tr -d '[:space:]') ]]
        files+=("$unit")
        if [[ -d $unit.d ]]; then
            [[ ! -L $unit.d ]]
            files+=("$unit.d")
        fi
    done
done
printf 'Archive only: %s\n' "${files[@]}"
[[ ${#files[@]} -gt 0 && ${1:-} == --apply ]] || exit 0
[[ $EUID == 0 ]]
umask 077
dest=$(mktemp -d /var/backups/bubus-retired.XXXXXXXX)
echo "Backup: $dest"
tar -cf "$dest/units.tar" -- "${files[@]}"
tar --compare -f "$dest/units.tar"
mkdir "$dest/original"
trap 'tar -xf "$dest/units.tar"; systemctl daemon-reload' ERR
for f in "${files[@]}"; do
    mv -- "$f" "$dest/original/"
done
systemctl daemon-reload
systemctl is-active --quiet bubus-forecast-cycle.timer
systemctl is-active --quiet bubus-ucl-verify.timer
systemctl is-active --quiet bubus-v8-results.timer
trap - ERR
echo 'Archived disabled research jobs.'
