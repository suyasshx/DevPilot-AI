#!/bin/sh
# DevPilot AI - scheduled PostgreSQL backups.
#
# Runs inside the "backup" service (postgres image). Every BACKUP_INTERVAL_SECONDS it writes
# a compressed custom-format dump to /backups and deletes dumps older than
# BACKUP_RETENTION_DAYS. Copy /backups off the server (e.g. to object storage) as well:
# a backup on the same disk does not survive losing that disk.
#
# Restore:  pg_restore --clean --if-exists -h postgres -U "$PGUSER" -d "$PGDATABASE" /backups/<file>.dump
set -eu

: "${PGHOST:?}" "${PGUSER:?}" "${PGDATABASE:?}" "${PGPASSWORD:?}"
INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

umask 077
mkdir -p /backups

while true; do
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    target="/backups/devpilot-${stamp}.dump"
    if pg_dump --format=custom --no-owner --file="${target}.partial"; then
        mv "${target}.partial" "${target}"
        echo "$(date -u +%FT%TZ) backup ok: ${target} ($(du -h "${target}" | cut -f1))"
    else
        rm -f "${target}.partial"
        echo "$(date -u +%FT%TZ) backup FAILED" >&2
    fi
    find /backups -name 'devpilot-*.dump' -type f -mtime "+${RETENTION_DAYS}" -delete
    sleep "${INTERVAL}"
done
