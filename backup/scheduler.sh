#!/bin/bash
# Entry point of infa-backup: runs backup.sh every day at $BACKUP_AT (local time, TZ), forever.
# Manual run: docker exec infa-backup /backup/backup.sh
set -uo pipefail

at="${BACKUP_AT:-04:00}"
echo "infa-backup: daily backup at $at ($(date +%Z)), keeping ${BACKUP_KEEP:-14} database runs"

while true; do
  now=$(date +%s)
  next=$(date -d "today $at" +%s)
  if [ "$next" -le "$now" ]; then
    next=$(date -d "tomorrow $at" +%s)
  fi
  echo "infa-backup: next run $(date -d "@$next" '+%Y-%m-%d %H:%M %Z')"
  sleep $(( next - now ))
  /bin/bash /backup/backup.sh
done
