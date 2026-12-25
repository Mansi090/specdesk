import asyncio
from datetime import datetime
from typing import Annotated
from uuid import uuid4

import structlog
from fastapi import APIRouter, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from specdesk.api.deps import CurrentUser, QueueDep, SessionDep
from specdesk.api.jobs import JobOut
from specdesk.config import get_settings
from specdesk.models import Document, Job, Page
from specdesk.services.ingest import page_image
from specdesk.services.storage import delete_upload, read_pdf, save_upload, sha256_of

router = APIRouter(prefix="/documents", tags=["documents"])
log = structlog.get_logger()


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    title: str
    page_count: int
    created_at: datetime


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    used_ocr: bool


class DocumentDetail(DocumentOut):
    pages: list[PageOut]


@router.post("/upload", status_code=202)
async def upload_document(
    file: UploadFile,
    code: Annotated[str, Form(min_length=1, max_length=64)],
    title: Annotated[str, Form(min_length=1, max_length=500)],
    user: CurrentUser,
    session: SessionDep,
    queue: QueueDep,
) -> JobOut:
    if not get_settings().uploads_enabled:
        raise HTTPException(403, "Uploads are turned off here.")
    max_mb = get_settings().max_upload_mb
    # BodyLimitMiddleware already stopped huge bodies; this is the exact limit for the file.
    if (file.size or 0) > max_mb * 1024 * 1024:
        raise HTTPException(413, f"The file is larger than {max_mb} MB.")
    # File name and Content-Type are chosen by the client, so look at the bytes.
    if not (await file.read(5)).startswith(b"%PDF-"):
        raise HTTPException(415, "The file is not a PDF.")

    sha256 = await asyncio.to_thread(sha256_of, file.file)
    existing = await session.scalar(select(Document).where(Document.sha256 == sha256))

    job = Job(id=str(uuid4()), user_id=user.id, status="queued", progress=0)
    session.add(job)
    if existing:
        # Same response shape as a new upload, so the client needs no special case.
        job.status, job.document_id, job.progress = "done", existing.id, existing.page_count
        await session.commit()
        return JobOut.model_validate(job)

    await asyncio.to_thread(save_upload, job.id, file.file)
    # Commit before enqueueing: the worker may start at once and must find the row.
    await session.commit()
    try:
        await queue.enqueue_job("process_upload", job.id, code, title, _job_id=job.id)
    except (RedisError, OSError) as error:
        log.exception("enqueue_failed", job_id=job.id)
        job.status, job.error = "failed", "The upload could not be queued."
        await session.commit()
        await asyncio.to_thread(delete_upload, job.id)
        raise HTTPException(503, "Uploads are unavailable right now. Please try again.") from error
    return JobOut.model_validate(job)


@router.get("")
async def list_documents(
    user: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DocumentOut]:
    # page_count is stored on the document, so listing never touches the pages table.
    documents = await session.scalars(
        select(Document).order_by(Document.id).limit(limit).offset(offset)
    )
    return [DocumentOut.model_validate(document) for document in documents]


@router.get("/{document_id}")
async def get_document(document_id: int, user: CurrentUser, session: SessionDep) -> DocumentDetail:
    # selectinload fetches all pages in one extra query; load_only skips their long text.
    document = await session.scalar(
        select(Document)
        .where(Document.id == document_id)
        .options(selectinload(Document.pages).load_only(Page.number, Page.used_ocr))
    )
    if document is None:
        raise HTTPException(404, "Document not found.")
    return DocumentDetail.model_validate(document)


@router.get("/{document_id}/pages/{number}/image", response_class=Response)
async def get_page_image(
    document_id: int, number: int, user: CurrentUser, session: SessionDep
) -> Response:
    document = await session.get(Document, document_id)
    if document is None or not 1 <= number <= document.page_count:
        raise HTTPException(404, "Page not found.")
    try:
        data = await asyncio.to_thread(read_pdf, document.sha256)
    except FileNotFoundError as error:
        raise HTTPException(404, "The PDF of this document is not stored.") from error
    except OSError as error:
        log.exception("pdf_source_failed", document_id=document_id)
        raise HTTPException(502, "The page could not be loaded. Please try again.") from error
    image = await page_image(data, number)
    # A document never changes: its id belongs to one exact file.
    headers = {"Cache-Control": "private, max-age=86400"}
    return Response(image, media_type="image/png", headers=headers)
