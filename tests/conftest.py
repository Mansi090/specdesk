"""Shared fixtures. Tests use the compose Postgres and Redis, but never the real database."""

# ruff: noqa: E402  (settings must be in place before the imports below)

import asyncio
import os
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

# Set before importing specdesk, because specdesk.db creates its engine at import time.
# "postgres" is the empty maintenance database that always exists; `database` below switches
# to a new one. The process id keeps two test runs from sharing (and dropping) one database.
SERVER = "postgresql://specdesk:specdesk@localhost:5433"
TEST_DB = f"specdesk_test_{os.getpid()}"
ASYNC_SERVER = SERVER.replace("://", "+asyncpg://")
os.environ["SPECDESK_DATABASE_URL"] = f"{ASYNC_SERVER}/postgres"
os.environ["SPECDESK_REDIS_URL"] = "redis://localhost:6380/15"  # the app uses number 0
os.environ["SPECDESK_JWT_SECRET"] = "test-secret-that-is-long-enough-for-hs256"
os.environ["SPECDESK_MAX_UPLOAD_MB"] = "1"
os.environ["SPECDESK_ANTHROPIC_API_KEY"] = ""  # tests must never call the paid API

import asyncpg
import pymupdf
import pytest
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from alembic import command
from specdesk.config import get_settings
from specdesk.db import SessionLocal
from specdesk.main import create_app
from specdesk.models import Base
from specdesk.services import storage

ROOT = Path(__file__).parent.parent


async def _admin(sql: str) -> None:
    connection = await asyncpg.connect(f"{SERVER}/postgres")
    await connection.execute(sql)
    await connection.close()


@pytest.fixture(scope="session")
def alembic_config() -> Config:
    return Config(ROOT / "alembic.ini")


@pytest.fixture(scope="session")
def database(alembic_config: Config) -> Iterator[None]:
    """A new database built by the real migration, so the migration is tested as well."""
    asyncio.run(_admin(f"CREATE DATABASE {TEST_DB}"))
    get_settings().database_url = f"{ASYNC_SERVER}/{TEST_DB}"
    try:
        command.upgrade(alembic_config, "head")
        # Each test has its own event loop and a pooled connection cannot move between loops.
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        SessionLocal.configure(bind=engine)
        yield
    finally:
        asyncio.run(_admin(f"DROP DATABASE {TEST_DB} WITH (FORCE)"))


@pytest.fixture
async def session(database: None) -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
        await session.rollback()
        tables = ", ".join(Base.metadata.tables)
        await session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await session.commit()


@pytest.fixture
async def app(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[FastAPI]:
    monkeypatch.setattr(storage, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(storage, "LIBRARY_DIR", tmp_path / "library")
    app = create_app()
    await app.state.queue.flushdb()
    yield app
    await app.state.queue.aclose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    # By default httpx re-raises server errors; we want the 500 response a real client sees.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def login(client: AsyncClient) -> Callable[..., object]:
    """`headers = await login("a@example.com")` registers a user and returns auth headers."""

    async def _login(email: str = "user@example.com") -> dict[str, str]:
        body = {"email": email, "password": "correct horse"}
        await client.post("/auth/register", json=body)
        response = await client.post("/auth/login", json=body)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _login


@pytest.fixture
def make_pdf() -> Callable[..., bytes]:
    """Build a PDF with one page per string. Scanned pages hold a picture of the text."""

    def _make_pdf(*pages: str, scanned: bool = False) -> bytes:
        pdf = pymupdf.open()
        for content in pages:
            page = pdf.new_page()
            page.insert_text((72, 100), content, fontsize=14)
            if scanned:
                picture = page.get_pixmap(dpi=200)
                pdf.delete_page(-1)
                page = pdf.new_page()
                page.insert_image(page.rect, pixmap=picture)
        return pdf.tobytes()

    return _make_pdf
