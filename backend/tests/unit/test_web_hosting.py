"""
Tests for single-process demo hosting: serving the dashboard and mounting the sample API.
"""

import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.web import add_frontend_routes, load_sample_api

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>Dashboard</title>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log('ok')", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=nope", encoding="utf-8")
    (tmp_path.parent / "outside.txt").write_text("outside", encoding="utf-8")
    return tmp_path


def test_dashboard_routes(dist: Path) -> None:
    app = FastAPI()

    @app.get("/api/v1/ping")
    def ping() -> dict:
        return {"pong": True}

    add_frontend_routes(app, dist)
    c = TestClient(app)
    assert "Dashboard" in c.get("/").text
    assert "Dashboard" in c.get("/runs/some/client/route").text  # SPA fallback
    assert c.get("/assets/app.js").text == "console.log('ok')"
    assert c.get("/favicon.svg").text == "<svg/>"
    assert c.get("/api/v1/ping").json() == {"pong": True}  # API routes win
    assert c.get("/api/v1/unknown").status_code == 404  # no HTML for unknown API paths
    assert c.get("/.env").status_code == 404
    assert c.get("/assets/.env").status_code == 404
    escaped = c.get("/../outside.txt")
    assert "outside" not in escaped.text


def test_dashboard_requires_build(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        add_frontend_routes(FastAPI(), tmp_path)


def test_sample_api_mounts_under_its_own_package_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_API_DEFECTS", "broken_schema_on_products")
    sample_app, db = load_sample_api(REPO_ROOT / "sample-api")
    host = FastAPI()
    host.mount("/sample-api", sample_app)
    c = TestClient(host)
    assert c.get("/sample-api/health").json()["status"] == "healthy"
    # The backend's own `app` package is untouched by loading the sample API's `app` package.
    import app.main  # noqa: F401
    assert "devpilot_sample_api" in __import__("sys").modules
    assert hasattr(db, "reset") and db.products


def test_mounted_sample_api_hashes_its_demo_passwords_cheaply(monkeypatch: pytest.MonkeyPatch) -> None:
    """At the normal cost, hashing took most of the CPU of the small server the live demo runs on."""
    def fresh_hash() -> str:
        for name in [n for n in sys.modules if n.split(".")[0] == "devpilot_sample_api"]:
            monkeypatch.delitem(sys.modules, name)
        _, db = load_sample_api(REPO_ROOT / "sample-api")
        return db.users[1]["password_hash"]

    monkeypatch.delenv("SAMPLE_API_BCRYPT_ROUNDS", raising=False)
    assert fresh_hash().startswith("$2b$04$")
    monkeypatch.setenv("SAMPLE_API_BCRYPT_ROUNDS", "5")  # an explicit setting wins
    assert fresh_hash().startswith("$2b$05$")


def test_mounted_sample_api_is_loopback_only() -> None:
    """The demo target (public admin password) must not be reachable from the internet."""
    from app.web import LoopbackOnlyMiddleware

    host = FastAPI()

    @host.get("/sample-api/admin/defects")
    def admin() -> dict:
        return {"secret": True}

    @host.get("/sample-apix")
    def other() -> dict:
        return {"ok": True}

    host.add_middleware(LoopbackOnlyMiddleware, prefix="/sample-api")
    remote = TestClient(host, client=("203.0.113.7", 50000))
    assert remote.get("/sample-api/admin/defects").status_code == 404
    assert remote.get("/sample-api").status_code == 404
    assert remote.get("/sample-apix").json() == {"ok": True}  # only the exact prefix is guarded
    spoofed = remote.get("/sample-api/admin/defects", headers={"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"})
    assert spoofed.status_code == 404
    local = TestClient(host, client=("127.0.0.1", 50000))
    assert local.get("/sample-api/admin/defects").json() == {"secret": True}

    # With admin blocked, not even this machine (the QA agent) reaches it, however it's spelled.
    guarded = FastAPI()
    guarded.get("/sample-api/admin/defects")(admin)
    guarded.get("/sample-api/products")(other)
    guarded.add_middleware(LoopbackOnlyMiddleware, prefix="/sample-api", blocked=("/admin",))
    agent = TestClient(guarded, client=("127.0.0.1", 50000))
    assert agent.get("/sample-api/products").json() == {"ok": True}
    for path in ("/sample-api/admin/defects", "/sample-api/%61dmin/defects", "/sample-api//admin/defects", "/sample-api/ADMIN/defects"):
        assert agent.get(path).status_code == 404, path


def test_old_development_database_gets_new_columns(tmp_path: Path) -> None:
    """A local SQLite DB created before a column existed is upgraded on startup."""
    import asyncio

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.db.session import _add_missing_columns

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'old.db'}")

    async def scenario() -> list:
        async with engine.begin() as conn:
            await conn.execute(text(
                "CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, email VARCHAR(254) NOT NULL, "
                "username VARCHAR(50) NOT NULL, password_hash VARCHAR(128) NOT NULL, is_active BOOLEAN NOT NULL, "
                "is_admin BOOLEAN NOT NULL, email_verified BOOLEAN NOT NULL, token_version INTEGER NOT NULL, "
                "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
            ))
            await conn.execute(text(
                "INSERT INTO users VALUES ('u1','a@b.co','alice','x',1,0,1,0,'2026-01-01','2026-01-01')"
            ))
            await conn.run_sync(_add_missing_columns)
            rows = (await conn.execute(text("SELECT username, is_demo FROM users"))).all()
        await engine.dispose()
        return rows

    assert asyncio.run(scenario()) == [("alice", 0)]


def test_alembic_managed_database_is_left_to_migrations(tmp_path: Path) -> None:
    """Startup must not add columns to a database Alembic manages, or its upgrade would fail."""
    import asyncio

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.db.session import _add_missing_columns

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'managed.db'}")

    async def scenario() -> list:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)"))
            await conn.execute(text("INSERT INTO alembic_version VALUES ('0001')"))
            await conn.execute(text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, username VARCHAR(50))"))
            await conn.run_sync(_add_missing_columns)
            columns = [row[1] for row in (await conn.execute(text("PRAGMA table_info(users)"))).all()]
        await engine.dispose()
        return columns

    assert asyncio.run(scenario()) == ["id", "username"]


def test_dashboard_page_is_revalidated_but_assets_are_cached(dist: Path) -> None:
    """After a deploy the browser must fetch the new index.html, which points at the new assets."""
    from app.core.config import settings
    from app.core.middleware import SecurityHeadersMiddleware

    app = FastAPI()

    @app.get("/api/v1/ping")
    def ping() -> dict:
        return {"pong": True}

    add_frontend_routes(app, dist)
    app.add_middleware(SecurityHeadersMiddleware, settings=settings.model_copy(update={"SERVE_FRONTEND_DIR": str(dist)}))
    c = TestClient(app)
    assert c.get("/").headers["cache-control"] == "no-cache"
    assert c.get("/runs").headers["cache-control"] == "no-cache"  # client-side routes serve index.html
    assert "immutable" in c.get("/assets/app.js").headers["cache-control"]
    assert c.get("/api/v1/ping").headers["cache-control"] == "no-store"
