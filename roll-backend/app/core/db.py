"""Async SQLAlchemy engine, session helpers, and schema initialization."""

from collections.abc import AsyncIterator
from importlib import import_module

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM tables."""


settings = get_settings()
database_url = settings.normalized_database_url
engine_options: dict[str, object] = {"echo": settings.sql_echo}
url = make_url(database_url)
if url.drivername.startswith("sqlite+"):
    engine_options["connect_args"] = {"check_same_thread": False}
    if url.database in (None, "", ":memory:"):
        engine_options["poolclass"] = StaticPool

engine = create_async_engine(database_url, **engine_options)
async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


def get_session_maker() -> async_sessionmaker[AsyncSession]:
    """Return the shared maker for short-lived sessions outside request scope."""
    return async_session_maker


async def init_db() -> None:
    """Import every model and create missing tables in the configured database."""
    import_module("app.models.tables")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def close_db() -> None:
    """Dispose the async engine and its connection pool."""
    await engine.dispose()


async def get_db() -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped async session."""
    async with async_session_maker() as session:
        yield session
