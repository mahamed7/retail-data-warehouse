#!/bin/bash
# Wait until the website answers, or show what went wrong.
set -euo pipefail
cd "$(dirname "$0")"
for _ in $(seq 60); do
  if [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q web)" 2>/dev/null)" = healthy ]; then
    echo "The website is running."
    exit 0
  fi
  sleep 2
done
echo "The website did not start. Its last messages:" >&2
docker compose logs --tail 40 prepare web >&2
exit 1
