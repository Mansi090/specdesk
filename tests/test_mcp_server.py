import pytest
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk import mcp_server
from specdesk.models import Document, Page
from specdesk.retrieval.index import index_document


async def test_the_connector_finds_and_reads_a_page(session: AsyncSession) -> None:
    document = Document(code="IS 1", title="T", sha256="a" * 64, page_count=1)
    session.add(document)
    await session.flush()
    words = "The tensile strength of grade FG 200 shall be 200 MPa."
    session.add(Page(document_id=document.id, number=1, text=words))
    await session.flush()
    await index_document(session, document.id)
    await session.commit()

    tools = {tool.name for tool in await mcp_server.server.list_tools()}
    assert tools == {"list_standards", "search_standards", "read_page"}
    hits = await mcp_server.search_standards("tensile strength of FG 200")
    assert (hits[0]["code"], hits[0]["page"]) == ("IS 1", 1)
    assert await mcp_server.read_page("IS 1", 1) == words

    assert await mcp_server.search_standards("tensile", code="IS 1")
    with pytest.raises(ToolError, match="no standard"):
        await mcp_server.search_standards("tensile", code="IS 2")
