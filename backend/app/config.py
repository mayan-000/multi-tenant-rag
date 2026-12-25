from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    cors_origins: str = "http://localhost:5173"
    ingestion_concurrency: int = 1
    enable_background_worker: bool = True
    worker_poll_interval_seconds: float = 1.5

    # PostgreSQL
    database_url: str = "postgresql+asyncpg://app_user:app_password@localhost:5432/rag_db"
    worker_database_url: str = (
        "postgresql+asyncpg://worker_user:worker_password@localhost:5432/rag_db"
    )
    migration_database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/rag_db"
    )
    app_db_password: str = "app_password"

    # Auth
    jwt_secret_key: str = "replace-with-a-long-random-secret-key"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    # Gemini
    gemini_api_key: str = ""
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_embedding_dim: int = 768
    gemini_llm_model: str = "gemini-3.5-flash-lite"

    # Cohere
    cohere_api_key: str = ""
    cohere_rerank_model: str = "rerank-v3.5"

    # Object Storage (R2 / MinIO)
    r2_endpoint_url: str = "http://localhost:9000"
    r2_access_key_id: str = "minioadmin"
    r2_secret_access_key: str = "minioadmin"
    r2_bucket_name: str = "rag-documents"
    r2_region: str = "auto"

    # Redis
    upstash_redis_rest_url: str = ""
    upstash_redis_rest_token: str = ""
    redis_url: str = "redis://localhost:6379/0"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
