"""
DevPilot AI - Public demo mode.

"Try the live demo" creates a throwaway account per visitor (so visitors never see or
break each other's data), pre-loaded with a showcase project:

- the sample e-commerce OpenAPI spec,
- the QA guidelines and historical bug reports in the knowledge base,
- finished QA runs against the bundled sample API, whose planted defects the agent finds.

Demo accounts are removed after DEMO_ACCOUNT_TTL_HOURS. When the QA agent targets the
bundled sample API, it signs in there automatically so authenticated tests work.
"""

import asyncio
import logging
import secrets
import time
from datetime import timedelta
from pathlib import Path
from typing import List, Optional, Tuple

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..core.config import settings
from ..core.urls import is_within_target
from ..db.base import utc_now
from ..models.evaluation import TestEvaluation
from ..models.execution import ExecutionLog, TestResult, TestRun
from ..models.knowledge import DocumentChunk, KnowledgeDocument
from ..models.project import Project
from ..models.spec import ApiEndpoint, ApiSpecification
from ..models.test_case import TestCase
from ..models.user import User, UserActionToken
from ..rag.retriever import rag_retriever
from ..schemas.workflow import WorkflowExecutionRequest, WorkflowOptions
from .run_manager import TooManyRuns, run_manager
from .spec_service import spec_service
from .workflow_service import WorkflowExecutionError, create_run, execute_run, execute_workflow

logger = logging.getLogger(__name__)

SHOWCASE_PROJECT_NAME = "Demo: E-Commerce API"
SHOWCASE_PROJECT_DESCRIPTION = (
    "A sample e-commerce API with 4 planted bugs. Open Runs to see what the agent found, "
    "or run it yourself on any endpoint."
)
# Runs that are finished before the visitor arrives. A run over the whole API follows in the
# background, so the demo opens quickly and there is something live to watch.
SHOWCASE_RUNS: List[Tuple[str, str, str]] = [
    ("GET", "/products", "Verify the product catalog matches its documented response schema."),
    ("POST", "/orders", "Validate order creation: business rules, boundaries and authentication."),
]


def _data_dir() -> Path:
    if settings.DEMO_DATA_DIR:
        return Path(settings.DEMO_DATA_DIR)
    # backend/app/services/demo_service.py -> repository root
    return Path(__file__).resolve().parents[3]


def _same_target(url: str, target: str) -> bool:
    """True when `url` points at the demo target: same scheme, host and port, within its base path."""
    return is_within_target(url, target)


# ---------------------------------------------------------------------------
# Automatic sign-in to the bundled sample API
# ---------------------------------------------------------------------------

_token_cache: Tuple[Optional[str], float] = (None, 0.0)
_TOKEN_CACHE_SECONDS = 30 * 60  # sample API tokens live 60 minutes


async def demo_target_token() -> Optional[str]:
    """Bearer token for the bundled sample API (cached), or None if it can't be obtained."""
    global _token_cache
    token, fetched_at = _token_cache
    if token and time.monotonic() - fetched_at < _TOKEN_CACHE_SECONDS:
        return token
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                f"{settings.DEMO_TARGET_BASE_URL.rstrip('/')}/auth/login",
                json={"username": settings.DEMO_TARGET_USERNAME, "password": settings.DEMO_TARGET_PASSWORD},
            )
        resp.raise_for_status()
        token = resp.json()["access_token"]
    except Exception:
        logger.warning("Could not sign in to the demo target API at %s", settings.DEMO_TARGET_BASE_URL)
        return None
    _token_cache = (token, time.monotonic())
    return token


async def demo_target_token_for_url(target_base_url: Optional[str], auth_token_override: Optional[str]) -> Optional[str]:
    """In demo mode, supply a sample-API token when a run targets it and none was given."""
    if not settings.DEMO_MODE or auth_token_override or not target_base_url:
        return None
    if not _same_target(target_base_url, settings.DEMO_TARGET_BASE_URL):
        return None
    return await demo_target_token()


async def demo_target_token_for(request: WorkflowExecutionRequest) -> Optional[str]:
    return await demo_target_token_for_url(request.target_base_url, request.auth_token_override)


# ---------------------------------------------------------------------------
# Account lifecycle
# ---------------------------------------------------------------------------

