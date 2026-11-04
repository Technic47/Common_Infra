#!/bin/bash
# One backup run of everything Infa holds (README "Backup"). Runs inside infa-backup.
#
#   /backups/db/<UTC stamp>/globals.sql        roles (without passwords: the projects' .env files have them)
#   /backups/db/<UTC stamp>/<database>.dump    pg_dump custom format, every database of infa-postgres
#   /backups/db/<UTC stamp>/SHA256SUMS
#   /backups/s3/current/<bucket>/...           mirror of every bucket the backup key may read
#   /backups/s3/changed/<UTC day>/<bucket>/... files changed or deleted that day (kept S3_CHANGED_KEEP_DAYS)
#
# Then the whole /backups tree is mirrored to the NAS (rclone SMB, when NAS_HOST is set). A NAS that is off or asleep
# only marks the run nas=failed: the local copy is the one that counts.
# The last line is BACKUP_OK (with nas=ok|failed|off) or BACKUP_FAILED; Grafana alerts on both (Infa
# observability/grafana/provisioning/alerting/server.yml).
set -uo pipefail

# Result lines also go to the container's log (with `docker exec`, our stdout is the exec session, not the log that
# Alloy/Loki read and the alerts check).
report() {
  echo "$1"
  if [ "$(readlink /proc/self/fd/1)" != "$(readlink /proc/1/fd/1 2>/dev/null)" ]; then
    echo "$1" > /proc/1/fd/1 2>/dev/null || true
  fi
}

stamp=$(date -u +%Y-%m-%dT%H%M%SZ)
day=$(date -u +%Y-%m-%d)
keep="${BACKUP_KEEP:-14}"
changed_keep="${S3_CHANGED_KEEP_DAYS:-30}"
started=$(date +%s)
dbdir="/backups/db/$stamp"
err=/tmp/backup.err

fail() {
  report "BACKUP_FAILED step=\"$1\" stamp=$stamp"
  rm -rf "$dbdir"
  exit 1
}

# ---------------------------------------------------------------- 1. databases
mkdir -p "$dbdir" || fail "create $dbdir"
pg_dumpall --globals-only --no-role-passwords > "$dbdir/globals.sql" 2> "$err" || fail "globals: $(cat "$err")"
databases=$(psql -d postgres -AtX -v ON_ERROR_STOP=1 \
  -c "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres' ORDER BY 1" 2> "$err") \
  || fail "list databases: $(cat "$err")"
for db in $databases; do
  pg_dump --format=custom --dbname="$db" --file="$dbdir/$db.dump" 2> "$err" || fail "pg_dump $db: $(cat "$err")"
done
(cd "$dbdir" && sha256sum ./* > SHA256SUMS) || fail "checksums"
ls -1d /backups/db/20*/ 2>/dev/null | sort | head -n "-$keep" | xargs -r rm -rf

# ---------------------------------------------------------------- 2. buckets
buckets=$(rclone lsf infa: --dirs-only 2> "$err" | tr -d '/') || fail "list buckets: $(cat "$err")"
[ -n "$buckets" ] || fail "no buckets readable by the backup key (infa-s3.ps1 backupkey)"
for b in $buckets; do
  rclone sync "infa:$b" "/backups/s3/current/$b" --backup-dir "/backups/s3/changed/$day/$b" \
    --retries 3 --low-level-retries 10 2> "$err" || fail "bucket $b: $(tail -3 "$err")"
done
find /backups/s3/changed -mindepth 1 -maxdepth 1 -type d -mtime "+$changed_keep" -exec rm -rf {} + 2>/dev/null

# ---------------------------------------------------------------- 3. NAS
nas=off
if [ -n "${RCLONE_CONFIG_NAS_HOST:-}" ]; then
  # a sleeping NAS needs a moment to spin up: retries with pauses
  if rclone sync /backups "nas:${NAS_PATH:?set NAS_PATH}" --retries 5 --retries-sleep 30s --low-level-retries 10 \
       2> "$err"; then
    nas=ok
  else
    nas=failed
    report "BACKUP_WARN nas copy to ${RCLONE_CONFIG_NAS_HOST}/${NAS_PATH} failed, local backup is fine: $(tail -2 "$err" | tr '\n' ' ')"
  fi
fi

db_size=$(du -sh "$dbdir" | cut -f1)
files=$(find /backups/s3/current -type f | wc -l)
files_size=$(du -sh /backups/s3/current | cut -f1)
report "BACKUP_OK stamp=$stamp databases=\"$(echo $databases)\" db_size=$db_size buckets=\"$(echo $buckets)\" files=$files files_size=$files_size nas=$nas seconds=$(( $(date +%s) - started ))"
