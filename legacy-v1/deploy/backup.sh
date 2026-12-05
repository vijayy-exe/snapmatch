#!/bin/sh
# Nightly backup of data/ (SQLite DB + all photos) to a dated tar.gz.
# Run from cron. Keeps the last 14 backups and deletes older ones.
#
# Usage: backup.sh <snapmatch dir> <backup dir>
# Example crontab line (as the snapmatch user):
#   0 3 * * * /opt/snapmatch/deploy/backup.sh /opt/snapmatch /opt/snapmatch/backups >> /opt/snapmatch/backups/backup.log 2>&1

set -eu
SRC="${1:?usage: backup.sh <snapmatch dir> <backup dir>}"
DEST="${2:?usage: backup.sh <snapmatch dir> <backup dir>}"
STAMP=$(date -u '+%Y%m%d-%H%M%S')

mkdir -p "$DEST"
# Photos can be large; tar the data dir as-is. SQLite's own file can be copied
# safely while uvicorn is running as long as no write is mid-transaction, which
# for a nightly low-traffic window is very unlikely. For a guaranteed-consistent
# copy of just the DB, use `python -m app.cli backup` instead (see BUILD_PLAN task 9).
tar -czf "${DEST}/snapmatch-${STAMP}.tar.gz" -C "$SRC" data

echo "$(date -u '+%Y-%m-%d %H:%M:%S') backed up ${SRC}/data to ${DEST}/snapmatch-${STAMP}.tar.gz"

# Keep the 14 most recent backups.
ls -1t "${DEST}"/snapmatch-*.tar.gz 2>/dev/null | tail -n +15 | xargs -r rm -f
