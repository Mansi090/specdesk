"""Background ingestion. Run with: uv run arq specdesk.worker.WorkerSettings"""

import asyncio
from typing import Any

import structlog
from arq import Retry
from arq.connections import RedisSettings
from sqlalchemy import update

from specdesk.config import get_settings
from specdesk.db import SessionLocal
from specdesk.models import Job
from specdesk.services.ingest import InvalidPdfError, ingest_pdf
from specdesk.services.logs import configure_logging
from specdesk.services.storage import delete_upload, keep_pdf, upload_path

MAX_RETRIES = 3
RETRY_DELAY_S = 5
JOB_TIMEOUT_S = 60 * 60  # OCR of a long scan takes many minutes

log = structlog.get_logger()


async def process_upload(ctx: dict[str, Any], job_id: str, code: str, title: str) -> None:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(job_id=job_id)
    attempt: int = ctx["job_try"]

    async with SessionLocal() as session:
        job = await session.get(Job, job_id)
    # arq may deliver a job twice (at-least-once), so finished work is not repeated.
    if job is None or job.status in ("done", "failed"):
        return
    # Only reachable if earlier attempts killed the whole worker, for example out of memory.
    if attempt > MAX_RETRIES + 1:
        await _fail(job_id, "The document could not be processed.")
        return

    await _update_job(job_id, status="running", progress=0)
    try:
        # Our own timeout, shorter than arq's: arq's would cancel us before we record the failure.
        async with asyncio.timeout(JOB_TIMEOUT_S):
            await _ingest_and_index(job_id, code, title)
    except InvalidPdfError as error:
        await _fail(job_id, str(error))
    except Exception as error:
        log.exception("ingest_failed", attempt=attempt)
        if attempt <= MAX_RETRIES:
            await _update_job(job_id, status="queued")
            raise Retry(defer=attempt * RETRY_DELAY_S) from error
        # The real error stays in the log: it can contain paths or SQL.
        await _fail(job_id, "The document could not be processed. Please try again later.")
    else:
        await asyncio.to_thread(delete_upload, job_id)
        log.info("ingest_done")


async def _ingest_and_index(job_id: str, code: str, title: str) -> None:
    from specdesk.retrieval.index import index_document  # loads the embedding model

    async def save_progress(page: int) -> None:
        await _update_job(job_id, progress=page)

    data = await asyncio.to_thread(upload_path(job_id).read_bytes)
    # One transaction for pages, chunks and the "done" status: readers see all of it or none.
    async with SessionLocal() as session:
        document = await ingest_pdf(session, data, code, title, on_page=save_progress)
        await index_document(session, document.id)
        # Before the commit: a visible document must always have its PDF.
        await asyncio.to_thread(keep_pdf, document.sha256, data)
        await session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(status="done", document_id=document.id, progress=document.page_count)
        )
        await session.commit()


async def _update_job(job_id: str, **values: Any) -> None:
    """Uses its own transaction so progress is visible before the ingest commits."""
    async with SessionLocal() as session:
        await session.execute(update(Job).where(Job.id == job_id).values(**values))
        await session.commit()


async def _fail(job_id: str, message: str) -> None:
    await _update_job(job_id, status="failed", error=message)
    await asyncio.to_thread(delete_upload, job_id)


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging()


class WorkerSettings:
    functions = [process_upload]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 1  # OCR and embedding are heavy, and pymupdf is not thread-safe
    max_tries = MAX_RETRIES + 2  # one spare, so process_upload can record a crash loop as failed
    job_timeout = JOB_TIMEOUT_S + 60
