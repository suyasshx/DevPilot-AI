"""
Tests for session revocation, password change/reset, email verification, report links,
health checks and request ids.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Dict, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.routes import auth as auth_routes
from app.core.config import settings
from app.core.security import hash_action_token
from app.models import UserActionToken

from tests.conftest import TEST_USER_PASSWORD, test_session_factory

API = "/api/v1"
NEW_PASSWORD = "Brand-New-Passw0rd"


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, str]]:
    """Capture emails instead of sending them."""
    sent: List[Dict[str, str]] = []
    monkeypatch.setattr(auth_routes, "send_password_reset_email", lambda to, token: sent.append({"kind": "reset", "to": to, "token": token}))
    monkeypatch.setattr(auth_routes, "send_verification_email", lambda to, token: sent.append({"kind": "verify", "to": to, "token": token}))
    return sent


def _login(client: TestClient, password: str, email: str = "owner@example.com") -> int:
    return client.post(f"{API}/auth/login", json={"email": email, "password": password}, headers={"Authorization": ""}).status_code


def test_logout_all_revokes_existing_tokens(client: TestClient) -> None:
    old = dict(client.headers)
    assert client.get(f"{API}/projects").status_code == 200
    assert client.post(f"{API}/auth/logout-all").status_code == 204
    assert client.get(f"{API}/projects", headers=old).status_code == 401
    # Logging in again issues a token for the new version.
    resp = client.post(f"{API}/auth/login", json={"email": "owner@example.com", "password": TEST_USER_PASSWORD})
    assert client.get(f"{API}/projects", headers={"Authorization": f"Bearer {resp.json()['access_token']}"}).status_code == 200


def test_change_password(client: TestClient) -> None:
    wrong = client.post(f"{API}/auth/change-password", json={"current_password": "nope", "new_password": NEW_PASSWORD})
    assert wrong.status_code == 400
    weak = client.post(f"{API}/auth/change-password", json={"current_password": TEST_USER_PASSWORD, "new_password": "weak"})
    assert weak.status_code == 422

    old_headers = dict(client.headers)
    ok = client.post(f"{API}/auth/change-password", json={"current_password": TEST_USER_PASSWORD, "new_password": NEW_PASSWORD})
    assert ok.status_code == 200
    # Old session is signed out, the returned token works.
    assert client.get(f"{API}/projects", headers=old_headers).status_code == 401
    assert client.get(f"{API}/projects", headers={"Authorization": f"Bearer {ok.json()['access_token']}"}).status_code == 200
    assert _login(client, TEST_USER_PASSWORD) == 401
    assert _login(client, NEW_PASSWORD) == 200


def test_password_reset_flow(client: TestClient, outbox: List[Dict[str, str]]) -> None:
    unknown = client.post(f"{API}/auth/password-reset/request", json={"email": "nobody@example.com"})
    known = client.post(f"{API}/auth/password-reset/request", json={"email": "OWNER@example.com"})
    # Identical responses: the endpoint does not reveal which emails have accounts.
    assert unknown.status_code == known.status_code == 202
    assert unknown.json() == known.json()
    assert [m["to"] for m in outbox] == ["owner@example.com"]
    token = outbox[0]["token"]

    # Only the hash is stored.
    async def _stored() -> List[str]:
        async with test_session_factory() as s:
            return list((await s.execute(select(UserActionToken.token_hash))).scalars())

    stored = asyncio.run(_stored())
    assert token not in stored and hash_action_token(token) in stored

    old_headers = dict(client.headers)
    resp = client.post(f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PASSWORD})
    assert resp.status_code == 200
    assert _login(client, NEW_PASSWORD) == 200
    assert _login(client, TEST_USER_PASSWORD) == 401
    # Existing sessions are signed out.
    assert client.get(f"{API}/projects", headers=old_headers).status_code == 401
    # Links are single-use.
    again = client.post(f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": "Another-Passw0rd"})
    assert again.status_code == 400


def test_new_reset_link_invalidates_older_one(client: TestClient, outbox: List[Dict[str, str]]) -> None:
    client.post(f"{API}/auth/password-reset/request", json={"email": "owner@example.com"})
    client.post(f"{API}/auth/password-reset/request", json={"email": "owner@example.com"})
    first, second = outbox[0]["token"], outbox[1]["token"]
    assert client.post(f"{API}/auth/password-reset/confirm", json={"token": first, "new_password": NEW_PASSWORD}).status_code == 400
    assert client.post(f"{API}/auth/password-reset/confirm", json={"token": second, "new_password": NEW_PASSWORD}).status_code == 200


def test_expired_and_bogus_reset_links_rejected(client: TestClient, outbox: List[Dict[str, str]]) -> None:
    client.post(f"{API}/auth/password-reset/request", json={"email": "owner@example.com"})
    token = outbox[0]["token"]

    async def _expire() -> None:
        async with test_session_factory() as s:
            rec = (await s.execute(select(UserActionToken))).scalar_one()
            rec.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            await s.commit()

    asyncio.run(_expire())
    assert client.post(f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PASSWORD}).status_code == 400
    bogus = client.post(f"{API}/auth/password-reset/confirm", json={"token": "x" * 43, "new_password": NEW_PASSWORD})
    assert bogus.status_code == 400
    assert _login(client, TEST_USER_PASSWORD) == 200


def test_required_email_verification(client: TestClient, outbox: List[Dict[str, str]], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", True)
    reg = client.post(
        f"{API}/auth/register",
        json={"email": "verify@example.com", "username": "verifyme", "password": TEST_USER_PASSWORD},
        headers={"Authorization": ""},
    )
    assert reg.status_code == 202 and "access_token" not in reg.json()
    # Correct password but unverified: told to confirm first.
    assert _login(client, TEST_USER_PASSWORD, "verify@example.com") == 403
    # Resend issues a fresh link and invalidates the first.
    assert client.post(f"{API}/auth/verify-email/resend", json={"email": "verify@example.com"}).status_code == 202
    first, latest = outbox[0]["token"], outbox[-1]["token"]
    assert client.post(f"{API}/auth/verify-email/confirm", json={"token": first}).status_code == 400
    assert client.post(f"{API}/auth/verify-email/confirm", json={"token": latest}).status_code == 200
    assert _login(client, TEST_USER_PASSWORD, "verify@example.com") == 200


def test_report_links_are_scoped_and_revocable(client: TestClient, sample_spec_content: str) -> None:
    project = client.post(f"{API}/projects", json={"name": "Report Links"}).json()["id"]
    up = client.post(
        f"{API}/projects/{project}/specs/upload",
        files={"file": ("spec.json", sample_spec_content, "application/json")},
    )
    endpoint_id = up.json()["endpoints"][0]["id"]
    wf = client.post(f"{API}/projects/{project}/workflows/run", json={"endpoint_id": endpoint_id, "categories": ["positive"]})
    assert wf.status_code == 201, wf.text
    run_uuid = wf.json()["run_uuid"]

    link = client.post(f"{API}/projects/{project}/runs/{run_uuid}/report-link")
    assert link.status_code == 200
    view_url = link.json()["view_url"]

    anon = {"Authorization": ""}
    page = client.get(view_url, headers=anon)
    assert page.status_code == 200 and "<!DOCTYPE html>" in page.text
    assert "sandbox" in page.headers["content-security-policy"]
    assert client.get(link.json()["download_url"], headers=anon).status_code == 200

    # No token at all, a tampered token, or a token used for another run: rejected.
    base = view_url.split("?")[0]
    assert client.get(base, headers=anon).status_code == 401
    assert client.get(view_url[:-3] + "abc", headers=anon).status_code == 401
    other_run = base.replace("/runs/", "/runs/x").split("/report.html")[0] + "/report.html?" + view_url.split("?")[1]
    assert client.get(other_run, headers=anon).status_code == 401

    # Signing out everywhere revokes outstanding report links too.
    client.post(f"{API}/auth/logout-all")
    assert client.get(view_url, headers=anon).status_code == 401


def test_health_and_request_id(client: TestClient) -> None:
    ready = client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["checks"]["database"] == "ok"
    assert client.get("/health/live").json() == {"status": "alive"}
    resp = client.get(f"{API}/projects")
    assert len(resp.headers["x-request-id"]) == 32
    assert client.get(f"{API}/projects", headers={"X-Request-ID": "trace-123"}).headers["x-request-id"] == "trace-123"
    # Junk request ids are replaced, not echoed.
    assert client.get(f"{API}/projects", headers={"X-Request-ID": "bad id\x01"}).headers["x-request-id"] != "bad id\x01"


def test_health_reports_database_outage(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as main_module

    async def _down() -> str:
        return "unavailable"

    monkeypatch.setattr(main_module, "check_database", _down)
    resp = client.get("/health")
    assert resp.status_code == 503 and resp.json()["status"] == "unhealthy"
