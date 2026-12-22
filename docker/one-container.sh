#!/bin/sh
# Web application and worker in one container, for hosts that only offer one. See docs/DEPLOYMENT.md.
set -e
tierzero=/app/.venv/bin/tierzero
"$tierzero" serve --host 0.0.0.0 --port "${PORT:-8000}" --demo &
until /app/.venv/bin/python -c "import os, urllib.request as r; r.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8000')}/api/health\")" 2>/dev/null; do
  kill -0 $! || exit 1
  sleep 2
done
exec "$tierzero" worker
