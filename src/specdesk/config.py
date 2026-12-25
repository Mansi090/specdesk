from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SPECDESK_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://specdesk:specdesk@localhost:5433/specdesk"
    redis_url: str = "redis://localhost:6380/0"
    jwt_secret: str = ""
    anthropic_api_key: str = ""
    answer_model: str = "claude-opus-5-6"
    answers_per_day: int = 100
    max_upload_mb: int = 40
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"


@lru_cache
def get_settings() -> Settings:
    return Settings()
