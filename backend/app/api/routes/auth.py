"""
DevPilot AI - Authentication API Routes.

register / login / me, change password, sign out everywhere, password reset by email,
and email verification.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ...core.config import settings
from ...core.email import send_password_reset_email, send_verification_email
from ...core.security import (
    burn_password_check,
    create_access_token,
    generate_action_token,
    hash_action_token,
    hash_password,
    verify_password,
)
from ...db.session import get_db, get_session_factory
from ...models.user import User, UserActionToken
from ...schemas.errors import errors
from ...schemas.auth import (
    ChangePasswordRequest,
    MessageResponse,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
    VerifyEmailRequest,
)
from ...services.demo_service import create_demo_account, DemoCapacityError, start_showcase_run
from ..dependencies import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication"])

PURPOSE_PASSWORD_RESET = "password_reset"
PURPOSE_EMAIL_VERIFY = "email_verify"

_INVALID_LOGIN = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid email or password.",
    headers={"WWW-Authenticate": "Bearer"},
)
_INVALID_LINK = HTTPException(
    status_code=status.HTTP_400_BAD_REQUEST,
    detail="This link is invalid or has expired. Please request a new one.",
)
_RESET_REQUESTED = MessageResponse(
    message="If an account exists for that email, a password reset link has been sent."
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(value: datetime) -> datetime:
    # SQLite returns naive datetimes even for timezone=True columns.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _token_response(user: User, expires_minutes: int | None = None) -> TokenResponse:
    minutes = expires_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES
    return TokenResponse(
        access_token=create_access_token(subject=user.id, token_version=user.token_version, expires_minutes=minutes),
        expires_in=minutes * 60,
        user=UserResponse.model_validate(user),
    )


async def _issue_action_token(db: AsyncSession, user: User, purpose: str, lifetime: timedelta) -> str:
    """Invalidate earlier unused tokens for this purpose and create a fresh one."""
    await db.execute(
        update(UserActionToken)
        .where(
            UserActionToken.user_id == user.id,
            UserActionToken.purpose == purpose,
            UserActionToken.used_at.is_(None),
        )
        .values(used_at=_utcnow())
    )
    token, token_hash = generate_action_token()
    db.add(UserActionToken(user_id=user.id, purpose=purpose, token_hash=token_hash, expires_at=_utcnow() + lifetime))
    return token


async def _consume_action_token(db: AsyncSession, token: str, purpose: str) -> User:
    """Validate a single-use token, mark it used and return its user (or raise 400)."""
    record = (
        await db.execute(
            select(UserActionToken).where(
                UserActionToken.token_hash == hash_action_token(token),
                UserActionToken.purpose == purpose,
            )
        )
    ).scalar_one_or_none()
    if record is None or record.used_at is not None or _as_aware(record.expires_at) <= _utcnow():
        raise _INVALID_LINK
    user = await db.get(User, record.user_id)
    if user is None or not user.is_active:
        raise _INVALID_LINK
    record.used_at = _utcnow()
    return user


# ---------------------------------------------------------------------------
# Registration / login
# ---------------------------------------------------------------------------

@router.post(
    "/register",
    response_model=TokenResponse | MessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a user account",
    responses={**errors(403, 409), 202: {"model": MessageResponse, "description": "Account created; email verification required"}},
)
async def register(
    payload: UserRegisterRequest,
    background: BackgroundTasks,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Register a new (non-admin) account.

    Returns an access token, or (when REQUIRE_EMAIL_VERIFICATION is on) 202 and sends a
    verification email first.
    """
    if not settings.ALLOW_REGISTRATION:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Registration is disabled.")

    duplicate = await db.execute(
        select(User.id).where(or_(User.email == payload.email, User.username == payload.username))
    )
    if duplicate.first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email or username is already registered.")

    user = User(
        email=payload.email,
        username=payload.username,
        password_hash=await run_in_threadpool(hash_password, payload.password),
        is_active=True,
        is_admin=False,
        email_verified=False,
        token_version=0,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email or username is already registered.")

    verify_token = None
    if settings.email_enabled or settings.REQUIRE_EMAIL_VERIFICATION:
        verify_token = await _issue_action_token(
            db, user, PURPOSE_EMAIL_VERIFY, timedelta(hours=settings.EMAIL_VERIFY_TOKEN_HOURS)
        )
    await db.commit()
    await db.refresh(user)

    if verify_token:
        background.add_task(send_verification_email, user.email, verify_token)
    if settings.REQUIRE_EMAIL_VERIFICATION:
        response.status_code = status.HTTP_202_ACCEPTED
        return MessageResponse(message="Account created. Check your email to confirm your address, then sign in.")
    return _token_response(user)


@router.post("/login", response_model=TokenResponse, summary="Log in with email and password",
             responses=errors(401, 403))
async def login(payload: UserLoginRequest, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    """Exchange valid credentials for a short-lived access token."""
    user = (await db.execute(select(User).where(User.email == payload.email))).scalar_one_or_none()

    if user is None:
        await run_in_threadpool(burn_password_check)
        raise _INVALID_LOGIN
    if not await run_in_threadpool(verify_password, payload.password, user.password_hash):
        raise _INVALID_LOGIN
    if not user.is_active:
        # Same message as a bad password so disabled accounts can't be probed.
        raise _INVALID_LOGIN
    if settings.REQUIRE_EMAIL_VERIFICATION and not user.email_verified:
        # Only reachable with the correct password, so this reveals nothing to an attacker.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please confirm your email address first. Check your inbox for the link.",
        )
    return _token_response(user)


@router.post("/demo", response_model=TokenResponse, status_code=status.HTTP_201_CREATED, summary="Start a live demo session",
             responses=errors(404))
async def start_demo(
    db: AsyncSession = Depends(get_db),
    factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> TokenResponse:
    """Create a throwaway demo account with a showcase project (only when DEMO_MODE is on)."""
    if not settings.DEMO_MODE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    try:
        user = await create_demo_account(db)
    except DemoCapacityError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The demo is busy right now. Please try again in a few minutes.",
            headers={"Retry-After": "300"},
        )
    await start_showcase_run(db, factory, user)
    # A demo session lasts as long as its account (deleted after DEMO_ACCOUNT_TTL_HOURS,
    # which also invalidates this token). There is no password to sign back in with.
    return _token_response(user, expires_minutes=settings.DEMO_ACCOUNT_TTL_HOURS * 60)


def _reject_demo(user: User) -> None:
    if user.is_demo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not available for demo accounts.")


@router.get("/me", response_model=UserResponse, summary="Get the logged-in user", responses=errors(401))
async def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

@router.post("/change-password", response_model=TokenResponse, summary="Change password (signs out other sessions)",
             responses=errors(400, 401, 403))
async def change_password(
    payload: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TokenResponse:
    _reject_demo(current_user)
    if not await run_in_threadpool(verify_password, payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")
    current_user.password_hash = await run_in_threadpool(hash_password, payload.new_password)
    current_user.token_version += 1
    await db.commit()
    await db.refresh(current_user)
    # Fresh token for this session; every other session is now signed out.
    return _token_response(current_user)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out of every session",
             responses=errors(401))
async def logout_all(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    _reject_demo(current_user)
    current_user.token_version += 1
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------

@router.post(
    "/password-reset/request",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a password reset link",
)
async def request_password_reset(
    payload: PasswordResetRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Always returns the same response, whether or not the account exists."""
    user = (await db.execute(select(User).where(User.email == payload.email))).scalar_one_or_none()
    if user is not None and user.is_active:
        token = await _issue_action_token(
            db, user, PURPOSE_PASSWORD_RESET, timedelta(minutes=settings.PASSWORD_RESET_TOKEN_MINUTES)
        )
        await db.commit()
        background.add_task(send_password_reset_email, user.email, token)
    return _RESET_REQUESTED


@router.post("/password-reset/confirm", response_model=MessageResponse, summary="Set a new password from a reset link",
             responses=errors(400))
async def confirm_password_reset(
    payload: PasswordResetConfirmRequest,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    user = await _consume_action_token(db, payload.token, PURPOSE_PASSWORD_RESET)
    user.password_hash = await run_in_threadpool(hash_password, payload.new_password)
    user.token_version += 1  # sign out every existing session
    # Receiving the reset email proves the address belongs to the user.
    user.email_verified = True
    await db.commit()
    return MessageResponse(message="Your password has been reset. You can now sign in.")


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------

@router.post("/verify-email/confirm", response_model=MessageResponse, summary="Confirm an email address",
             responses=errors(400))
async def confirm_email(payload: VerifyEmailRequest, db: AsyncSession = Depends(get_db)) -> MessageResponse:
    user = await _consume_action_token(db, payload.token, PURPOSE_EMAIL_VERIFY)
    user.email_verified = True
    await db.commit()
    return MessageResponse(message="Your email address is confirmed. You can now sign in.")


@router.post(
    "/verify-email/resend",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Resend the confirmation email",
)
async def resend_verification(
    payload: PasswordResetRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Works without signing in (unverified accounts can't sign in); same response either way."""
    user = (await db.execute(select(User).where(User.email == payload.email))).scalar_one_or_none()
    if user is not None and user.is_active and not user.email_verified:
        token = await _issue_action_token(
            db, user, PURPOSE_EMAIL_VERIFY, timedelta(hours=settings.EMAIL_VERIFY_TOKEN_HOURS)
        )
        await db.commit()
        background.add_task(send_verification_email, user.email, token)
    return MessageResponse(message="If that account needs confirming, a new link has been sent.")
