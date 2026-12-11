"""
DevPilot AI - Password hashing and JWT access token utilities.
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import bcrypt
import jwt

from .config import settings

# bcrypt only uses the first 72 bytes of a password; longer inputs are rejected
# at the schema layer so two different long passwords can never collide.
BCRYPT_MAX_PASSWORD_BYTES = 72

# Pre-computed hash used to equalise timing when a login targets an unknown account.
_DUMMY_HASH = bcrypt.hashpw(b"devpilot-timing-equaliser", bcrypt.gensalt(rounds=settings.BCRYPT_ROUNDS))


class InvalidTokenError(Exception):
    """Raised when an access token is missing, malformed, expired or tampered with."""


def hash_password(password: str) -> str:
    """Hash a password with bcrypt and a per-password random salt."""
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {BCRYPT_MAX_PASSWORD_BYTES} bytes.")
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt(rounds=settings.BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Constant-time verification of a password against a bcrypt hash."""
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > BCRYPT_MAX_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(password_bytes, password_hash.encode("utf-8"))
    except ValueError:
        return False


def burn_password_check() -> None:
    """Spend the same time as a real check, so unknown accounts can't be detected by timing."""
    bcrypt.checkpw(b"devpilot-timing-equaliser-x", _DUMMY_HASH)


def create_access_token(
    subject: str,
    token_version: int = 0,
    extra_claims: Dict[str, Any] | None = None,
    expires_minutes: int | None = None,
) -> str:
    """Create a signed, expiring JWT access token for a user id.

    `token_version` must match the user's current version for the token to be accepted.
    """
    now = datetime.now(timezone.utc)
    claims: Dict[str, Any] = {
        "sub": subject,
        "ver": token_version,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=expires_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        "jti": uuid.uuid4().hex,
        "type": "access",
    }
    if extra_claims:
        claims.update({k: v for k, v in extra_claims.items() if k not in claims})
    return jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    """Validate signature, expiry and token type; return the claims."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid or expired token") from exc
    if (
        payload.get("type") != "access"
        or not isinstance(payload.get("sub"), str)
        or not isinstance(payload.get("ver"), int)
    ):
        raise InvalidTokenError("Invalid token claims")
    return payload


def generate_action_token() -> tuple[str, str]:
    """Return (token for the email link, SHA-256 hash to store in the database)."""
    token = secrets.token_urlsafe(32)
    return token, hash_action_token(token)


def hash_action_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


REPORT_LINK_TTL_MINUTES = 5


def create_report_link_token(user_id: str, project_id: str, run_id: str, token_version: int = 0) -> str:
    """Short-lived token that grants read access to ONE run report (for plain browser links)."""
    now = datetime.now(timezone.utc)
    claims = {
        "sub": user_id,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=REPORT_LINK_TTL_MINUTES),
        "type": "report",
        "ver": token_version,
        "scope": f"report:{project_id}:{run_id}",
    }
    return jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_report_link_token(token: str, project_id: str, run_id: str) -> Dict[str, Any]:
    """Validate a report-link token for exactly this project and run."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid or expired report link") from exc
    if payload.get("type") != "report" or payload.get("scope") != f"report:{project_id}:{run_id}":
        raise InvalidTokenError("Report link does not match this report")
    return payload
