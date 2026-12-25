"""Search against a real Postgres and the real models: the SQL is the part most likely to break."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from specdesk.config import get_settings
from specdesk.models import Base, Chunk, Document, Page
from specdesk.retrieval.index import index_document
from specdesk.retrieval.search import Mode, search

NAME = "specdesk_search_test"

# Invented text: these are not real standards.
IRON = (
    "5 MECHANICAL PROPERTIES\n5.1 Tensile Strength\nThe minimum tensile strength of grade "
    "FG 260 test bars shall be 260 MPa when tested on a bar machined from a separately cast sample."
)
PAINT = (
    "4 SURFACE FINISH\n4.1 Coating\nThe exterior shall receive two coats of primer and one coat "
    "of enamel. Each coat shall dry for a full day before the next coat is applied to the surface."
)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    url = get_settings().database_url
    admin = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)"))
        await connection.execute(text(f"CREATE DATABASE {NAME}"))
    engine = create_async_engine(url.rsplit("/", 1)[0] + f"/{NAME}")
    async with engine.begin() as connection:
        await connection.execute(text("CREATE EXTENSION vector"))
        await connection.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        for code, title, body in [
            ("TEST 1", "Iron castings", IRON),
            ("TEST 2", "Painted panels", PAINT),
        ]:
            document = Document(code=code, title=title, sha256=code, page_count=1)
            document.pages = [Page(number=1, text=body)]
            session.add(document)
            await session.flush()
            await index_document(session, document.id)
        await session.commit()
        yield session
    await engine.dispose()
    async with admin.connect() as connection:
        await connection.execute(text(f"DROP DATABASE {NAME} WITH (FORCE)"))
    await admin.dispose()


async def test_search(session: AsyncSession) -> None:
    modes: list[Mode] = ["keyword", "dense", "hybrid"]
    for mode in modes:
        hits = await search(session, "What tensile strength must FG 260 reach?", mode=mode)
        assert (hits[0].code, hits[0].page) == ("TEST 1", 1), mode

    # No shared words, so only meaning can find it.
    paraphrase = "how long to wait between layers of paint"
    assert (await search(session, paraphrase, mode="dense"))[0].code == "TEST 2"
    assert (await search(session, paraphrase, rerank=True))[0].code == "TEST 2"

    # Punctuation and stop words must not break the text query.
    for query in ["", "   ", "the of and", "a & b | c:* ! '", "5.1(a) – <->"]:
        await search(session, query, mode="keyword")

    # Indexing again replaces the chunks instead of adding more.
    before = await session.scalar(select(func.count()).select_from(Chunk))
    await index_document(session, hits[0].document_id)
    assert await session.scalar(select(func.count()).select_from(Chunk)) == before

    # Asking inside one document must hide a better match elsewhere, in both kinds of search.
    paint = await session.scalar(select(Document.id).where(Document.code == "TEST 2"))
    modes: list[Mode] = ["keyword", "dense", "hybrid"]
    for mode in modes:
        inside = await search(
            session, "tensile strength surface", mode=mode, document_id=paint
        )
        assert {hit.code for hit in inside} == {"TEST 2"}
