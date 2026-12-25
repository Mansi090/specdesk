from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import field_validator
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
    uploads_enabled: bool = True  # off where no worker runs
    signup_code: str = ""  # when set, only people who know it can register
    data_dir: Path = Path("data")
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"

    @field_validator("database_url")
    @classmethod
    def use_asyncpg(cls, url: str) -> str:
        """Hosts hand out `postgresql://...?sslmode=require`; asyncpg names both differently."""
        parts = urlsplit(url)
        if parts.scheme not in ("postgres", "postgresql"):
            return url
        ssl = "ssl=require" if "sslmode=require" in parts.query else ""
        return parts._replace(scheme="postgresql+asyncpg", query=ssl).geturl()


@lru_cache
def get_settings() -> Settings:
    return Settings()
