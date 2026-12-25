"""SpecDesk as tools for Claude, over stdio.

    claude mcp add specdesk -- uv run --directory ~/specdesk python -m specdesk.mcp_server

Claude does the answering, so this needs no API key.
"""

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import select

from specdesk.db import SessionLocal
from specdesk.models import Document, Page
from specdesk.retrieval.search import search

server = MCPServer(
    "specdesk",
    instructions=(
        "Search a small library of Indian Standards for iron and steel castings and their tests. "
        "Cite the standard and PDF page for every value. If the pages do not contain the answer, "
        "say so. The text comes from scans and can contain misread digits, so mention any value "
        "that looks wrong."
    ),
)


@server.tool()
async def list_standards() -> list[dict[str, str | int]]:
    """List every standard in the library, with its code, title and number of pages."""
    async with SessionLocal() as session:
        documents = await session.scalars(select(Document).order_by(Document.code))
        return [{"code": d.code, "title": d.title, "pages": d.page_count} for d in documents]


@server.tool()
async def search_standards(
    question: str, limit: int = 8, code: str | None = None
) -> list[dict[str, str | int]]:
    """Find the passages that best match a question. Write a full question with grade names and
    units, not keywords. If a table looks cut off, read the whole page with read_page.
    Give `code` to search inside one standard only."""
    async with SessionLocal() as session:
        document_id = None
        if code is not None:
            document_id = await session.scalar(select(Document.id).where(Document.code == code))
            if document_id is None:
                raise ToolError(f"There is no standard {code!r}. Check list_standards.")
        k = min(max(limit, 1), 20)
        hits = await search(session, question, k=k, rerank=True, document_id=document_id)
    return [{"code": h.code, "page": h.page, "text": h.text} for h in hits]


@server.tool()
async def read_page(code: str, page: int) -> str:
    """Read one whole page. `code` must be exactly as returned by the other tools, for example
    "IS 210:2009"."""
    async with SessionLocal() as session:
        text = await session.scalar(
            select(Page.text).join(Document).where(Document.code == code, Page.number == page)
        )
    if text is None:
        raise ToolError(f"There is no page {page} in {code!r}. Check list_standards.")
    return text


if __name__ == "__main__":
    server.run()
