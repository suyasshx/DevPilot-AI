"""
Tests for the public demo mode: throwaway accounts, showcase seeding, cleanup and limits.
"""

import asyncio
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import settings
from app.db.base import utc_now
from app.models import Project, User
from app.services import demo_service

from tests.conftest import test_session_factory

API = "/api/v1"


@pytest.fixture
def demo_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DEMO_MODE", True)

    async def _no_target() -> None:  # the sample API isn't running in unit tests
        return None

    monkeypatch.setattr(demo_service, "demo_target_token", _no_target)


def _start_demo(client: TestClient) -> dict:
    resp = client.post(f"{API}/auth/demo", headers={"Authorization": ""})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_demo_disabled_by_default(client: TestClient) -> None:
    assert client.post(f"{API}/auth/demo").status_code == 404
    assert client.get(f"{API}/meta").json()["demo_mode"] is False


def test_demo_account_gets_private_showcase(client: TestClient, demo_on: None) -> None:
    assert client.get(f"{API}/meta").json() == {
        "demo_mode": True, "demo_target_base_url": settings.DEMO_TARGET_BASE_URL, "registration_open": True,
    }
    first = _start_demo(client)
    assert first["user"]["is_demo"] is True
    h1 = {"Authorization": f"Bearer {first['access_token']}"}
    projects = client.get(f"{API}/projects", headers=h1).json()
    assert [p["name"] for p in projects] == [demo_service.SHOWCASE_PROJECT_NAME]
    pid = projects[0]["id"]
    assert len(client.get(f"{API}/projects/{pid}/endpoints", headers=h1).json()) == 10
    docs = client.get(f"{API}/projects/{pid}/knowledge", headers=h1).json()
    assert {d["doc_type"] for d in docs} == {"qa_guideline", "bug_report"}

    # A second visitor gets their own account and cannot see the first one's project.
    second = _start_demo(client)
    h2 = {"Authorization": f"Bearer {second['access_token']}"}
    assert client.get(f"{API}/projects/{pid}", headers=h2).status_code == 404


