from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.models import Chunk, Document, Page
from specdesk.retrieval.chunking import STRATEGIES, chunk_page
from specdesk.retrieval.embeddings import embed_passages


async def index_document(session: AsyncSession, document_id: int) -> int:
    """Rebuild a document's chunks under both strategies. The caller commits."""
    document = await session.get(Document, document_id)
    if document is None:
        raise LookupError(f"document {document_id} does not exist")
    pages = (
        await session.scalars(
            select(Page).where(Page.document_id == document_id).order_by(Page.number)
        )
    ).all()

    chunks = [
        Chunk(
            document_id=document_id,
            page_number=page.number,
            strategy=strategy,
            clause=piece.clause,
            text=piece.text,
        )
        for strategy in STRATEGIES
        for page in pages
        for piece in chunk_page(page.text, strategy)
    ]
    # The standard's name is embedded with each piece: a clause rarely says which standard it is
    # from, but the question usually does.
    heading = f"{document.code} {document.title}"
    vectors = await embed_passages([f"{heading}\n{c.text}" for c in chunks])
    for chunk, vector in zip(chunks, vectors, strict=True):
        chunk.embedding = vector

    await session.execute(delete(Chunk).where(Chunk.document_id == document_id))
    session.add_all(chunks)
    await session.flush()
    return len(chunks)
