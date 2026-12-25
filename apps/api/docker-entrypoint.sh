#!/usr/bin/env bash
# Entrypoint for the api / worker / beat containers.
#
# The `api` role owns schema migration; workers wait for it rather than racing
# to apply migrations concurrently.
set -euo pipefail

ROLE="${1:-api}"

wait_for_database() {
  echo "[entrypoint] waiting for the database..."
  for attempt in $(seq 1 60); do
    if python -c "
import sys
from app.db.session import check_database
sys.exit(0 if check_database() else 1)
" 2>/dev/null; then
      echo "[entrypoint] database is ready."
      return 0
    fi
    sleep 2
  done
  echo "[entrypoint] database did not become ready in time." >&2
  return 1
}

case "$ROLE" in
  api)
    wait_for_database
    echo "[entrypoint] applying migrations..."
    alembic upgrade head
    echo "[entrypoint] starting API on :8000"
    exec uvicorn app.main:app \
      --host 0.0.0.0 \
      --port 8000 \
      --proxy-headers \
      --forwarded-allow-ips='*'
    ;;

  worker)
    wait_for_database
    echo "[entrypoint] starting Celery worker"
    exec celery -A app.workers.celery_app.celery_app worker \
      --loglevel="${LOG_LEVEL:-INFO}" \
      --concurrency="${WORKER_CONCURRENCY:-2}"
    ;;

  beat)
    wait_for_database
    echo "[entrypoint] starting Celery beat"
    exec celery -A app.workers.celery_app.celery_app beat \
      --loglevel="${LOG_LEVEL:-INFO}"
    ;;

  migrate)
    wait_for_database
    exec alembic upgrade head
    ;;

  seed)
    wait_for_database
    exec python -m app.scripts.seed "${@:2}"
    ;;

  shell)
    exec /bin/bash
    ;;

  *)
    exec "$@"
    ;;
esac
