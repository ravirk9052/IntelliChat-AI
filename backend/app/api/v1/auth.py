from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import create_access_token, create_refresh_token
from app.models.user import User
from app.schemas.auth import (
    AuthTokenResponse,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    UserResponse,
)
from app.services.auth_service import (
    authenticate_user,
    register_user,
    revoke_refresh_tokens,
    validate_refresh_token,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_refresh_cookie(response: Response, refresh_token: str, settings: Settings) -> None:
    """Attach the refresh JWT as an HttpOnly cookie scoped to auth endpoints."""
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE or settings.ENVIRONMENT == "production",
        samesite=settings.COOKIE_SAMESITE,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        path=f"{settings.API_V1_PREFIX}/auth",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    """Clear the HttpOnly refresh token cookie."""
    response.delete_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        httponly=True,
        secure=settings.COOKIE_SECURE or settings.ENVIRONMENT == "production",
        samesite=settings.COOKIE_SAMESITE,
        path=f"{settings.API_V1_PREFIX}/auth",
    )


def _issue_auth_response(
    response: Response,
    user: User,
    settings: Settings,
) -> AuthTokenResponse:
    """Issue a fresh access token in body and refresh token in an HttpOnly cookie."""
    access_token, expires_in = create_access_token(str(user.id), settings)
    refresh_token = create_refresh_token(str(user.id), user.token_version, settings)
    _set_refresh_cookie(response, refresh_token, settings)

    return AuthTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
async def register(
    payload: RegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Create a user, store an Argon2id password hash, and issue initial tokens."""
    user = await register_user(db, payload)
    return _issue_auth_response(response, user, settings)


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    summary="Authenticate user and issue tokens",
)
async def login(
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Authenticate credentials and issue access + HttpOnly refresh tokens."""
    user = await authenticate_user(db, payload)
    return _issue_auth_response(response, user, settings)


@router.post(
    "/refresh",
    response_model=AuthTokenResponse,
    summary="Refresh access token using HttpOnly refresh cookie",
)
async def refresh_token(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Rotate/re-issue an access token from a valid HttpOnly refresh cookie."""
    cookie_token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if not cookie_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token missing.",
        )

    user = await validate_refresh_token(db, cookie_token, settings)
    return _issue_auth_response(response, user, settings)


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Revoke refresh session and clear cookie",
)
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Invalidate active refresh tokens when possible and clear the refresh cookie."""
    cookie_token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if cookie_token:
        try:
            user = await validate_refresh_token(db, cookie_token, settings)
            await revoke_refresh_tokens(db, user)
        except HTTPException:
            pass

    _clear_refresh_cookie(response, settings)
    return MessageResponse(message="Logged out successfully.")


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get currently authenticated user profile",
)
async def read_current_user(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    """Return the authenticated user's profile."""
    return UserResponse.model_validate(current_user)
