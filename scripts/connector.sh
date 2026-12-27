#!/bin/sh
# Start the Claude connector. It uses the hosted database if its address is in data/neon-url.txt
# (git-ignored), so Docker can stay closed. Otherwise it uses the local one.
cd "$(dirname "$0")/.." || exit 1
if [ -s data/neon-url.txt ]; then
  SPECDESK_DATABASE_URL=$(cat data/neon-url.txt)
  export SPECDESK_DATABASE_URL
fi
exec uv run --quiet python -m specdesk.mcp_server
