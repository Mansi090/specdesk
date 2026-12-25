"""Load the corpus into the database: uv run python -m specdesk.evals.load

Safe to run again: known files are not read twice, but every index is rebuilt, so a change to the
chunking takes effect.
"""

import asyncio
import json
import time
from pathlib import Path

from specdesk.db import SessionLocal, engine
from specdesk.retrieval.index import index_document
from specdesk.services.ingest import ingest_pdf
from specdesk.services.storage import keep_pdf

MANIFEST = Path("corpus/manifest.json")
PDFS = Path("data/pdfs")


async def load(entries: list[dict[str, str]]) -> None:
    for entry in entries:
        started = time.perf_counter()
        data = (PDFS / entry["filename"]).read_bytes()
        async with SessionLocal() as session:
            document = await ingest_pdf(session, data, entry["code"], entry["title"])
            chunks = await index_document(session, document.id)
            keep_pdf(document.sha256, data)
            await session.commit()
        seconds = time.perf_counter() - started
        print(f"{entry['code']}: {document.page_count} pages, {chunks} chunks, {seconds:.0f}s")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(load(json.loads(MANIFEST.read_text())))
