#!/bin/sh
# Starts SpecDesk on http://localhost:8000. Ctrl+C stops the app; the last line says how to stop
# the databases.
set -e
cd "$(dirname "$0")/.."
if [ ! -f .env ]; then
  (umask 077 && echo "SPECDESK_JWT_SECRET=$(openssl rand -hex 32)" > .env)
fi
if ! docker info > /dev/null 2>&1; then
  echo "Start Docker first, then run this again." && exit 1
fi
docker compose up -d --wait
uv run alembic upgrade head
uv run arq specdesk.worker.WorkerSettings &
trap 'kill $! 2> /dev/null; echo "Stopped. To stop the databases too: docker compose stop"' EXIT
uv run uvicorn --factory specdesk.main:create_app --port 8000
