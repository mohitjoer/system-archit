"""Shared pytest fixtures for the roll-backend API tests.

Uses a per-test temporary SQLite (aiosqlite) database and overrides both the
FastAPI dependency and the app.core.db globals so REST routes and WebSocket
handlers share the exact same isolated database.
"""

from __future__ import annotations

from typing import AsyncIterator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import app.core.db as app_db
from app.core.cache import cache
from app.core.db import Base, get_db, get_read_db
from app.core.security import auth_rate_limiter
from app.main import app


@pytest_asyncio.fixture
async def test_db(tmp_path, monkeypatch):
    """Create an isolated file-backed SQLite DB per test and wire it into the app."""
    db_path = tmp_path / "test.db"
    database_url = f"sqlite+aiosqlite:///{db_path}"

    engine = create_async_engine(
        database_url,
        connect_args={"check_same_thread": False},
    )
    session_maker = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    # Patch the module globals used by REST deps, SSE streams, and WebSocket handlers.
    monkeypatch.setattr(app_db, "engine", engine)
    monkeypatch.setattr(app_db, "async_session_maker", session_maker)
    monkeypatch.setattr(app_db, "read_engine", engine)
    monkeypatch.setattr(app_db, "read_session_maker", session_maker)
    # Also set underscored names if present / for forward-compat with the spec.
    if hasattr(app_db, "_engine"):
        monkeypatch.setattr(app_db, "_engine", engine)
    if hasattr(app_db, "_session_maker"):
        monkeypatch.setattr(app_db, "_session_maker", session_maker)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_read_db] = override_get_db

    # Create schema on the test engine.
    auth_rate_limiter.reset()
    await cache.clear()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    try:
        yield {"engine": engine, "session_maker": session_maker, "db_path": db_path}
    finally:
        await cache.clear()
        auth_rate_limiter.reset()
        app.dependency_overrides.clear()
        # Ensure engine is disposed (lifespan may have already disposed it; that's ok).
        try:
            await engine.dispose()
        except Exception:
            pass


@pytest.fixture
def client(test_db):
    """Synchronous TestClient wired to the isolated test DB.

    The TestClient context triggers the FastAPI lifespan which calls init_db/close_db
    on the patched engine; init_db is idempotent and close_db disposes the engine,
    which is fine because the test_db fixture also disposes defensively.
    """
    with TestClient(app) as c:
        yield c


def register_user(client: TestClient, *, email: str, password: str, name: str, role: str):
    """Sign up (or sign in if exists) and register the user with the given role.

    Returns a dict with keys: user, token, client (the same TestClient, now authed via cookie).
    """
    # Sign up
    resp = client.post(
        "/api/auth/sign-up",
        json={"name": name, "email": email, "password": password},
    )
    if resp.status_code == 409:
        # Already exists, sign in instead
        resp = client.post(
            "/api/auth/sign-in",
            json={"email": email, "password": password},
        )
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    token = data["token"]
    user = data["user"]

    # Register role/profile
    reg_payload = {
        "firstName": name.split()[0],
        "lastName": "User",
        "role": role,
        "bio": f"{role} bio",
    }
    if role == "freelancer":
        reg_payload.update(
            {
                "skills": ["python", "fastapi"],
                "experienceLevel": "intermediate",
                "portfolio": [
                    {
                        "title": "Project A",
                        "link": "https://example.com/a",
                        "description": "Demo project",
                    }
                ],
            }
        )
    else:
        reg_payload.update(
            {
                "companyName": "Acme Inc",
                "companyWebsite": "https://acme.example.com",
            }
        )

    reg_resp = client.post(
        "/api/user/register",
        json=reg_payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert reg_resp.status_code == 200, reg_resp.text
    return {"user": user, "token": token, "role": role}


def make_auth_client(
    test_db, *, email: str, password: str, name: str, role: str
) -> tuple[TestClient, dict]:
    """Create a fresh TestClient, register a user, and return (client, user_info).

    Each returned client has its own cookie jar (session). The DB is the shared
    per-test DB from test_db.
    """
    c = TestClient(app)
    # enter context manually so lifespan runs per client; but lifespan uses patched engine
    c.__enter__()
    try:
        info = register_user(c, email=email, password=password, name=name, role=role)
    except Exception:
        c.__exit__(None, None, None)
        raise
    return c, info


@pytest.fixture
def auth_context(test_db):
    """Factory fixture that yields (client, info) pairs and cleans them up."""
    clients: list[TestClient] = []

    def _make(*, email: str, password: str, name: str, role: str):
        c = TestClient(app)
        c.__enter__()
        clients.append(c)
        info = register_user(c, email=email, password=password, name=name, role=role)
        return c, info

    yield _make

    for c in reversed(clients):
        try:
            c.__exit__(None, None, None)
        except Exception:
            pass
