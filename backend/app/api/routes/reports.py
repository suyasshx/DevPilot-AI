"""
DevPilot AI - Standalone HTML run reports.

Reports are opened as normal browser links (new tab / download), which cannot carry the
Authorization header. The dashboard therefore asks for a short-lived link token scoped to
a single report. The report itself is served with a sandboxing CSP so its page cannot read
the dashboard's session storage or call the API.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from ...schemas.errors import errors
from ...core.security import (
    REPORT_LINK_TTL_MINUTES,
    InvalidTokenError,
    create_report_link_token,
    decode_report_link_token,
)
from ...db.session import get_db
from ...models.user import User
from ...services.execution_service import ExecutionService
from ...services.report_service import ReportService
from ...services.spec_service import spec_service
from ..dependencies import bearer_scheme, get_current_user, user_can_access_project

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{project_id}/runs/{run_id}", tags=["Reports"])

# Report HTML only needs its own inline CSS/JS. `sandbox allow-scripts` gives it an opaque
# origin, so even if a target API response contained markup it could not reach app data.
_REPORT_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
    "sandbox allow-scripts allow-popups allow-downloads; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")


async def _authorize_report(
    project_id: str,
    run_id: str,
    db: AsyncSession,
    credentials: Optional[HTTPAuthorizationCredentials],
    access: Optional[str],
) -> None:
    """Allow either a normal Bearer token for the owner, or a valid report-link token."""
    user: Optional[User] = None
    if access:
        try:
            payload = decode_report_link_token(access, project_id, run_id)
        except InvalidTokenError:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Report link is invalid or expired.")
        user = await db.get(User, payload["sub"])
        if user is None or not user.is_active or payload.get("ver") != user.token_version:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Report link is invalid or expired.")
    else:
        user = await get_current_user(credentials=credentials, db=db)

    project = await spec_service.get_project(db, project_id)
    if project is None or not user_can_access_project(user, project):
        raise _NOT_FOUND


async def _render(db: AsyncSession, project_id: str, run_id: str) -> tuple[str, str]:
    run = await ExecutionService.get_run_detail(db=db, project_id=project_id, run_identifier=run_id)
    if run is None:
        raise _NOT_FOUND
    try:
        html = await ReportService.generate_html_report(db=db, project_id=project_id, run_identifier=run_id)
    except ValueError:
        raise _NOT_FOUND
    return html, run.id


def _html_response(html: str, disposition: str) -> HTMLResponse:
    return HTMLResponse(
        content=html,
        headers={
            "Content-Disposition": disposition,
            "Content-Security-Policy": _REPORT_CSP,
            "Cache-Control": "no-store",
        },
    )


@router.post("/report-link", summary="Create a short-lived link to view or download a run report",
             responses=errors(401, 404))
async def create_report_link(
    project_id: str,
    run_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    project = await spec_service.get_project(db, project_id)
    if project is None or not user_can_access_project(current_user, project):
        raise _NOT_FOUND
    run = await ExecutionService.get_run_detail(db=db, project_id=project_id, run_identifier=run_id)
    if run is None:
        raise _NOT_FOUND
    token = create_report_link_token(current_user.id, project_id, run.id, current_user.token_version)
    base = f"/api/v1/projects/{project_id}/runs/{run.id}"
    return {
        "view_url": f"{base}/report.html?access={token}",
        "download_url": f"{base}/report/download?access={token}",
        "expires_in": REPORT_LINK_TTL_MINUTES * 60,
    }


@router.get("/report.html", response_class=HTMLResponse, summary="View the standalone HTML report",
            responses=errors(401, 404))
async def view_report(
    project_id: str,
    run_id: str,
    access: Optional[str] = Query(None, max_length=2048, description="Token from POST .../report-link"),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    await _authorize_report(project_id, run_id, db, credentials, access)
    html, db_run_id = await _render(db, project_id, run_id)
    return _html_response(html, f'inline; filename="report-{db_run_id}.html"')


@router.get("/report/download", response_class=HTMLResponse, summary="Download the standalone HTML report",
            responses=errors(401, 404))
async def download_report(
    project_id: str,
    run_id: str,
    access: Optional[str] = Query(None, max_length=2048, description="Token from POST .../report-link"),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    await _authorize_report(project_id, run_id, db, credentials, access)
    html, db_run_id = await _render(db, project_id, run_id)
    return _html_response(html, f'attachment; filename="devpilot-report-{db_run_id}.html"')
