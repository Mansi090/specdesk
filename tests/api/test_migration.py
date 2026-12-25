import asyncio

from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command
from specdesk.config import get_settings


def _names(sql: str) -> set[str]:
    async def query() -> set[str]:
        engine = create_async_engine(get_settings().database_url)
        async with engine.connect() as connection:
            names = set((await connection.scalars(text(sql))).all())
        await engine.dispose()
        return names

    return asyncio.run(query())


def test_migration_matches_models_and_can_be_undone(database: None, alembic_config: Config):
    command.check(alembic_config)  # fails if models.py and the migration have drifted apart
    # `check` cannot see index types, so look those up.
    indexes = " ".join(_names("SELECT indexdef FROM pg_indexes WHERE tablename = 'chunks'"))
    assert "USING hnsw (embedding vector_cosine_ops)" in indexes
    assert "USING gin (search)" in indexes

    command.downgrade(alembic_config, "base")
    assert _names("SELECT tablename FROM pg_tables WHERE schemaname = 'public'") == {
        "alembic_version"
    }
    assert "vector" not in _names("SELECT extname FROM pg_extension")
    command.upgrade(alembic_config, "head")
