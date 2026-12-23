"""
DevPilot AI - Projects API Router.
"""

from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from ...db.session import get_db
from ...services.spec_service import spec_service
from ...schemas.errors import errors
from ...schemas.project import ProjectCreate, ProjectResponse
from ...models.project import Project
from ...models.user import User
from ..dependencies import get_current_user, get_project_or_404

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.post(
    "",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create or retrieve project",
)
async def create_project(
    payload: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProjectResponse:
    """Create a new project workspace owned by the caller, or return their existing one by slug."""
    project = await spec_service.create_project(
        db=db,
        name=payload.name,
        description=payload.description,
        owner_id=current_user.id,
    )
    return ProjectResponse.model_validate(project)


@router.get(
    "",
    response_model=List[ProjectResponse],
    status_code=status.HTTP_200_OK,
    summary="List all projects",
)
async def list_projects(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[ProjectResponse]:
    """Retrieve the caller's projects (admins see all) ordered by creation date."""
    projects = await spec_service.list_projects(db, owner_id=current_user.id, include_all=current_user.is_admin)
    return [ProjectResponse.model_validate(p) for p in projects]


@router.get(
    "/{project_id}",
    response_model=ProjectResponse,
    status_code=status.HTTP_200_OK,
    summary="Get project details",
    responses=errors(404),
)
async def get_project(
    project: Project = Depends(get_project_or_404),
) -> ProjectResponse:
    """Retrieve details for a specific project."""
    return ProjectResponse.model_validate(project)
