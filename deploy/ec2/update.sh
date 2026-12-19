#!/usr/bin/env bash
set -euo pipefail
set +x

cd /opt/rajai
git pull --ff-only

if [[ ! -f api/.env || -L api/.env || $(stat -c '%a:%u' api/.env) != 600:0 ]]; then
    echo 'Expected a root-owned api/.env with mode 600.' >&2
    exit 1
fi

# Read the raw key literally. Keep the rest of api/.env out of the web container.
mapfile -t keys < <(sed -n 's/^API_KEY=//p' api/.env)
if (( ${#keys[@]} != 1 )) || [[ ! ${keys[0]} =~ [^[:space:]] ]]; then
    echo 'Expected a single nonempty API_KEY in api/.env.' >&2
    exit 1
fi

compose=(docker compose -f deploy/ec2/docker-compose.yml)
"${compose[@]}" build api web
API_KEY="${keys[0]}" "${compose[@]}" up -d --no-build --force-recreate --wait --wait-timeout 90 api web
unset keys

curl -fsS --max-time 5 --retry 10 --retry-connrefused --retry-delay 2 \
    http://127.0.0.1:8000/health
printf '\n'
curl -fsS --max-time 20 --output /dev/null http://127.0.0.1:3000/api/backend/meetings
