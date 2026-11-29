"""
DevPilot AI - Project ORM Model.
"""

import uuid
from typing import List, Optional, TYPE_CHECKING
from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from ..core.text import slugify
from ..db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .spec import ApiSpecification
    from .test_case import TestCase
    from .execution import TestRun
    from .knowledge import KnowledgeDocument
    from .user import User


class Project(Base, TimestampMixin):
    """Project grouping specifications, test cases, and execution runs."""

    __tablename__ = "projects"
    # Slugs are unique per owner, so two users can each have a "my-api" project.
    __table_args__ = (UniqueConstraint("owner_id", "slug", name="uq_projects_owner_slug"),)

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(
        String(120),
        index=True,
        nullable=False,
        # Derived from the name when not given explicitly.
        default=lambda ctx: slugify(ctx.get_current_parameters().get("name") or "") or "project",
    )
    # Owning user. Projects without an owner are visible to admins only.
    owner_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    owner: Mapped[Optional["User"]] = relationship("User", back_populates="projects")
    specifications: Mapped[List["ApiSpecification"]] = relationship(
        "ApiSpecification",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    test_cases: Mapped[List["TestCase"]] = relationship(
        "TestCase",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    test_runs: Mapped[List["TestRun"]] = relationship(
        "TestRun",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    knowledge_documents: Mapped[List["KnowledgeDocument"]] = relationship(
        "KnowledgeDocument",
        back_populates="project",
        cascade="all, delete-orphan",
    )
