"""
Security regression tests: authentication, authorization (ownership), rate limiting,
security headers, CORS, input validation, error handling and parser hardening.
"""

import asyncio
import json
import time
from typing import AsyncGenerator, Dict

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes import auth as auth_routes
from app.api.routes import execution as execution_routes
from app.api.routes import generation as generation_routes
from app.api.routes import workflow as workflow_routes
from app.core.config import Settings, settings
from app.core.middleware import rate_limiter
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.ingestion.openapi_parser import OpenAPIParser
from app.models import Base, TestCase, TestResult, TestRun, User
from app.schemas.workflow import WorkflowExecutionRequest

from tests.conftest import TEST_USER_PASSWORD, test_engine, test_session_factory

API = "/api/v1"


def _register(client: TestClient, email: str, username: str) -> Dict[str, str]:
    resp = client.post(
        f"{API}/auth/register",
        json={"email": email, "username": username, "password": TEST_USER_PASSWORD},
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _create_project(client: TestClient, headers: Dict[str, str], name: str) -> str:
    resp = client.post(f"{API}/projects", json={"name": name}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def test_protected_routes_require_token(client: TestClient) -> None:
    anon = {"Authorization": ""}
    for method, path in [("get", "/projects"), ("post", "/projects"), ("get", "/projects/x/specs")]:
        resp = client.request(method.upper(), f"{API}{path}", headers=anon, json={"name": "abc"})
        assert resp.status_code == 401, (path, resp.text)
        assert resp.headers.get("www-authenticate") == "Bearer"


def test_invalid_and_tampered_tokens_rejected(client: TestClient) -> None:
    good = client.headers["Authorization"].split(" ", 1)[1]
    head, body, sig = good.split(".")
    tampered = f"{head}.{body}.{sig[:-2]}{'A' if sig[-2] != 'A' else 'B'}{sig[-1]}"
    for token in ["garbage", tampered, good + "x"]:
        resp = client.get(f"{API}/projects", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401


def test_token_signed_with_other_key_rejected(client: TestClient) -> None:
    import jwt

    forged = jwt.encode({"sub": "anything", "exp": 9999999999, "iat": 1, "type": "access"}, "wrong-key" * 8, algorithm="HS256")
    assert client.get(f"{API}/projects", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_alg_none_token_rejected(client: TestClient) -> None:
    import base64

    def b64(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    me = client.get(f"{API}/auth/me").json()
    unsigned = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': me['id'], 'exp': 9999999999, 'iat': 1, 'type': 'access'})}."
    assert client.get(f"{API}/projects", headers={"Authorization": f"Bearer {unsigned}"}).status_code == 401


def test_token_for_deleted_or_inactive_user_rejected(client: TestClient) -> None:
    me = client.get(f"{API}/auth/me").json()

    async def _deactivate() -> None:
        async with test_session_factory() as s:
            user = await s.get(User, me["id"])
            user.is_active = False
            await s.commit()

    asyncio.run(_deactivate())
    assert client.get(f"{API}/projects").status_code == 401
    ghost = create_access_token(subject="00000000-0000-0000-0000-000000000000")
    assert client.get(f"{API}/projects", headers={"Authorization": f"Bearer {ghost}"}).status_code == 401


def test_register_login_me_flow(client: TestClient) -> None:
    _register(client, "Alice@Example.com", "alice")
    # Email is normalised to lower case.
    resp = client.post(f"{API}/auth/login", json={"email": "alice@example.com", "password": TEST_USER_PASSWORD})
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer" and body["expires_in"] > 0
    assert "password" not in json.dumps(body).lower().replace("password_", "")
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == "alice@example.com"
    assert me.json()["is_admin"] is False


def test_login_failures_are_indistinguishable(client: TestClient) -> None:
    wrong_pw = client.post(f"{API}/auth/login", json={"email": "owner@example.com", "password": "nope-Nope-1"})
    no_user = client.post(f"{API}/auth/login", json={"email": "nobody@example.com", "password": "nope-Nope-1"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "weak@example.com", "username": "weak", "password": "short"},
        {"email": "weak@example.com", "username": "weak", "password": "alllowercaseletters"},
        {"email": "weak@example.com", "username": "weak", "password": "Aa1!" + "x" * 80},  # > 72 bytes
        {"email": "not-an-email", "username": "weak", "password": TEST_USER_PASSWORD},
        {"email": "weak@example.com", "username": "<script>", "password": TEST_USER_PASSWORD},
        {"email": "weak@example.com", "username": "weak", "password": TEST_USER_PASSWORD, "is_admin": True},
    ],
)
def test_register_rejects_invalid_input(client: TestClient, payload: dict) -> None:
    assert client.post(f"{API}/auth/register", json=payload).status_code == 422


def test_register_cannot_self_promote_or_duplicate(client: TestClient) -> None:
    resp = client.post(
        f"{API}/auth/register",
        json={"email": "owner@example.com", "username": "someone", "password": TEST_USER_PASSWORD},
    )
    assert resp.status_code == 409


def test_passwords_are_stored_as_bcrypt_hashes(client: TestClient) -> None:
    async def _load() -> User:
        async with test_session_factory() as s:
            return (await s.execute(select(User).where(User.email == "owner@example.com"))).scalar_one()

    user = asyncio.run(_load())
    assert user.password_hash != TEST_USER_PASSWORD
    assert user.password_hash.startswith("$2b$")
    assert verify_password(TEST_USER_PASSWORD, user.password_hash)
    assert not verify_password("wrong", user.password_hash)
    # Same password, different salt.
    assert hash_password(TEST_USER_PASSWORD) != hash_password(TEST_USER_PASSWORD)


def test_registration_can_be_disabled(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", False)
    resp = client.post(
        f"{API}/auth/register",
        json={"email": "late@example.com", "username": "late", "password": TEST_USER_PASSWORD},
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Authorization: users only see their own projects
# ---------------------------------------------------------------------------

def test_users_cannot_access_each_others_projects(client: TestClient, sample_spec_content: str) -> None:
    owner_project = _create_project(client, {}, "Owner Project")
    intruder = _register(client, "intruder@example.com", "intruder")

    listed = client.get(f"{API}/projects", headers=intruder).json()
    assert owner_project not in [p["id"] for p in listed]

    for path in [f"/projects/{owner_project}", f"/projects/{owner_project}/specs", f"/projects/{owner_project}/endpoints"]:
        assert client.get(f"{API}{path}", headers=intruder).status_code == 404

    upload = client.post(
        f"{API}/projects/{owner_project}/specs/upload",
        files={"file": ("spec.json", sample_spec_content, "application/json")},
        headers=intruder,
    )
    assert upload.status_code == 404

    # Same project name for another user creates a separate project, not access to the owner's.
    intruder_project = _create_project(client, intruder, "Owner Project")
    assert intruder_project != owner_project
    # Owner still has access.
    assert client.get(f"{API}/projects/{owner_project}").status_code == 200


def test_admin_can_see_all_projects(client: TestClient) -> None:
    owner_project = _create_project(client, {}, "Visible To Admin")
    admin_headers = _register(client, "admin@example.com", "admin1")

    async def _promote() -> None:
        async with test_session_factory() as s:
            admin = (await s.execute(select(User).where(User.email == "admin@example.com"))).scalar_one()
            admin.is_admin = True
            await s.commit()

    asyncio.run(_promote())
    assert owner_project in [p["id"] for p in client.get(f"{API}/projects", headers=admin_headers).json()]
    assert client.get(f"{API}/projects/{owner_project}", headers=admin_headers).status_code == 200


@pytest.fixture
def full_client() -> TestClient:
    """App with the run/generation/workflow routers mounted, to test their ownership checks."""
    mini = FastAPI()
    mini.include_router(auth_routes.router, prefix=API)
    mini.include_router(execution_routes.router, prefix=API)
    mini.include_router(generation_routes.router, prefix=API)
    mini.include_router(workflow_routes.router, prefix=API)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with test_session_factory() as session:
            yield session
            await session.commit()

    mini.dependency_overrides[get_db] = override_get_db
    with TestClient(mini, raise_server_exceptions=False) as c:
        yield c


def test_run_and_result_routes_enforce_project_ownership(
    client: TestClient, full_client: TestClient, sample_spec_content: str
) -> None:
    owner_project = _create_project(client, {}, "Owner Runs")
    up = client.post(
        f"{API}/projects/{owner_project}/specs/upload",
        files={"file": ("spec.json", sample_spec_content, "application/json")},
    )
    assert up.status_code == 201
    endpoint_id = up.json()["endpoints"][0]["id"]

    intruder = _register(client, "runs-intruder@example.com", "runsintruder")
    intruder_project = _create_project(client, intruder, "Intruder Project")

    async def _seed() -> tuple:
        async with test_session_factory() as s:
            tc = TestCase(
                project_id=owner_project, endpoint_id=endpoint_id, test_id_code="TC-1",
                name="t", category="positive", expected_status=200,
            )
            s.add(tc)
            await s.flush()
            run = TestRun(project_id=owner_project, run_uuid="run-owner-1", target_base_url="http://localhost:8000")
            s.add(run)
            await s.flush()
            res = TestResult(run_id=run.id, test_case_id=tc.id, status="passed", failure_category="none")
            s.add(res)
            await s.commit()
            return run.id, res.id

    run_id, result_id = asyncio.run(_seed())
    owner_headers = {"Authorization": client.headers["Authorization"]}

    # Owner can read their run and result.
    assert full_client.get(f"{API}/projects/{owner_project}/runs/{run_id}", headers=owner_headers).status_code == 200
    ok = full_client.get(f"{API}/projects/{owner_project}/runs/{run_id}/results/{result_id}", headers=owner_headers)
    assert ok.status_code == 200, ok.text

    # Intruder: direct access to the owner's project is 404.
    assert full_client.get(f"{API}/projects/{owner_project}/runs", headers=intruder).status_code == 404
    # Intruder: pivoting through their own project with the owner's run/result ids is 404.
    for path in [
        f"/projects/{intruder_project}/runs/{run_id}",
        f"/projects/{intruder_project}/runs/{run_id}/results",
        f"/projects/{intruder_project}/runs/{run_id}/results/{result_id}",
        f"/projects/{intruder_project}/runs/{run_id}/stream",
    ]:
        assert full_client.get(f"{API}{path}", headers=intruder).status_code == 404, path

    # Missing result id returns 404 instead of crashing.
    missing = full_client.get(f"{API}/projects/{owner_project}/runs/{run_id}/results/does-not-exist", headers=owner_headers)
    assert missing.status_code == 404

    # Intruder can't generate tests or run workflows against the owner's endpoint.
    gen = full_client.post(
        f"{API}/projects/{intruder_project}/generation/generate",
        json={"endpoint_id": endpoint_id}, headers=intruder,
    )
    assert gen.status_code == 404
    wf = full_client.post(
        f"{API}/projects/{intruder_project}/workflows/run",
        json={"endpoint_id": endpoint_id}, headers=intruder,
    )
    assert wf.status_code == 404
    assert full_client.get(f"{API}/projects/{owner_project}/runs").status_code == 401


# ---------------------------------------------------------------------------
# Input validation / SSRF
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "url",
    ["http://169.254.169.254/latest/meta-data", "file:///etc/passwd", "http://user:pw@localhost:8000", "gopher://localhost", "not a url"],
)
def test_workflow_rejects_unsafe_target_urls(url: str) -> None:
    with pytest.raises(ValueError):
        WorkflowExecutionRequest(endpoint_id="x", target_base_url=url)


def test_workflow_accepts_allowlisted_target() -> None:
    assert WorkflowExecutionRequest(endpoint_id="x", target_base_url="http://localhost:8001").target_base_url


def test_project_name_validation(client: TestClient) -> None:
    assert client.post(f"{API}/projects", json={"name": "bad\x00name"}).status_code == 422
    assert client.post(f"{API}/projects", json={"name": "!!!"}).status_code == 422
    # HTML is stored verbatim (escaping happens on output) and returned as JSON, never rendered.
    resp = client.post(f"{API}/projects", json={"name": "<img src=x onerror=alert(1)>"})
    assert resp.status_code == 201
    assert resp.headers["content-type"].startswith("application/json")


def test_oversized_spec_upload_rejected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _create_project(client, {}, "Upload Limits")
    monkeypatch.setattr(settings, "MAX_SPEC_FILE_SIZE_BYTES", 100)
    resp = client.post(
        f"{API}/projects/{project}/specs/upload",
        files={"file": ("big.json", "x" * 101, "application/json")},
    )
    assert resp.status_code == 413


def test_yaml_alias_bomb_is_never_expanded() -> None:
    """Nine nested aliases stand for a billion values. Wherever they are used, parsing has to stay
    quick and the result small (the oversized parts are left out)."""
    lines = ["openapi: 3.0.0", "info: {title: x, version: '1'}", "x-bomb:", "  l0: &l0 [a,a,a,a,a,a,a,a,a,a]"]
    for i in range(1, 9):
        lines.append(f"  l{i}: &l{i} [" + ",".join([f"*l{i - 1}"] * 10) + "]")
    lines += [
        "paths:", "  /x:", "    post:",
        "      summary: *l8", "      description: *l8", "      tags: [*l8, ok]",
        "      parameters: [{name: q, in: query, description: *l8, schema: {enum: *l8}}, {name: *l8, in: query}]",
        "      requestBody: {content: {application/json: {schema: {type: object, properties: {p: *l8}}}}}",
        "      responses: {'200': {description: *l8}}",
    ]
    started = time.perf_counter()
    endpoint = OpenAPIParser().parse("\n".join(lines)).endpoints[0]
    assert time.perf_counter() - started < 5
    assert len(json.dumps(vars(endpoint))) < 1_000_000
    assert endpoint.tags == ["ok"]


# ---------------------------------------------------------------------------
# Headers, CORS, rate limiting, errors, configuration
# ---------------------------------------------------------------------------

@pytest.fixture
def frozen_rate_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the limiter clock mid-window so a test can't straddle a minute boundary."""
    monkeypatch.setattr(rate_limiter, "clock", lambda: 1_800_000_030.0)
    rate_limiter.reset()
    yield
    rate_limiter.reset()


def test_security_headers_present(client: TestClient) -> None:
    resp = client.get(f"{API}/projects")
    h = resp.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in h["content-security-policy"]
    assert h["cache-control"] == "no-store"
    assert "server" not in h


def test_head_is_answered_like_get(client: TestClient) -> None:
    """Link checkers, uptime monitors and header scanners send HEAD, which used to get a 405."""
    head = client.head("/health/live")
    assert head.status_code == 200
    assert head.headers["x-content-type-options"] == "nosniff"
    assert client.head(f"{API}/projects", headers={"Authorization": ""}).status_code == 401  # still needs a token
    assert client.head(f"{API}/auth/login").status_code == 405  # there is no GET to answer like


def test_cors_only_allows_configured_origins(client: TestClient) -> None:
    preflight = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"}
    allowed = client.options(f"{API}/projects", headers={"Origin": "http://localhost:3000", **preflight})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert allowed.headers.get("access-control-allow-credentials") is None
    evil = client.options(f"{API}/projects", headers={"Origin": "https://evil.example", **preflight})
    assert "access-control-allow-origin" not in evil.headers


def test_login_is_rate_limited(client: TestClient, frozen_rate_window: None) -> None:
    rate_limiter.reset()
    codes = [
        client.post(f"{API}/auth/login", json={"email": "owner@example.com", "password": "Wrong-pass-1"}).status_code
        for _ in range(settings.RATE_LIMIT_AUTH_PER_MINUTE + 2)
    ]
    assert codes[: settings.RATE_LIMIT_AUTH_PER_MINUTE] == [401] * settings.RATE_LIMIT_AUTH_PER_MINUTE
    assert codes[-1] == 429
    blocked = client.post(f"{API}/auth/login", json={"email": "owner@example.com", "password": TEST_USER_PASSWORD})
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
    rate_limiter.reset()


def test_general_rate_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch, frozen_rate_window: None) -> None:
    rate_limiter.reset()
    monkeypatch.setattr(settings, "RATE_LIMIT_DEFAULT_PER_MINUTE", 3)
    codes = [client.get(f"{API}/projects").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    rate_limiter.reset()


def test_spoofed_forwarding_headers_ignored_by_default(client: TestClient, monkeypatch: pytest.MonkeyPatch, frozen_rate_window: None) -> None:
    rate_limiter.reset()
    monkeypatch.setattr(settings, "RATE_LIMIT_DEFAULT_PER_MINUTE", 2)
    codes = [client.get(f"{API}/projects", headers={"X-Real-IP": f"10.0.0.{i}"}).status_code for i in range(3)]
    assert codes[-1] == 429
    rate_limiter.reset()


def test_unhandled_errors_do_not_leak_details() -> None:
    from app.main import app

    @app.get("/__boom_for_test")
    def boom() -> None:
        raise RuntimeError("secret internal detail /etc/db-password")

    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            resp = c.get("/__boom_for_test")
        assert resp.status_code == 500
        assert resp.json() == {"detail": "Internal server error."}
        assert "secret" not in resp.text
    finally:
        app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") != "/__boom_for_test"]


def test_production_settings_are_enforced() -> None:
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", SECRET_KEY=None, _env_file=None)
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", SECRET_KEY="x" * 64, DEBUG=True, _env_file=None)
    with pytest.raises(ValueError):
        Settings(CORS_ORIGINS=["*"], _env_file=None)
    prod = Settings(ENVIRONMENT="production", SECRET_KEY="x" * 64, _env_file=None)
    assert prod.DEBUG is False and prod.docs_enabled is False
    assert Settings(GROQ_API_KEY='""', _env_file=None).GROQ_API_KEY is None
    assert Settings(_env_file=None).DEBUG is False
