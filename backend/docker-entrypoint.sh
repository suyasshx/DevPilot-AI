#!/bin/sh
# Apply database migrations, then start the API server.
set -eu

cd /app/backend

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "Applying database migrations..."
    # Retry briefly in case the database container is still starting.
    attempt=1
    until alembic upgrade head; do
        if [ "$attempt" -ge 10 ]; then
            echo "Database migrations failed after $attempt attempts." >&2
            exit 1
        fi
        attempt=$((attempt + 1))
        sleep 3
    done
fi

exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --workers "${WEB_CONCURRENCY:-2}" \
    --no-server-header \
    --timeout-graceful-shutdown 20
