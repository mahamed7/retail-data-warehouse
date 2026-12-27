#!/bin/bash
# Put a backup back: on this server, or on a new one after setup.sh with the same backup settings.
#
#   sudo bash deploy/restore.sh --list
#   sudo bash deploy/restore.sh [--yes] [SNAPSHOT]
#
# Replaces all accounts, uploads and dashboards on this server with those of the backup (the newest by default).
set -euo pipefail
cd "$(dirname "$0")"

if [ "${1:-}" = --list ]; then
  exec docker compose run --rm --entrypoint restic restore snapshots --host dukaan --tag dukaan
fi
if [ "${1:-}" = --yes ]; then
  shift
else
  read -rp "This replaces everything on this server with the backup. Type RESTORE to go on: " answer
  [ "$answer" = RESTORE ] || { echo "Nothing was changed."; exit 1; }
fi
docker compose stop web worker watch backup
if ! docker compose run --rm restore /usr/local/bin/restore-inside.sh "${1:-latest}"; then
  echo "The restore FAILED (see above). Starting the service again as it is." >&2
  docker compose up -d
  exit 1
fi
docker compose up -d
bash wait-until-ready.sh
