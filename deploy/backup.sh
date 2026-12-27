#!/bin/bash
# Every night: the accounts database, the uploaded files and the dashboards, encrypted, to a place outside this server.
# "backup.sh now" makes one at once. The shops' own databases are left out: each import builds them again from its file.
set -euo pipefail

last=/status/backup

make_backup() {
  if [ "$(psql -Atc "select count(*) from accounts_user")" = 0 ]; then
    # A new server may be waiting for a restore: an empty backup must not become the newest one.
    echo "No accounts yet, so there is nothing to back up."
    return 0
  fi
  restic cat config >/dev/null 2>&1 || restic init
  restic unlock --quiet  # only locks left by a backup that was cut off; those in use stay
  mkdir -p /backup
  pg_dump --format=custom --file=/backup/accounts.dump
  restic backup --quiet --host dukaan --tag dukaan /backup/accounts.dump /data \
    --exclude /data/web/static --exclude /data/web/status --exclude /data/.incoming \
    --exclude '/data/shops/*/dbt' --exclude '/data/shops/*/extracts' --exclude '/data/shops/*/quality'
  rm -f /backup/accounts.dump
  restic forget --quiet --host dukaan --tag dukaan --group-by host \
    --keep-daily 7 --keep-weekly 4 --keep-monthly 3 --prune
  restic check --quiet
  touch "$last"
  echo "Backup finished."
}

if [ -z "${RESTIC_REPOSITORY:-}" ]; then
  echo "Backups are NOT set up: DUKAAN_BACKUP_REPOSITORY is empty in deploy/.env." >&2
  [ "${1:-}" = now ] && exit 1
  exec sleep infinity  # the watcher warns the owner by email
fi
if [ "${1:-}" = now ]; then
  exec 9>/tmp/backup.lock
  flock 9  # one at a time: the nightly one and one by hand
  make_backup
  exit
fi

trap 'exit 0' TERM INT
while true; do
  minutes=$(( ($(date +%s) - $(stat -c %Y "$last" 2>/dev/null || echo 0)) / 60 ))
  if [ $minutes -gt $((25 * 60)) ] || { [ $minutes -gt $((20 * 60)) ] && [ "$(date +%-H)" = "$BACKUP_HOUR" ]; }; then
    # In a process of its own: "set -e" does not work inside a condition.
    bash "$0" now || echo "The backup failed; trying again in 10 minutes." >&2
  fi
  sleep 600 & wait $!
done
