"""Async SQLAlchemy engines (primary + optional read replica), pools, and schema init."""

from collections.abc import AsyncIterator
from importlib import import_module

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM tables."""


def _build_engine(db_url: str, settings: Settings) -> AsyncEngine:
    options: dict[str, object] = {"echo": settings.sql_echo}
    parsed = make_url(db_url)
    if parsed.drivername.startswith("sqlite+"):
        options["connect_args"] = {"check_same_thread": False}
        if parsed.database in (None, "", ":memory:"):
            options["poolclass"] = StaticPool
    else:
        options["pool_size"] = settings.db_pool_size
        options["max_overflow"] = settings.db_max_overflow
        options["pool_recycle"] = settings.db_pool_recycle
        options["pool_pre_ping"] = True
        if settings.db_pgbouncer and "asyncpg" in parsed.drivername:
            options["connect_args"] = {"statement_cache_size": 0}
    return create_async_engine(db_url, **options)


settings = get_settings()
database_url = settings.normalized_database_url
read_database_url = settings.normalized_read_database_url

engine = _build_engine(database_url, settings)
async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

if read_database_url != database_url:
    read_engine = _build_engine(read_database_url, settings)
    read_session_maker = async_sessionmaker(
        read_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
else:
    read_engine = engine
    read_session_maker = async_session_maker


def get_session_maker() -> async_sessionmaker[AsyncSession]:
    """Return the shared maker for short-lived sessions outside request scope."""
    return async_session_maker


async def init_db() -> None:
    """Import every model and create missing tables + pg_trgm search indexes."""
    import_module("app.models.tables")
    async with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            # Serialize DDL across multi-worker pods booting simultaneously.
            await connection.execute(text("SELECT pg_advisory_xact_lock(724910234)"))
        await connection.run_sync(Base.metadata.create_all)
        if connection.dialect.name == "postgresql":
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            await connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_jobs_title_trgm ON jobs USING gin (title gin_trgm_ops)"
                )
            )
            await connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_jobs_desc_trgm ON jobs USING gin (description gin_trgm_ops)"
                )
            )
            await connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_jobs_cat_trgm ON jobs USING gin (category gin_trgm_ops)"
                )
            )


async def close_db() -> None:
    """Dispose the async engines and their connection pools."""
    if read_engine is not engine:
        await read_engine.dispose()
    await engine.dispose()


async def get_db() -> AsyncIterator[AsyncSession]:
    """Yield a primary read/write async session."""
    async with async_session_maker() as session:
        yield session


async def get_read_db() -> AsyncIterator[AsyncSession]:
    """Yield a read-replica async session (falls back to primary when unconfigured)."""
    async with read_session_maker() as session:
        yield session
