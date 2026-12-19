import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import (
    TokenValidationError,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest


def normalize_email(email: str) -> str:
    """Normalize email addresses consistently for case-insensitive uniqueness."""
    return email.strip().lower()


async def register_user(db: AsyncSession, payload: RegisterRequest) -> User:
    """Create a new user account with duplicate-email protection."""
    email = normalize_email(str(payload.email))
    existing = await db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc

    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, payload: LoginRequest) -> User:
    """Verify user credentials and return the active user record."""
    email = normalize_email(str(payload.email))
    user = await db.scalar(select(User).where(User.email == email))

    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    return user


async def validate_refresh_token(
    db: AsyncSession,
    refresh_token: str,
    settings: Settings,
) -> User:
    """Validate a refresh JWT against database state and user token_version."""
    try:
        payload = decode_token(refresh_token, expected_type="refresh", settings=settings)
        user_id = uuid.UUID(str(payload["sub"]))
        token_version = int(payload.get("tv", -1))
    except (TokenValidationError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        ) from exc

    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active or user.token_version != token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session is no longer valid.",
        )

    return user


async def revoke_refresh_tokens(db: AsyncSession, user: User) -> None:
    """Increment token_version to invalidate previously issued refresh tokens."""
    user.token_version += 1
    await db.commit()
