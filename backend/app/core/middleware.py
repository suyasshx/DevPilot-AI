"""
DevPilot AI - HTTP middleware: per-IP rate limiting, security headers and HEAD requests.

All are pure ASGI middleware so they do not buffer streaming (SSE) responses.
"""

import json
import logging
import math
import threading
import time
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from .config import Settings

logger = logging.getLogger(__name__)

Scope = dict
Receive = Callable
Send = Callable
ASGIApp = Callable


class FixedWindowRateLimiter:
    """Fixed-window counter keyed by (bucket, client).

    Uses Redis when REDIS_URL is configured, so limits are shared by every worker and
    server. Otherwise (or if Redis becomes unreachable) it counts in this process's memory.
    """

    def __init__(self, window_seconds: int = 60, max_keys: int = 100_000) -> None:
        # Wall-clock time so windows line up across workers/servers sharing Redis.
        # Replaceable so tests can pin time instead of racing a window boundary.
        self.clock = time.time
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._lock = threading.Lock()
        self._counters: Dict[Tuple[str, str], Tuple[int, int]] = {}
        self._redis = None
        self._redis_warned = False

    async def startup(self) -> None:
        from .config import settings

        if settings.REDIS_URL and self._redis is None:
            import redis.asyncio as redis_asyncio

            self._redis = redis_asyncio.from_url(
                settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1, decode_responses=True
            )

    async def shutdown(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    async def hit(self, bucket: str, client: str, limit: int) -> Tuple[bool, int, int]:
        """Register a request. Returns (allowed, remaining, seconds_until_reset)."""
        now = self.clock()
        window = int(now // self.window_seconds)
        reset_in = max(1, math.ceil((window + 1) * self.window_seconds - now))

        if self._redis is not None:
            key = f"devpilot:rl:{bucket}:{window}:{client}"
            try:
                pipe = self._redis.pipeline(transaction=True)
                pipe.incr(key)
                pipe.expire(key, self.window_seconds + 5)
                count, _ = await pipe.execute()
                self._redis_warned = False
                return count <= limit, max(0, limit - count), reset_in
            except Exception:
                if not self._redis_warned:
                    logger.exception("Redis rate-limit store unavailable; falling back to in-process limits")
                    self._redis_warned = True

        key2 = (bucket, client)
        with self._lock:
            if len(self._counters) >= self.max_keys:
                self._prune(window)
            win, count = self._counters.get(key2, (window, 0))
            if win != window:
                win, count = window, 0
            count += 1
            self._counters[key2] = (win, count)
        return count <= limit, max(0, limit - count), reset_in

    def _prune(self, current_window: int) -> None:
        stale = [k for k, (w, _) in self._counters.items() if w != current_window]
        for k in stale:
            del self._counters[k]
        if len(self._counters) >= self.max_keys:
            # Still full within one window: drop everything rather than grow without bound.
            self._counters.clear()

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()


rate_limiter = FixedWindowRateLimiter()


def _header(scope: Scope, name: bytes) -> Optional[str]:
    for k, v in scope.get("headers", []):
        if k == name:
            return v.decode("latin-1")
    return None


class RateLimitMiddleware:
    """Reject clients that exceed per-minute request budgets with HTTP 429."""

    def __init__(self, app: ASGIApp, settings: Settings, auth_paths: Iterable[str]) -> None:
        self.app = app
        self.settings = settings
        self.auth_paths = tuple(auth_paths)

    def _client_ip(self, scope: Scope) -> str:
        if self.settings.TRUST_PROXY_HEADERS:
            real_ip = _header(scope, b"x-real-ip")
            if real_ip:
                return real_ip.strip()
        client = scope.get("client")
        return client[0] if client else "unknown"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not self.settings.RATE_LIMIT_ENABLED
            or scope.get("method") == "OPTIONS"
            # Health probes (load balancers, uptime monitors) must never be throttled.
            or scope.get("path", "").startswith("/health")
            # The mounted demo target is only exercised by the agent itself (loopback).
            or scope.get("path", "").startswith("/sample-api")
        ):
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        if path.startswith(self.auth_paths):
            bucket, limit = "auth", self.settings.RATE_LIMIT_AUTH_PER_MINUTE
        else:
            bucket, limit = "default", self.settings.RATE_LIMIT_DEFAULT_PER_MINUTE

        allowed, remaining, reset_in = await rate_limiter.hit(bucket, self._client_ip(scope), limit)
        if not allowed:
            body = json.dumps({"detail": "Too many requests. Please slow down and try again shortly."}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                        (b"retry-after", str(reset_in).encode()),
                        (b"x-ratelimit-limit", str(limit).encode()),
                        (b"x-ratelimit-remaining", b"0"),
                    ]
                    + SecurityHeadersMiddleware.api_headers(self.settings),
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-ratelimit-limit", str(limit).encode()))
                headers.append((b"x-ratelimit-remaining", str(remaining).encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


# Swagger UI / ReDoc load their assets from jsDelivr and run inline scripts.
_DOCS_CSP = (
    "default-src 'none'; "
    "script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src 'self' https://cdn.jsdelivr.net https://fonts.googleapis.com 'unsafe-inline'; "
    "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.redoc.ly; "
    "font-src https://fonts.gstatic.com; "
    "connect-src 'self'; worker-src blob:; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
_DOCS_PATHS = ("/docs", "/redoc")
# The React dashboard, when this server hosts it (SERVE_FRONTEND_DIR).
_DASHBOARD_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
_NON_DASHBOARD_PREFIXES = ("/api/", "/sample-api", "/health", "/openapi.json")


class SecurityHeadersMiddleware:
    """Attach defensive HTTP headers to every response (without overriding ones already set)."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    @staticmethod
    def api_headers(settings: Settings, csp: str = _API_CSP) -> List[Tuple[bytes, bytes]]:
        headers = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
            (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
            (b"cross-origin-opener-policy", b"same-origin"),
            (b"cross-origin-resource-policy", b"same-origin"),
            (b"content-security-policy", csp.encode()),
        ]
        if settings.is_production:
            headers.append((b"strict-transport-security", b"max-age=63072000; includeSubDomains"))
        return headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        if path.startswith(_DOCS_PATHS):
            csp = _DOCS_CSP
        elif self.settings.SERVE_FRONTEND_DIR and not path.startswith(_NON_DASHBOARD_PREFIXES):
            csp = _DASHBOARD_CSP
        else:
            csp = _API_CSP
        extra = self.api_headers(self.settings, csp)
        if path.startswith("/api/"):
            extra.append((b"cache-control", b"no-store"))
        elif path.startswith("/assets/"):
            extra.append((b"cache-control", b"public, max-age=31536000, immutable"))
        elif csp is _DASHBOARD_CSP:
            # The dashboard page names the current hashed assets, so browsers must revalidate
            # it on every visit or they keep showing the previous release after a deploy.
            extra.append((b"cache-control", b"no-cache"))

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {k.lower() for k, _ in headers}
                headers.extend((k, v) for k, v in extra if k not in existing)
                # Do not advertise the server implementation.
                headers = [(k, v) for k, v in headers if k.lower() != b"server"]
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class HeadRequestMiddleware:
    """Answer HEAD like GET, as HTTP requires. FastAPI only registers GET, so HEAD got a 405.

    Nothing has to remove the body: the web server never sends one in reply to HEAD.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "HEAD":
            scope = {**scope, "method": "GET"}
        await self.app(scope, receive, send)
