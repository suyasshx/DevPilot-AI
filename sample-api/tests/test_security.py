"""
Security regression tests for the Sample Target API (the intentional, toggleable defects
are covered in test_defects.py; these tests cover everything that must ALWAYS be secure).
"""

from typing import Dict

import httpx
import jwt
import pytest

from app.auth import create_access_token, JWT_ALGORITHM
from app.database import db


def test_passwords_are_not_stored_in_plain_text() -> None:
    for user in db.users.values():
        assert "password" not in user
        assert user["password_hash"].startswith("$2b$")


def test_registered_password_is_hashed(client: httpx.Client) -> None:
    resp = client.post(
        "/users",
        json={"username": "hashme", "email": "hashme@example.com", "password": "Hash-Me-123", "role": "user"},
    )
    assert resp.status_code == 201
    stored = db.users[resp.json()["id"]]
    assert stored["password_hash"] != "Hash-Me-123" and stored["password_hash"].startswith("$2b$")
    login = client.post("/auth/login", json={"username": "hashme", "password": "Hash-Me-123"})
    assert login.status_code == 200


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/admin/defects", None),
        ("POST", "/admin/defects/toggle", {"defect_name": "auth_bypass_on_orders", "enabled": True}),
        ("POST", "/admin/reset", None),
    ],
)
def test_admin_routes_require_admin(
    client: httpx.Client, user_auth_headers: Dict[str, str], admin_auth_headers: Dict[str, str], method: str, path: str, body
) -> None:
    assert client.request(method, path, json=body).status_code == 401
    assert client.request(method, path, json=body, headers=user_auth_headers).status_code == 403
    assert client.request(method, path, json=body, headers=admin_auth_headers).status_code == 200


def test_forged_role_claim_does_not_grant_admin(client: httpx.Client) -> None:
    # Token for regular user 1 that claims role=admin: role is read from the DB, not the token.
    forged = create_access_token({"sub": "1", "username": "qa_user", "role": "admin"})
    resp = client.get("/admin/defects", headers={"Authorization": f"Bearer {forged}"})
    assert resp.status_code == 403


def test_token_signed_with_old_hardcoded_secret_rejected(client: httpx.Client) -> None:
    old_secret = "devpilot-insecure-sample-jwt-secret-do-not-use-in-production"
    token = jwt.encode({"sub": "2", "role": "admin", "exp": 9999999999}, old_secret, algorithm=JWT_ALGORITHM)
    assert client.get("/admin/defects", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_self_registration_cannot_create_admin(client: httpx.Client, admin_auth_headers: Dict[str, str]) -> None:
    payload = {"username": "sneaky", "email": "sneaky@example.com", "password": "Sneaky-123", "role": "admin"}
    assert client.post("/users", json=payload).status_code == 403
    # A real admin can.
    assert client.post("/users", json=payload, headers=admin_auth_headers).status_code == 201


def test_users_only_see_their_own_profile(
    client: httpx.Client, user_auth_headers: Dict[str, str], admin_auth_headers: Dict[str, str]
) -> None:
    assert client.get("/users/2").status_code == 401
    assert client.get("/users/1", headers=user_auth_headers).status_code == 200
    # Another user's profile is hidden as 404.
    assert client.get("/users/2", headers=user_auth_headers).status_code == 404
    assert client.get("/users/1", headers=admin_auth_headers).status_code == 200


def test_login_does_not_reveal_which_part_was_wrong(client: httpx.Client) -> None:
    bad_pw = client.post("/auth/login", json={"username": "qa_user", "password": "wrong"})
    bad_user = client.post("/auth/login", json={"username": "ghost", "password": "wrong"})
    assert bad_pw.status_code == bad_user.status_code == 401
    assert bad_pw.json() == bad_user.json()


def test_cors_is_not_wildcard(client: httpx.Client) -> None:
    resp = client.options(
        "/products",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert resp.headers.get("access-control-allow-origin") not in ("*", "https://evil.example")


def test_security_headers(client: httpx.Client) -> None:
    resp = client.get("/products")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
