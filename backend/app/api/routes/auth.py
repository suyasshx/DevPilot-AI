"""
DevPilot AI - Authentication API Routes (register, login, current user).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.config import settings
from ...core.security import burn_password_check, create_access_token, hash_password, verify_password
from ...db.session import get_db
from ...models.user import User
from ...schemas.auth import TokenResponse, UserLoginRequest, UserRegisterRequest, UserResponse
from ..dependencies import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication"])

_INVALID_LOGIN = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid email or password.",
    headers={"WWW-Authenticate": "Bearer"},
)


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(subject=user.id),
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a user account",
)
async def register(payload: UserRegisterRequest, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    """Register a new (non-admin) account and return an access token."""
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
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email or username is already registered.")
    await db.refresh(user)
    return _token_response(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Log in with email and password",
)
async def login(payload: UserLoginRequest, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    """Exchange valid credentials for a short-lived access token."""
    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()

    if user is None:
        await run_in_threadpool(burn_password_check)
        raise _INVALID_LOGIN
    if not await run_in_threadpool(verify_password, payload.password, user.password_hash):
        raise _INVALID_LOGIN
    if not user.is_active:
        # Same message as a bad password so disabled accounts can't be probed.
        raise _INVALID_LOGIN
    return _token_response(user)


@router.get("/me", response_model=UserResponse, summary="Get the logged-in user")
async def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)