async def delete_users_and_data(db: AsyncSession, user_ids: List[str]) -> None:
    """Delete users and everything they own, child tables first (works without DB cascades)."""
    if not user_ids:
        return
    projects = select(Project.id).where(Project.owner_id.in_(user_ids))
    runs = select(TestRun.id).where(TestRun.project_id.in_(projects))
    docs = select(KnowledgeDocument.id).where(KnowledgeDocument.project_id.in_(projects))
    specs = select(ApiSpecification.id).where(ApiSpecification.project_id.in_(projects))

    await db.execute(delete(TestResult).where(TestResult.run_id.in_(runs)))
    await db.execute(delete(ExecutionLog).where(ExecutionLog.run_id.in_(runs)))
    await db.execute(delete(TestEvaluation).where(TestEvaluation.run_id.in_(runs)))
    await db.execute(delete(TestRun).where(TestRun.project_id.in_(projects)))
    await db.execute(delete(TestCase).where(TestCase.project_id.in_(projects)))
    await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id.in_(docs)))
    await db.execute(delete(KnowledgeDocument).where(KnowledgeDocument.project_id.in_(projects)))
    await db.execute(delete(ApiEndpoint).where(ApiEndpoint.spec_id.in_(specs)))
    await db.execute(delete(ApiSpecification).where(ApiSpecification.project_id.in_(projects)))
    await db.execute(delete(Project).where(Project.owner_id.in_(user_ids)))
    await db.execute(delete(UserActionToken).where(UserActionToken.user_id.in_(user_ids)))
    await db.execute(delete(User).where(User.id.in_(user_ids)))


# One admission at a time, so concurrent sign-ups can't overshoot DEMO_MAX_ACCOUNTS. The
# periodic cleanup takes the same lock. (The demo runs as a single process.)
_admission_lock = asyncio.Lock()
# A new account is never evicted to make room while its showcase project may still be seeding.
DEMO_SEED_GRACE = timedelta(minutes=5)


class DemoCapacityError(Exception):
    """Every demo slot is taken by accounts too new to evict."""


async def cleanup_demo_accounts(db: AsyncSession, making_room: bool = True) -> int:
    """Remove expired demo accounts, and the oldest ones beyond DEMO_MAX_ACCOUNTS.

    `making_room` keeps one slot free for an account about to be created. Accounts younger
    than DEMO_SEED_GRACE are never evicted for space (they may still be seeding).
    """
    now = utc_now()
    cutoff = now - timedelta(hours=settings.DEMO_ACCOUNT_TTL_HOURS)
    expired = list(
        (await db.execute(select(User.id).where(User.is_demo.is_(True), User.created_at < cutoff))).scalars()
    )
    remaining = (
        await db.execute(select(func.count(User.id)).where(User.is_demo.is_(True), User.created_at >= cutoff))
    ).scalar_one()
    overflow = remaining - settings.DEMO_MAX_ACCOUNTS + (1 if making_room else 0)
    if overflow > 0:
        expired += list(
            (
                await db.execute(
                    select(User.id)
                    .where(User.is_demo.is_(True), User.created_at >= cutoff, User.created_at < now - DEMO_SEED_GRACE)
                    .order_by(User.created_at.asc())
                    .limit(overflow)
                )
            ).scalars()
        )
    await delete_users_and_data(db, expired)
    return len(expired)


async def demo_cleanup_loop(interval_seconds: float) -> None:
    """Expire demo accounts on a schedule, so they end after DEMO_ACCOUNT_TTL_HOURS even if
    nobody starts a new demo. Deleting the user also invalidates its access tokens."""
    from ..db.session import async_session_factory

    while True:
        try:
            async with _admission_lock, async_session_factory() as db:
                removed = await cleanup_demo_accounts(db, making_room=False)
                await db.commit()
            if removed:
                logger.info("Removed %d expired demo accounts", removed)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Demo account cleanup failed; retrying next cycle")
        await asyncio.sleep(interval_seconds)


