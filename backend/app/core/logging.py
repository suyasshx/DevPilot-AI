"""
DevPilot AI - Structured logging and per-request access logs.

Logs are written to stdout as one JSON object per line, ready for any log collector
(Render logs, Loki, CloudWatch, Datadog...). Every request gets an X-Request-ID that is
returned to the client and included in its log line, so an error a user reports can be
traced. Query strings are never logged because report links carry a token there.
"""

import json
import logging
import re
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Callable

from .config import settings

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_configured = False


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_ctx.get(),
        }
        for key in ("method", "path", "status", "duration_ms", "client_ip"):
            if hasattr(record, key):
                entry[key] = getattr(record, key)
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging() -> None:
    """Install the JSON formatter on the root logger (idempotent)."""
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler(sys.stdout)
    if settings.LOG_FORMAT == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.LOG_LEVEL.upper())
    # Our middleware writes access logs; avoid duplicates from uvicorn.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    _configured = True


access_logger = logging.getLogger("devpilot.access")


class RequestLoggingMiddleware:
    """Assign a request id, log one line per request, and echo X-Request-ID to the client."""

    def __init__(self, app: Callable) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = None
        for k, v in scope.get("headers", []):
            if k == b"x-request-id":
                incoming = v.decode("latin-1")
                break
        request_id = incoming if incoming and _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        token = request_id_ctx.set(request_id)
        start = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: dict) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            path = scope.get("path", "")
            if not path.startswith("/health"):
                client_ip = None
                if settings.TRUST_PROXY_HEADERS:
                    for k, v in scope.get("headers", []):
                        if k == b"x-real-ip":
                            client_ip = v.decode("latin-1").strip()
                            break
                if client_ip is None:
                    client = scope.get("client")
                    client_ip = client[0] if client else None
                access_logger.info(
                    "request",
                    extra={
                        "method": scope.get("method"),
                        "path": path,  # never the query string
                        "status": status_code,
                        "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                        "client_ip": client_ip,
                    },
                )
            request_id_ctx.reset(token)
