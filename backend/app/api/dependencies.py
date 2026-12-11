"""
DevPilot AI - API Dependencies (authentication and resource ownership).
"""

from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..core.config import settings
from ..db.session import get_db
from ..core.security import InvalidTokenError, decode_access_token
from ..services.spec_service import spec_service
from ..models.project import Project
from ..models.spec import ApiEndpoint, ApiSpecification
from ..models.user import User

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token from POST /api/v1/auth/login")

_CREDENTIALS_ERROR = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Resolve the authenticated, active user from the Bearer token or reject with 401."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _CREDENTIALS_ERROR
    try:
        payload = decode_access_token(credentials.credentials)
    except InvalidTokenError:
        raise _CREDENTIALS_ERROR

    user = await db.get(User, payload["sub"])
    if user is None or not user.is_active or payload["ver"] != user.token_version:
        raise _CREDENTIALS_ERROR
    if settings.REQUIRE_EMAIL_VERIFICATION and not user.email_verified:
        raise _CREDENTIALS_ERROR
    return user


def user_can_access_project(user: User, project: Project) -> bool:
    """Owners can access their projects; admins can access all projects."""
    return user.is_admin or (project.owner_id is not None and project.owner_id == user.id)


async def get_project_or_404(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Project:
    """Load a project the current user is allowed to access.

    Projects belonging to other users return 404 (not 403) so their existence is not revealed.
    """
    project = await spec_service.get_project(db, project_id)
    if not project or not user_can_access_project(current_user, project):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return project


async def get_endpoint_in_project(db: AsyncSession, project_id: str, endpoint_id: str) -> Optional[ApiEndpoint]:
    """Return the endpoint only if it belongs (via its specification) to the given project."""
    result = await db.execute(
        select(ApiEndpoint)
        .join(ApiSpecification, ApiEndpoint.spec_id == ApiSpecification.id)
        .where(ApiEndpoint.id == endpoint_id, ApiSpecification.project_id == project_id)
    )
    return result.scalar_one_or_none()
