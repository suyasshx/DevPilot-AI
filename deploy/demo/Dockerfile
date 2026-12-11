# DevPilot AI - all-in-one live demo image (Render, Hugging Face Spaces, or any Docker host).
#
# One container runs: Caddy (dashboard + reverse proxy, port $PORT, default 7860) -> FastAPI backend
# (127.0.0.1:8000) and the sample target API with its planted bugs (127.0.0.1:8001).
# Data lives in SQLite under /tmp and resets on every restart: each restart is a clean demo.

# ---------- Dashboard build ----------
FROM node:22-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

# ---------- Runtime ----------
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Caddy is a single static binary: no package install needed.
COPY --from=caddy:2-alpine /usr/bin/caddy /usr/local/bin/caddy

WORKDIR /app
COPY backend/requirements.txt /tmp/backend-requirements.txt
COPY sample-api/requirements.txt /tmp/sample-requirements.txt
RUN pip install -r /tmp/backend-requirements.txt -r /tmp/sample-requirements.txt

COPY backend /app/backend
COPY sample-api /app/sample-api
COPY sample-data /app/sample-data
COPY --from=frontend /build/dist /app/frontend/dist
COPY deploy/demo/Caddyfile /app/deploy/Caddyfile
COPY deploy/demo/start.sh /app/deploy/start.sh

# Runs as an unprivileged user (uid 1000, as Hugging Face Spaces require).
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin user \
    && chmod +x /app/deploy/start.sh \
    && mkdir -p /tmp/devpilot \
    && chown -R user:user /tmp/devpilot
USER user

ENV ENVIRONMENT=production \
    DEBUG=false \
    ENABLE_DOCS=true \
    LOG_FORMAT=json \
    DATABASE_URL=sqlite+aiosqlite:////tmp/devpilot/devpilot.db \
    AUTO_CREATE_TABLES=true \
    DEMO_MODE=true \
    DEMO_TARGET_BASE_URL=http://127.0.0.1:8001 \
    DEMO_DATA_DIR=/app \
    ALLOWED_TARGET_HOSTS='["127.0.0.1"]' \
    TRUST_PROXY_HEADERS=true \
    RATE_LIMIT_AUTH_PER_MINUTE=20 \
    SAMPLE_API_DEFECTS=all \
    SAMPLE_API_RESET_INTERVAL_SECONDS=900 \
    XDG_CONFIG_HOME=/tmp/caddy/config \
    XDG_DATA_HOME=/tmp/caddy/data

EXPOSE 7860
CMD ["/app/deploy/start.sh"]
