"""Runtime configuration for mx-knowledge, grouped per subsystem.

Each subsystem reads its own environment-variable prefix (see ``docs/plans/``
phase 01 task 1.1). Secrets have no defaults: a missing one raises
:class:`SecretsError` with an actionable message instead of silently starting
with an empty credential.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SecretsError(ValueError):
    """A required secret was not configured."""


class DatabaseSettings(BaseSettings):
    """PostgreSQL connection settings, from discrete parts (D1)."""

    model_config = SettingsConfigDict(env_prefix="DB_", env_file=".env", extra="ignore")

    host: str = "localhost"
    port: int = 5432
    user: str = "mx_knowledge"
    password: str | None = None
    database: str = "mx_knowledge"

    def url(self) -> str:
        if not self.password:
            raise SecretsError(
                "DB_PASSWORD is not set; refuse to connect with an empty password. "
                "Set DB_PASSWORD (see .env.example)."
            )
        from urllib.parse import quote

        return (
            f"postgresql+asyncpg://{quote(self.user)}:{quote(self.password)}"
            f"@{self.host}:{self.port}/{quote(self.database)}"
        )


class ObjectStoreSettings(BaseSettings):
    """S3-compatible artifact store (default SeaweedFS) settings (D2)."""

    model_config = SettingsConfigDict(env_prefix="OBJECT_STORE_", env_file=".env", extra="ignore")

    endpoint: str = "http://localhost:8333"
    region: str = "us-east-1"
    bucket: str = "mx-knowledge"
    access_key: str = ""
    secret_key: str | None = None

    def validate_secrets(self) -> None:
        if not self.access_key or not self.secret_key:
            raise SecretsError(
                "OBJECT_STORE_ACCESS_KEY / OBJECT_STORE_SECRET_KEY are not set; "
                "the artifact store needs credentials (see .env.example)."
            )


class TemporalSettings(BaseSettings):
    """Temporal orchestration settings (D3)."""

    model_config = SettingsConfigDict(env_prefix="TEMPORAL_", env_file=".env", extra="ignore")

    host: str = "localhost:7233"
    namespace: str = "mx-knowledge"
    # Queue names are prefixed per environment so test workers never pull live work.
    queue_prefix: str = "mx"


class IngestionSettings(BaseSettings):
    """Input bounds enforced at the ingestion endpoint (R16, spec §20)."""

    model_config = SettingsConfigDict(env_prefix="INGESTION_", env_file=".env", extra="ignore")

    max_request_body_bytes: int = 10 * 1024 * 1024
    max_chunk_count: int = 20_000
    max_chunk_chars: int = 4000
    accepted_content_types: list[str] = Field(
        default_factory=lambda: ["text/plain", "text/markdown"]
    )

    @field_validator("max_request_body_bytes", "max_chunk_count", "max_chunk_chars")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be a positive integer")
        return value


class Settings(BaseModel):
    """The assembled configuration for one process."""

    database: DatabaseSettings
    object_store: ObjectStoreSettings
    temporal: TemporalSettings
    ingestion: IngestionSettings


@lru_cache
def get_settings() -> Settings:
    return Settings(
        database=DatabaseSettings(),
        object_store=ObjectStoreSettings(),
        temporal=TemporalSettings(),
        ingestion=IngestionSettings(),
    )
