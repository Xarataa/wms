#!/usr/bin/env bash
# Copy the newest backup off the machine. Doc 02 §11: "nightly off-box backups".
#
# `backup_database` runs at 02:00 and leaves a gzipped snapshot and a catalogue
# spreadsheet in /srv/wms/backups. This runs at 02:30 and copies the newest of
# each somewhere else. A backup on the same disk as the database survives
# exactly one kind of failure: the kind that does not happen.
#
# Configure in /etc/wms/wms.env:
#   BACKUP_REMOTE=user@backup-host:/backups/wms     # any rsync/ssh target
# or
#   BACKUP_RCLONE=remote:wms-backups                # any rclone remote
#
# Neither set means no off-box copy, and this exits non-zero so cron's MAILTO
# (or `systemctl status`) says so. Silence would look like success.

set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/srv/wms/backups}"

# shellcheck disable=SC1091
[[ -f /etc/wms/wms.env ]] && { set -a; . /etc/wms/wms.env; set +a; }

log() { printf '{"time":"%s","level":"%s","logger":"backup-offsite","message":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2"; }

newest() { find "$BACKUP_DIR" -maxdepth 1 -name "$1" -type f -printf '%T@ %p\n' \
    | sort -rn | head -1 | cut -d' ' -f2-; }

snapshot="$(newest 'wms-*.sqlite3.gz')"
catalog="$(newest 'catalog-*.xlsx')"

if [[ -z "$snapshot" ]]; then
    log ERROR "no snapshot found in $BACKUP_DIR — did backup_database run?"
    exit 1
fi

# A snapshot older than 25 hours means backup_database stopped working and this
# script would happily keep re-uploading yesterday's file, reporting success.
if [[ -n "$(find "$snapshot" -mmin +1500)" ]]; then
    log ERROR "newest snapshot $snapshot is over 25h old — backup_database is not running"
    exit 1
fi

files=("$snapshot")
[[ -n "$catalog" ]] && files+=("$catalog")

if [[ -n "${BACKUP_REMOTE:-}" ]]; then
    rsync --archive --compress --partial "${files[@]}" "$BACKUP_REMOTE/"
    log INFO "uploaded $(basename "$snapshot") to $BACKUP_REMOTE"
elif [[ -n "${BACKUP_RCLONE:-}" ]]; then
    for f in "${files[@]}"; do rclone copy "$f" "$BACKUP_RCLONE/"; done
    log INFO "uploaded $(basename "$snapshot") to $BACKUP_RCLONE"
else
    log ERROR "neither BACKUP_REMOTE nor BACKUP_RCLONE is set — nothing left this machine"
    exit 1
fi
