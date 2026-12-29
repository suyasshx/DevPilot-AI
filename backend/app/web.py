"""
DevPilot AI - single-process hosting helpers (used by the live demo).

Lets one Python process serve everything a demo needs, with no containers or extra servers:

- the built React dashboard (SERVE_FRONTEND_DIR), as a single-page app, and
- the sample target API with its planted bugs (DEMO_MOUNT_SAMPLE_API), mounted at /sample-api.

Both are off by default; the regular API is unaffected.
"""

import asyncio
import importlib
import importlib.util
import logging
import os
import sys
from pathlib import Path
from typing import Any, Optional, Tuple

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .core.urls import is_under

logger = logging.getLogger(__name__)

SAMPLE_API_MOUNT_PATH = "/sample-api"
_SAMPLE_PACKAGE = "devpilot_sample_api"


def load_sample_api(sample_api_dir: Path) -> Tuple[FastAPI, Any]:
    """Import the sample API (its package is also called ``app``) under a separate name.

    Returns the FastAPI application and its in-memory database object.
    """
    package_dir = sample_api_dir / "app"
    if _SAMPLE_PACKAGE not in sys.modules:
        # Its accounts are public or thrown away, and the agent creates and signs in to many. At the
        # usual cost, hashing their passwords would take most of a small server's CPU.
        os.environ.setdefault("SAMPLE_API_BCRYPT_ROUNDS", "4")
        spec = importlib.util.spec_from_file_location(
            _SAMPLE_PACKAGE, package_dir / "__init__.py", submodule_search_locations=[str(package_dir)]
        )
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Sample API not found in {sample_api_dir}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[_SAMPLE_PACKAGE] = module
        spec.loader.exec_module(module)
    main = importlib.import_module(f"{_SAMPLE_PACKAGE}.main")
    database = importlib.import_module(f"{_SAMPLE_PACKAGE}.database")
    return main.app, database.db


async def sample_api_reset_loop(db: Any, interval_seconds: int) -> None:
    """Periodically restore the sample API's seed data (stock, users) for shared demos.

    Starlette does not run lifespan handlers of mounted apps, so the host runs this loop.
    """
    while True:
        await asyncio.sleep(interval_seconds)
        db.reset()


def sample_api_reset_interval() -> int:
    try:
        return int(os.environ.get("SAMPLE_API_RESET_INTERVAL_SECONDS", "0"))
    except ValueError:
        return 0


_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class LoopbackOnlyMiddleware:
    """Hide a path prefix from everyone except clients on this machine.

    The mounted sample API is a deliberately buggy demo target whose admin credentials are
    public. Only the QA agent (which calls it over loopback) may reach it; for anyone else
    it doesn't exist (404). Uses the real TCP peer address, never forwarding headers.
    Paths under `blocked` (relative to the prefix) are hidden from everyone, the agent
    included, so a crafted spec can't drive the agent into the target's admin controls.
    """

    def __init__(self, app: Any, prefix: str, blocked: tuple = ()) -> None:
        self.app = app
        self.prefix = prefix
        self.blocked = tuple(prefix.rstrip("/") + b for b in blocked)

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if path and is_under(path, self.prefix):
            client = scope.get("client")
            if not client or client[0] not in _LOOPBACK or any(is_under(path, b) for b in self.blocked):
                body = b'{"detail":"Not Found"}'
                await send({
                    "type": "http.response.start",
                    "status": 404,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
                })
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def add_frontend_routes(app: FastAPI, dist_dir: Path) -> None:
    """Serve the built dashboard: hashed assets, real files, and index.html for client routes.

    Register this last, so API routes and mounts take precedence.
    """
    dist_dir = dist_dir.resolve()
    index = dist_dir / "index.html"
    if not index.is_file():
        raise RuntimeError(f"SERVE_FRONTEND_DIR has no index.html: {dist_dir} (build the frontend first)")

    assets = dist_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="dashboard-assets")

    reserved = ("api/", "docs", "redoc", "openapi.json", "health", "sample-api")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def dashboard(full_path: str) -> FileResponse:
        if full_path.startswith(reserved):
            raise HTTPException(status_code=404, detail="Not Found")
        # Never serve dotfiles, and never leave the dist directory.
        if any(part.startswith(".") for part in Path(full_path).parts):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate: Optional[Path] = None
        if full_path:
            resolved = (dist_dir / full_path).resolve()
            if resolved.is_relative_to(dist_dir) and resolved.is_file():
                candidate = resolved
        return FileResponse(candidate or index)
