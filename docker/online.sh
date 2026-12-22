#!/bin/sh
# Postgres and the demo in one container, for the smallest server of a free host. See docs/DEPLOYMENT.md.
# Nothing here has to survive: every start is a fresh demo, so the database doesn't wait for the disk.
set -e
export PGDATA=/app/pgdata MALLOC_ARENA_MAX=2
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  initdb --username=postgres --auth=trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null
  cat >>"$PGDATA/postgresql.conf" <<EOF
listen_addresses = ''
unix_socket_directories = '/tmp'
shared_buffers = 24MB
max_connections = 40
max_worker_processes = 2
max_parallel_workers_per_gather = 0
autovacuum_max_workers = 1
wal_level = minimal
max_wal_senders = 0
max_wal_size = 64MB
min_wal_size = 32MB
fsync = off
synchronous_commit = off
full_page_writes = off
jit = off
EOF
fi
rm -f "$PGDATA/postmaster.pid" # left behind if the container was killed
pg_ctl start --silent --wait --log=/tmp/postgres.log
export TIERZERO_DATABASE_URL="postgresql://postgres@/tierzero?host=/tmp"
if [ "$1" = "--prepare" ]; then
  /app/.venv/bin/tierzero online --prepare
  exec pg_ctl stop --silent --wait
fi
export TIERZERO_PORTAL_URL="${TIERZERO_PORTAL_URL:-${RENDER_EXTERNAL_URL:-http://localhost:${PORT:-8000}}}"
export TIERZERO_SESSION_SECRET="${TIERZERO_SESSION_SECRET:-$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')}"
if [ -n "$RENDER_GIT_REPO_SLUG" ]; then
  export TIERZERO_SOURCE_URL="${TIERZERO_SOURCE_URL:-https://github.com/$RENDER_GIT_REPO_SLUG}"
fi
exec /app/.venv/bin/tierzero online --host 0.0.0.0 --port "${PORT:-8000}"
