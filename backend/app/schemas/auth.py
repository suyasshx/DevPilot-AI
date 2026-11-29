"""
DevPilot AI - Authentication Schemas.
"""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from ..core.security import BCRYPT_MAX_PASSWORD_BYTES
from .validators import reject_control_chars

USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,50}$"


class UserRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., max_length=254)
    username: str = Field(..., pattern=USERNAME_PATTERN, examples=["qa_lead"])
    password: str = Field(..., min_length=10, description="10+ characters, at most 72 bytes")

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("password")
    @classmethod
    def _password_strength(cls, v: str) -> str:
        reject_control_chars(v)
        if len(v.encode("utf-8")) > BCRYPT_MAX_PASSWORD_BYTES:
            raise ValueError(f"Password must be at most {BCRYPT_MAX_PASSWORD_BYTES} bytes.")
        if v.strip() != v:
            raise ValueError("Password must not start or end with whitespace.")
        classes = sum(
            [
                any(c.islower() for c in v),
                any(c.isupper() for c in v),
                any(c.isdigit() for c in v),
                any(not c.isalnum() for c in v),
            ]
        )
        if classes < 3:
            raise ValueError("Password must contain at least 3 of: lowercase, uppercase, digit, symbol.")
        return v


class UserLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., max_length=254)
    password: str = Field(..., min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, v: str) -> str:
        return v.strip().lower()


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    username: str
    is_admin: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Token lifetime in seconds")
    user: UserResponse
