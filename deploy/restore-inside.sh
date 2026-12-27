#!/bin/bash
# Called by restore.sh while the website is stopped. Everything is fetched and checked before anything is replaced.
set -euo pipefail

snapshot=${1:-latest}
incoming=/data/.incoming
rm -rf "$incoming"
restic restore "$snapshot" --host dukaan --tag dukaan --target "$incoming" --verify
dump="$incoming/backup/accounts.dump"
pg_restore --list "$dump" >/dev/null

pg_restore --clean --if-exists --no-owner --exit-on-error --single-transaction --dbname "$PGDATABASE" "$dump"
rm -rf /data/shops /data/web/uploads
mv "$incoming/data/shops" /data/shops
if [ -d "$incoming/data/web/uploads" ]; then mv "$incoming/data/web/uploads" /data/web/uploads; fi
rm -rf "$incoming"
echo "Restored."