async def create_demo_account(db: AsyncSession) -> User:
    """Create a throwaway demo user with a seeded showcase project.

    Raises DemoCapacityError when all DEMO_MAX_ACCOUNTS slots are held by brand-new accounts.
    """
    async with _admission_lock:
        removed = await cleanup_demo_accounts(db)
        if removed:
            logger.info("Removed %d expired demo accounts", removed)
        active = (await db.execute(select(func.count(User.id)).where(User.is_demo.is_(True)))).scalar_one()
        if active >= settings.DEMO_MAX_ACCOUNTS:
            await db.commit()  # keep the expired-account cleanup
            raise DemoCapacityError()

        suffix = secrets.token_hex(5)
        user = User(
            email=f"demo-{suffix}@demo.invalid",
            username=f"demo_{suffix}",
            # Not a bcrypt hash, so no password can ever match: demo accounts are only entered
            # through the demo button.
            password_hash="!demo-account-no-password",
            is_active=True,
            is_admin=False,
            email_verified=True,
            is_demo=True,
            token_version=0,
        )
        db.add(user)
        await db.commit()  # the account now holds its slot
        user_id = user.id

    try:
        await seed_showcase_project(db, user)
        await db.commit()
    except Exception:
        # Don't leave a half-seeded account holding a slot.
        await db.rollback()
        await delete_users_and_data(db, [user_id])
        await db.commit()
        raise
    await db.refresh(user)
    return user


async def seed_showcase_project(db: AsyncSession, user: User) -> Project:
    """Create the showcase project: spec, knowledge base and finished QA runs."""
    root = _data_dir()
    project = Project(name=SHOWCASE_PROJECT_NAME, slug="demo-e-commerce-api", description=SHOWCASE_PROJECT_DESCRIPTION, owner_id=user.id)
    db.add(project)
    await db.flush()

    spec_text = (root / "sample-api" / "openapi" / "sample_ecommerce_spec.json").read_text(encoding="utf-8")
    _, endpoints = await spec_service.ingest_specification(db=db, project_id=project.id, raw_content=spec_text)

    for path in sorted((root / "sample-data" / "qa-guidelines").glob("*.md")):
        await rag_retriever.ingest_document(
            db=db, project_id=project.id, title=path.stem.replace("_", " ").title(),
            doc_type="qa_guideline", raw_text=path.read_text(encoding="utf-8"), source_uri=path.name,
        )
    for path in sorted((root / "sample-data" / "bug-reports").glob("*.json")):
        await rag_retriever.ingest_document(
            db=db, project_id=project.id, title=f"Bug report: {path.stem.split('_', 2)[-1].replace('_', ' ')}",
            doc_type="bug_report", raw_text=path.read_text(encoding="utf-8"), source_uri=path.name,
        )

    token = await demo_target_token()
    if token is None:
        logger.warning("Demo target API unavailable; showcase project created without runs")
        return project

    by_route = {(ep.method.upper(), ep.path): ep for ep in endpoints}
    for method, path, objective in SHOWCASE_RUNS:
        endpoint = by_route.get((method, path))
        if endpoint is None:
            continue
        request = WorkflowExecutionRequest(
            endpoint_id=endpoint.id,
            target_base_url=settings.DEMO_TARGET_BASE_URL,
            testing_objective=objective,
        )
        try:
            await execute_workflow(db=db, project_id=project.id, endpoint=endpoint, request=request, auth_token_override=token)
        except WorkflowExecutionError:
            logger.warning("Showcase run for %s %s failed", method, path)
    return project


async def start_showcase_run(db: AsyncSession, factory: async_sessionmaker[AsyncSession], user: User) -> None:
    """Test the whole sample API in the background. The demo works without it, so problems are only logged."""
    try:
        project = (await db.execute(select(Project).where(Project.owner_id == user.id))).scalars().first()
        token = await demo_target_token()
        if project is None or token is None:
            return
        await run_manager.check_capacity(db, project.id)
        endpoints = await spec_service.list_endpoints(db, project.id)
        options = WorkflowOptions(
            target_base_url=settings.DEMO_TARGET_BASE_URL, testing_objective="Test every endpoint against the contract.")
        run = await create_run(db, project.id, endpoints, options.target_base_url)
        run_manager.start(factory, run.id, lambda session, stored, emit: execute_run(
            session, stored, endpoints, options, token, emit))
    except TooManyRuns:
        logger.info("Skipped the background showcase run: the server is busy")
    except Exception:
        logger.exception("Could not start the background showcase run")
