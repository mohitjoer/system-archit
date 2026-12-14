"""Environment-backed settings for the backend."""

from functools import lru_cache
import logging

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


def _normalize_db_url(raw: str) -> str:
    if raw.startswith("postgresql://"):
        return raw.replace("postgresql://", "postgresql+asyncpg://", 1)
    if raw.startswith("postgres://"):
        return raw.replace("postgres://", "postgresql+asyncpg://", 1)
    return raw


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/freelancebase"
    read_database_url: str = ""
    redis_url: str = ""
    jwt_secret: str = ""
    data_encryption_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 7
    room_token_ttl_seconds: int = 2 * 60 * 60
    cookie_name: str = "fb_session"
    cookie_secure: bool = False
    frontend_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    auth_rate_limit_per_minute: int = 60

    # Database connection pool tuning (PostgreSQL / PgBouncer)
    db_pool_size: int = 20
    db_max_overflow: int = 20
    db_pool_recycle: int = 1800
    db_pgbouncer: bool = False
    sql_echo: bool = False

    # Cache TTLs (seconds; capped at cache_max_ttl_seconds=60 so unused entries free up)
    cache_max_ttl_seconds: int = 60
    cache_ttl_jobs_seconds: int = 10
    cache_ttl_job_detail_seconds: int = 30
    cache_ttl_profile_seconds: int = 60
    cache_ttl_dashboard_seconds: int = 10
    cache_ttl_notifications_seconds: int = 15
    cache_ttl_sitemap_seconds: int = 60

    @property
    def normalized_database_url(self) -> str:
        return _normalize_db_url(self.database_url)

    @property
    def normalized_read_database_url(self) -> str:
        return _normalize_db_url(self.read_database_url or self.database_url)

    @property
    def effective_jwt_secret(self) -> str:
        if self.jwt_secret:
            return self.jwt_secret
        logger.warning("JWT_SECRET is unset; using an insecure development secret")
        return "dev-secret-change-in-production"

    @property
    def effective_encryption_key(self) -> bytes:
        """Return a 32-byte AES-256 key derived via HKDF-SHA256."""
        ikm = (self.data_encryption_key or self.effective_jwt_secret).encode("utf-8")
        if not self.data_encryption_key:
            logger.warning(
                "DATA_ENCRYPTION_KEY is unset; deriving field encryption key from JWT_SECRET"
            )
        return HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b"freelancebase-field-encryption-v1",
            info=b"aes-256-gcm",
        ).derive(ikm)

    @property
    def effective_blind_index_key(self) -> bytes:
        """Return a separate 32-byte HMAC key for deterministic PII blind indexes."""
        ikm = (self.data_encryption_key or self.effective_jwt_secret).encode("utf-8")
        return HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b"freelancebase-blind-index-v1",
            info=b"hmac-sha256",
        ).derive(ikm)

    @property
    def cors_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.frontend_origins.split(",")
            if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
