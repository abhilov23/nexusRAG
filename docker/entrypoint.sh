#!/usr/bin/env bash
set -euo pipefail

ROLE="${NEXUSRAG_ROLE:-all}"
WEB_PORT="${PORT:-3000}"
AI_PORT="${AI_PORT:-8000}"

if [[ "${RUN_MIGRATIONS:-false}" == "true" ]]; then
  echo "[entrypoint] running database migrations..."
  pnpm --filter database db:deploy
fi

case "$ROLE" in
  web)
    export PORT="$WEB_PORT"
    export HOSTNAME="0.0.0.0"
    exec node /app/standalone/apps/web/server.js
    ;;
  worker)
    exec pnpm --filter worker start
    ;;
  ai-api)
    exec uvicorn ai_service.main:app --host 0.0.0.0 --port "$AI_PORT"
    ;;
  ai-worker)
    exec ai-service
    ;;
  all)
    export AI_SERVICE_URL="${AI_SERVICE_URL:-http://127.0.0.1:${AI_PORT}}"
    export WEB_BASE_URL="${WEB_BASE_URL:-http://127.0.0.1:${WEB_PORT}}"

    pids=()
    cleanup() {
      echo "[entrypoint] shutting down services..."
      for pid in "${pids[@]}"; do
        kill -TERM "$pid" 2>/dev/null || true
      done
      wait || true
    }
    trap cleanup SIGINT SIGTERM

    uvicorn ai_service.main:app --host 0.0.0.0 --port "$AI_PORT" &
    pids+=($!)

    ai-service &
    pids+=($!)

    pnpm --filter worker start &
    pids+=($!)

    HOSTNAME="0.0.0.0" PORT="$WEB_PORT" node /app/standalone/apps/web/server.js &
    pids+=($!)

    echo "[entrypoint] all NexusRAG services started (web=:${WEB_PORT}, ai=:${AI_PORT})"
    wait -n "${pids[@]}"
    status=$?
    cleanup
    exit "$status"
    ;;
  *)
    echo "[entrypoint] unknown NEXUSRAG_ROLE='$ROLE' (expected: all, web, worker, ai-api, ai-worker)" >&2
    exit 1
    ;;
esac
