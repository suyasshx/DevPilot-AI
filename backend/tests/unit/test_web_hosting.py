"""
Tests for single-process demo hosting: serving the dashboard and mounting the sample API.
"""

import os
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
