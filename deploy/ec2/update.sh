#!/usr/bin/env bash
set -euo pipefail
set +x

cd /opt/rajai
git pull --ff-only

if [[ ! -f api/.env || -L api/.env || $(stat -c '%a:%u' api/.env) != 600:0 ]]; then
    echo 'Expected a root-owned api/.env with mode 600.' >&2
    exit 1
fi

docker compose -f deploy/ec2/docker-compose.yml up -d --build --wait --wait-timeout 90
curl -fsS --max-time 5 --retry 10 --retry-connrefused --retry-delay 2 \
    http://127.0.0.1:8000/health
printf '\n'
