"""
DevPilot AI - User Account ORM Model.
"""

import uuid
from datetime import datetime
from typing import List, Optional, TYPE_CHECKING
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, false
from sqlalchemy.orm import Mapped, mapped_column, relationship
from ..db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .project import Project


class User(Base, TimestampMixin):
    """Registered platform user. Passwords are stored only as bcrypt hashes."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True, nullable=False)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Admins can see every project. There is deliberately no API to grant this;
    # set it directly in the database for trusted accounts.
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Incremented on password change/reset and "sign out everywhere": every access token
    # carries the version it was issued with, so older tokens stop working immediately.
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Throwaway "Try the live demo" account (deleted automatically after a while).
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)

    projects: Mapped[List["Project"]] = relationship("Project", back_populates="owner")


class UserActionToken(Base, TimestampMixin):
    """Single-use, expiring token for password reset or email verification.

    Only a SHA-256 hash of the token is stored, so a database leak does not expose
    usable reset links.
    """

    __tablename__ = "user_action_tokens"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False, comment="password_reset | email_verify")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
