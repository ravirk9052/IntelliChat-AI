import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import get_db
from app.main import app
from app.models.session import ChatSession


@pytest_asyncio.fixture
async def db_session():
    """Provide an isolated async DB session wrapped in a rolled-back transaction."""
    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session_maker = async_sessionmaker(
            bind=connection,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        async with session_maker() as session:
            try:
                yield session
            finally:
                await transaction.rollback()
    await engine.dispose()


@pytest_asyncio.fixture
async def api_client(db_session: AsyncSession):
    """Provide an AsyncClient wired to the transactional test DB session."""

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()


def _unique_email() -> str:
    return f"user-{uuid.uuid4().hex[:10]}@example.com"


@pytest.mark.asyncio
async def test_register_login_me_refresh_logout_flow(api_client: AsyncClient) -> None:
    """Verify the full register -> me -> login -> refresh -> logout lifecycle."""
    email = _unique_email()
    password = "SecurePassword123"

    # 1. Register
    reg_res = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": email.upper(),
            "full_name": "Alex Rivera",
            "password": password,
        },
    )
    assert reg_res.status_code == 201
    reg_body = reg_res.json()
    assert "access_token" in reg_body
    assert reg_body["token_type"] == "bearer"
    assert reg_body["user"]["email"] == email
    assert "hashed_password" not in reg_body["user"]
    assert "token_version" not in reg_body["user"]

    settings = get_settings()
    assert settings.REFRESH_COOKIE_NAME in reg_res.cookies

    # 2. Duplicate email protection (409 Conflict)
    dup_res = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Duplicate User",
            "password": password,
        },
    )
    assert dup_res.status_code == 409

    # 3. Protected /me rejects missing token
    unauth_me = await api_client.get("/api/v1/auth/me")
    assert unauth_me.status_code == 401

    # 4. Protected /me succeeds with access token
    me_res = await api_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {reg_body['access_token']}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == email

    # 5. Reject refresh token used as Bearer access token
    refresh_cookie = reg_res.cookies[settings.REFRESH_COOKIE_NAME]
    wrong_type_me = await api_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {refresh_cookie}"},
    )
    assert wrong_type_me.status_code == 401

    # 6. Login with wrong password fails cleanly
    bad_login = await api_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "WrongPassword999"},
    )
    assert bad_login.status_code == 401

    # 7. Login with valid credentials succeeds
    login_res = await api_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login_res.status_code == 200
    assert "access_token" in login_res.json()

    # 8. Refresh token endpoint issues a new access token from HttpOnly cookie
    refresh_res = await api_client.post("/api/v1/auth/refresh")
    assert refresh_res.status_code == 200
    assert "access_token" in refresh_res.json()
    active_refresh_cookie = refresh_res.cookies.get(settings.REFRESH_COOKIE_NAME)

    # 9. Logout clears cookie and revokes previous refresh tokens
    logout_res = await api_client.post("/api/v1/auth/logout")
    assert logout_res.status_code == 200

    # Replaying old refresh cookie after logout must fail
    if active_refresh_cookie:
        replay_res = await api_client.post(
            "/api/v1/auth/refresh",
            cookies={settings.REFRESH_COOKIE_NAME: active_refresh_cookie},
        )
        assert replay_res.status_code == 401


@pytest.mark.asyncio
async def test_weak_password_validation(api_client: AsyncClient) -> None:
    """Verify registration rejects weak passwords without digits or min length."""
    res = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": _unique_email(),
            "full_name": "Test User",
            "password": "passwordonly",
        },
    )
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_user_ownership_guard_blocks_other_users_sessions(
    api_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify get_owned_chat_session enforces strict user ownership."""
    from app.api.deps import get_owned_chat_session
    from app.models.user import User
    from sqlalchemy import select

    email_a = _unique_email()
    email_b = _unique_email()

    res_a = await api_client.post(
        "/api/v1/auth/register",
        json={"email": email_a, "full_name": "User A", "password": "Password123"},
    )
    res_b = await api_client.post(
        "/api/v1/auth/register",
        json={"email": email_b, "full_name": "User B", "password": "Password123"},
    )
    assert res_a.status_code == 201 and res_b.status_code == 201

    user_a = await db_session.scalar(select(User).where(User.email == email_a))
    user_b = await db_session.scalar(select(User).where(User.email == email_b))
    assert user_a is not None and user_b is not None

    session_a = ChatSession(user_id=user_a.id, title="Private Session")
    db_session.add(session_a)
    await db_session.commit()
    await db_session.refresh(session_a)

    # Owner succeeds
    owned = await get_owned_chat_session(session_a.id, user_a, db_session)
    assert owned.id == session_a.id

    # Non-owner is blocked with 404
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc_info:
        await get_owned_chat_session(session_a.id, user_b, db_session)
    assert exc_info.value.status_code == 404
