from io import BytesIO

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.models import Document
from specdesk.services.ingest import ingest_pdf
from specdesk.services.storage import sha256_of


async def test_a_page_is_shown_as_an_image(
    client: AsyncClient, session: AsyncSession, login, make_pdf
) -> None:
    data = make_pdf("one", "two")
    digest = sha256_of(BytesIO(data))
    document = Document(code="IS 1", title="T", sha256=digest, page_count=2)
    session.add(document)
    await session.commit()
    url = f"/documents/{document.id}/pages"
    headers = await login()

    assert (await client.get(f"{url}/1/image")).status_code == 401
    assert (await client.get(f"{url}/1/image", headers=headers)).status_code == 404  # no PDF yet
    document.pdf = data
    await session.commit()
    response = await client.get(f"{url}/2/image", headers=headers)
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")
    for outside in (0, 3):
        assert (await client.get(f"{url}/{outside}/image", headers=headers)).status_code == 404


async def test_loading_again_adds_a_missing_pdf(session: AsyncSession, make_pdf) -> None:
    data = make_pdf("A page with enough text that it does not need text recognition.")
    first = await ingest_pdf(session, data, "IS 1", "T")
    assert await session.scalar(select(Document.pdf)) == data
    first.pdf = None  # as in a database from before PDFs were stored
    await session.commit()
    again = await ingest_pdf(session, data, "IS 1", "T")
    await session.commit()
    assert again.id == first.id
    assert await session.scalar(select(Document.pdf)) == data


async def test_the_web_page_is_served(client: AsyncClient) -> None:
    assert "SpecDesk" in (await client.get("/")).text
    for name in ("app.js", "app.css"):
        assert (await client.get(f"/static/{name}")).status_code == 200