def test_whole_api_run_starts_in_the_background(client: TestClient, demo_on: None, hotel, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _token() -> str:
        return "any"

    monkeypatch.setattr(demo_service, "demo_target_token", _token)
    monkeypatch.setattr(settings, "DEMO_TARGET_BASE_URL", hotel.url)  # any reachable API will do
    demo = _start_demo(client)
    h = {"Authorization": f"Bearer {demo['access_token']}"}
    pid = client.get(f"{API}/projects", headers=h).json()[0]["id"]
    for _ in range(200):
        runs = client.get(f"{API}/projects/{pid}/runs", headers=h).json()["items"]
        if all(r["status"] == "completed" for r in runs):
            break
        time.sleep(0.05)
    assert [r["summary_metrics"]["scope"]["label"] for r in runs] == ["10 endpoints", "POST /orders", "GET /products"]
    assert [r["status"] for r in runs] == ["completed"] * 3
    skipped = client.get(f"{API}/projects/{pid}/runs/{runs[0]['id']}", headers=h).json()["summary_metrics"]["skipped_endpoints"]
    assert {e["path"] for e in skipped} == {"/admin/defects", "/admin/defects/toggle", "/admin/reset"}


def test_demo_accounts_are_locked_down(client: TestClient, demo_on: None) -> None:
    demo = _start_demo(client)
    h = {"Authorization": f"Bearer {demo['access_token']}"}
    assert client.post(f"{API}/auth/logout-all", headers=h).status_code == 403
    change = {"current_password": "x", "new_password": "Brand-New-Passw0rd"}
    assert client.post(f"{API}/auth/change-password", headers=h, json=change).status_code == 403
    # No password can open a demo account.
    login = {"email": demo["user"]["email"], "password": "!demo-account-no-password"}
    assert client.post(f"{API}/auth/login", json=login, headers={"Authorization": ""}).status_code in (401, 422)


def test_expired_and_excess_demo_accounts_are_removed(client: TestClient, demo_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    old = _start_demo(client)

    async def _age() -> None:
        async with test_session_factory() as s:
            user = await s.get(User, old["user"]["id"])
            user.created_at = utc_now() - timedelta(hours=settings.DEMO_ACCOUNT_TTL_HOURS + 1)
            await s.commit()

    asyncio.run(_age())
    _start_demo(client)

    async def _counts() -> tuple:
        async with test_session_factory() as s:
            users = (await s.execute(select(func.count(User.id)).where(User.is_demo.is_(True)))).scalar_one()
            gone = await s.get(User, old["user"]["id"])
            orphans = (await s.execute(select(func.count(Project.id)).where(Project.owner_id.is_(None)))).scalar_one()
            return users, gone, orphans

    users, gone, orphans = asyncio.run(_counts())
    assert gone is None and users == 1 and orphans == 0
    # Regular accounts are never touched by demo cleanup.
    assert client.get(f"{API}/projects").status_code == 200

    monkeypatch.setattr(settings, "DEMO_MAX_ACCOUNTS", 2)
    monkeypatch.setattr(demo_service, "DEMO_SEED_GRACE", timedelta(0))
    for _ in range(3):
        _start_demo(client)
    users, _, _ = asyncio.run(_counts())
    assert users == 2


def test_demo_target_token_only_for_bundled_target(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.schemas.workflow import WorkflowExecutionRequest

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    monkeypatch.setattr(settings, "DEMO_TARGET_BASE_URL", "http://127.0.0.1:8001")

    async def _token() -> str:
        return "demo-token"

    monkeypatch.setattr(demo_service, "demo_target_token", _token)
    req = lambda url, tok=None: WorkflowExecutionRequest(endpoint_id="x", target_base_url=url, auth_token_override=tok)  # noqa: E731
    run = asyncio.run
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:8001"))) == "demo-token"
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:8001/"))) == "demo-token"
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:9999"))) is None
    assert run(demo_service.demo_target_token_for(req("http://localhost:8001"))) is None
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:8001", "mine"))) is None
    # Mounted sample API: only URLs under its base path get the token.
    monkeypatch.setattr(settings, "DEMO_TARGET_BASE_URL", "http://127.0.0.1:8000/sample-api")
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:8000/sample-api"))) == "demo-token"
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:8000/sample-api/"))) == "demo-token"
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:8000"))) is None
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:8000/sample-apix"))) is None
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    assert run(demo_service.demo_target_token_for(req("http://127.0.0.1:8000/sample-api"))) is None


def test_periodic_cleanup_keeps_accounts_within_the_cap(client: TestClient, demo_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DEMO_MAX_ACCOUNTS", 2)
    monkeypatch.setattr(demo_service, "DEMO_SEED_GRACE", timedelta(0))
    for _ in range(2):
        _start_demo(client)

    async def _cleanup(making_room: bool) -> int:
        async with test_session_factory() as s:
            removed = await demo_service.cleanup_demo_accounts(s, making_room=making_room)
            await s.commit()
            return removed

    assert asyncio.run(_cleanup(False)) == 0  # at the cap: nothing to remove on a schedule
    assert asyncio.run(_cleanup(True)) == 1   # a new sign-up frees one slot


def test_demo_agent_stays_inside_the_sample_api(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent.executor import TestHarnessExecutor

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    monkeypatch.setattr(settings, "DEMO_TARGET_BASE_URL", "http://127.0.0.1:8000/sample-api")
    check = TestHarnessExecutor("http://127.0.0.1:8000/sample-api", allowed_hosts=["127.0.0.1"])._validate_host_security

    check("http://127.0.0.1:8000/sample-api/orders")
    check("http://127.0.0.1:8000/sample-api/users/1")
    check("http://127.0.0.1:8000/sample-api/administrators")  # only the admin section itself is off limits
    for url in (
        "http://127.0.0.1:8000/sample-api/%61dmin/defects",     # percent-encoded
        "http://127.0.0.1:8000/sample-api/%2561dmin/defects",   # double-encoded
        "http://127.0.0.1:8000/sample-api//admin/defects",
        "http://127.0.0.1:8000/sample-api/Admin/defects",
        "http://127.0.0.1:8000/sample-api/admin/defects",       # demo target's admin controls
        "http://127.0.0.1:8000/sample-api/admin",
        "http://127.0.0.1:8000/sample-api/../api/v1/projects",  # escapes the base path
        "http://127.0.0.1:8000/sample-api/%2e%2e/api/v1/projects",
        "http://127.0.0.1:8000/api/v1/projects",                # this server's own API
        "http://127.0.0.1:6379/",                               # another local port
    ):
        with pytest.raises(ValueError):
            check(url)

    monkeypatch.setattr(settings, "DEMO_MODE", False)
    check("http://127.0.0.1:8000/api/v1/projects")  # self-hosted installs may target anything allowed
    with pytest.raises(ValueError):
        check("http://127.0.0.1:8000/x/../y")


def test_new_accounts_are_not_evicted_while_seeding(client: TestClient, demo_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DEMO_MAX_ACCOUNTS", 2)
    first, second = _start_demo(client), _start_demo(client)
    busy = client.post(f"{API}/auth/demo", headers={"Authorization": ""})
    assert busy.status_code == 503 and busy.headers["retry-after"] == "300"

    async def _ids() -> set:
        async with test_session_factory() as s:
            return set((await s.execute(select(User.id).where(User.is_demo.is_(True)))).scalars())

    assert asyncio.run(_ids()) == {first["user"]["id"], second["user"]["id"]}


def test_concurrent_demo_signups_respect_the_cap(client: TestClient, demo_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DEMO_MAX_ACCOUNTS", 3)
    monkeypatch.setattr(demo_service, "_admission_lock", asyncio.Lock())  # fresh lock for this event loop

    async def _slow_seed(db, user) -> None:  # yields, so sign-ups really interleave
        await asyncio.sleep(0.01)

    monkeypatch.setattr(demo_service, "seed_showcase_project", _slow_seed)

    async def _one() -> bool:
        async with test_session_factory() as s:
            try:
                await demo_service.create_demo_account(s)
                return True
            except demo_service.DemoCapacityError:
                return False

    async def _burst() -> tuple:
        results = await asyncio.gather(*(_one() for _ in range(6)))
        async with test_session_factory() as s:
            users = (await s.execute(select(func.count(User.id)).where(User.is_demo.is_(True)))).scalar_one()
        return results, users

    results, users = asyncio.run(_burst())
    assert results.count(True) == 3 and users == 3


def test_demo_session_lasts_as_long_as_the_account(client: TestClient, demo_on: None) -> None:
    import jwt

    data = _start_demo(client)
    assert data["expires_in"] == settings.DEMO_ACCOUNT_TTL_HOURS * 3600
    claims = jwt.decode(data["access_token"], options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] == settings.DEMO_ACCOUNT_TTL_HOURS * 3600


def test_failed_seeding_frees_the_slot(client: TestClient, demo_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _broken_seed(db, user) -> None:
        raise RuntimeError("seeding failed")

    monkeypatch.setattr(demo_service, "seed_showcase_project", _broken_seed)

    async def _attempt() -> int:
        async with test_session_factory() as s:
            with pytest.raises(RuntimeError):
                await demo_service.create_demo_account(s)
        async with test_session_factory() as s:
            return (await s.execute(select(func.count(User.id)).where(User.is_demo.is_(True)))).scalar_one()

    assert asyncio.run(_attempt()) == 0
