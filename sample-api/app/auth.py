"""
DevPilot AI - Authentication, password hashing & JWT utilities for Sample Target API.
"""

import logging
import os
import secrets
from typing import Optional, Dict, Any
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from .database import db

logger = logging.getLogger(__name__)

# Signing key comes from the environment. If unset, a random per-process key is used,
# so tokens never verify against a key that is published in the repository.
JWT_SECRET_KEY = os.environ.get("SAMPLE_API_JWT_SECRET") or secrets.token_urlsafe(64)
if not os.environ.get("SAMPLE_API_JWT_SECRET"):
    logger.warning("SAMPLE_API_JWT_SECRET is not set; using a temporary random signing key.")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60
BCRYPT_ROUNDS = int(os.environ.get("SAMPLE_API_BCRYPT_ROUNDS", "12"))
BCRYPT_MAX_PASSWORD_BYTES = 72

security_scheme = HTTPBearer(auto_error=False)

_DUMMY_HASH = bcrypt.hashpw(b"sample-api-timing-equaliser", bcrypt.gensalt(rounds=4))


def hash_password(password: str) -> str:
    """Hash a password with bcrypt (random per-password salt)."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(password: str, password_hash: Optional[str]) -> bool:
    """Constant-time password check. Always performs a bcrypt comparison."""
    password_bytes = password.encode("utf-8")
    if not password_hash or len(password_bytes) > BCRYPT_MAX_PASSWORD_BYTES:
        bcrypt.checkpw(b"x", _DUMMY_HASH)
        return False
    try:
        return bcrypt.checkpw(password_bytes, password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Create a signed JWT access token."""
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire, "iat": now})
    return jwt.encode(to_encode, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and validate a JWT access token."""
    try:
        return jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM], options={"require": ["exp", "sub"]})
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)) -> Dict[str, Any]:
    """Dependency for securing authenticated endpoints."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    try:
        user = db.users.get(int(user_id))
    except (TypeError, ValueError):
        user = None
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.get("is_active", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    return user


def get_optional_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)) -> Optional[Dict[str, Any]]:
    """Return the authenticated user if a token is supplied, else None. Invalid tokens still raise 401."""
    if not credentials or not credentials.credentials:
        return None
    return get_current_user(credentials)


def require_admin(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Dependency restricting a route to users whose stored role is 'admin'.

    The role is read from the user record, never from the token claims.
    """
    if current_user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required",
        )
    return current_user
