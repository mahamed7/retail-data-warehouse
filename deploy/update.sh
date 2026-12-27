#!/bin/bash
# Get the newest version: a backup first, then the new code. The site is away for some seconds.
#   sudo bash deploy/update.sh [--no-pull]
set -euo pipefail
cd "$(dirname "$0")"

docker compose exec -T backup bash /usr/local/bin/backup.sh now
if [ "${1:-}" != --no-pull ]; then
  # As the owner of the folder: git refuses to work in someone else's.
  sudo -u "$(stat -c %U ..)" git -C .. pull --ff-only
fi
docker compose build --pull  # when this fails, the old version simply keeps running
docker compose up -d --remove-orphans
bash wait-until-ready.sh
docker image prune -f >/dev/null
