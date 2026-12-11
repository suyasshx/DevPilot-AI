#!/bin/bash
# Start the sample API, the backend and Caddy; exit if any of them stops so the platform restarts the container.
set -euo pipefail

# Per-boot secrets unless provided as Space secrets (sessions reset with the data anyway).
export SECRET_KEY="${SECRET_KEY:-$(python -c 'import secrets; print(secrets.token_urlsafe(64))')}"
export SAMPLE_API_JWT_SECRET="${SAMPLE_API_JWT_SECRET:-$(python -c 'import secrets; print(secrets.token_urlsafe(48))')}"
# Public hostname: Render sets RENDER_EXTERNAL_HOSTNAME, Hugging Face sets SPACE_HOST.
PUBLIC_HOST="${RENDER_EXTERNAL_HOSTNAME:-${SPACE_HOST:-localhost:${PORT:-7860}}}"
export PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-https://${PUBLIC_HOST}}"
export CORS_ORIGINS="${CORS_ORIGINS:-[\"https://${PUBLIC_HOST}\"]}"

mkdir -p /tmp/devpilot /tmp/caddy/config /tmp/caddy/data

cd /app/sample-api
uvicorn app.main:app --host 127.0.0.1 --port 8001 --no-server-header --log-level warning &

cd /app/backend
uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-server-header --log-level warning &

# Wait for the backend before accepting traffic.
for _ in $(seq 1 60); do
    if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=2)" 2>/dev/null; then
        break
    fi
    sleep 1
done

caddy run --config /app/deploy/Caddyfile --adapter caddyfile &

echo "DevPilot AI demo is up on port ${PORT:-7860} (public URL: ${PUBLIC_BASE_URL})"
wait -n
echo "A DevPilot AI process exited; stopping container." >&2
exit 1
