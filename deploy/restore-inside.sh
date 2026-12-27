#!/bin/bash
# Called by restore.sh while the website is stopped. Everything is fetched and checked before anything is replaced.
set -euo pipefail

snapshot=${1:-latest}
incoming=/data/.incoming
rm -rf "$incoming"
restic restore "$snapshot" --host dukaan --tag dukaan --target "$incoming" --verify
dump="$incoming/backup/accounts.dump"
# Everything goes first, also tables that only a newer version has: the next start would trip over them.
{ echo "drop owned by current_user;"; pg_restore --no-owner --file=- "$dump"; } >"$incoming/accounts.sql"

psql --quiet --set ON_ERROR_STOP=1 --single-transaction --file "$incoming/accounts.sql" >/dev/null
rm -rf /data/shops /data/web/uploads
mv "$incoming/data/shops" /data/shops
if [ -d "$incoming/data/web/uploads" ]; then mv "$incoming/data/web/uploads" /data/web/uploads; fi
rm -rf "$incoming"
echo "Restored."
