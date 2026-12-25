#!/bin/sh
# Public link to the full (dummy) dataset. Stop: docker compose --profile share down
set -e
cd "$(dirname "$0")"
. ~/.config/hospital_chatbot/env
export DB_PASSWORD
LC_ALL=en_US.UTF-8 brew services run postgresql@18 >/dev/null
brew services run ollama >/dev/null
open -a Docker
until docker info >/dev/null 2>&1; do sleep 3; done
start=$(date -u +%Y-%m-%dT%H:%M:%SZ)  # a reused tunnel container still holds old, dead links in its log
docker compose -f compose.yaml -f compose.full.yaml --profile share up -d --build
until url=$(docker compose --profile share logs --since "$start" tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1) && [ -n "$url" ]; do sleep 3; done
echo "Public link: $url"
