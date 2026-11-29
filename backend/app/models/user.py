"""
DevPilot AI - User Account ORM Model.
"""

import uuid
from typing import List, TYPE_CHECKING
from sqlalchemy import Boolean, String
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

    projects: Mapped[List["Project"]] = relationship("Project", back_populates="owner")
