import sys
from types import SimpleNamespace

import pymupdf
import pytest
from arq import Retry
from arq.worker import Worker
from sqlalchemy import func, select

from specdesk import worker
from specdesk.models import Chunk, Document, Job, Page, User
from specdesk.services import ingest, storage
from specdesk.services.ingest import InvalidPdfError, ingest_pdf

FORM = {"code": "IS 210:1993", "title": "Grey iron castings"}
TEXT = "Tensile strength of grade FG 200 is 200 MPa"


@pytest.fixture
def index(monkeypatch):
    """Replaces the embedding step, which needs a model download. Set `.error` to make it fail."""
    fake = SimpleNamespace(error=None)

    async def index_document(session, document_id):
        chunk = Chunk(document_id=document_id, page_number=1, strategy="fixed", text="chunk")
        session.add(chunk)
        await session.flush()
        if fake.error:
            raise fake.error
        return 1

    fake.index_document = index_document
    monkeypatch.setitem(sys.modules, "specdesk.retrieval.index", fake)
    return fake


@pytest.fixture
async def queued_job(app, session, make_pdf):
    user = User(email="user@example.com", password_hash="x")
    session.add(user)
    await session.flush()
    session.add(Job(id="job-1", user_id=user.id, status="queued", progress=0))
    await session.commit()
    storage.upload_path("job-1").write_bytes(make_pdf(TEXT, TEXT))


async def count(session, model) -> int:
    return await session.scalar(select(func.count()).select_from(model))


async def read_job(session) -> Job:
    return await session.scalar(select(Job).execution_options(populate_existing=True))


async def test_ingest_reads_every_page_and_reports_progress(session, make_pdf):
    seen = []

    async def on_page(number):
        seen.append(number)

    document = await ingest_pdf(session, make_pdf(TEXT, TEXT + " second"), **FORM, on_page=on_page)
    assert seen == [1, 2]
    assert document.page_count == 2
    assert [(p.number, p.text, p.used_ocr) for p in document.pages] == [
        (1, TEXT, False),
        (2, TEXT + " second", False),
    ]


async def test_ingest_twice_gives_one_document(session, make_pdf):
    data = make_pdf(TEXT)
    first = await ingest_pdf(session, data, **FORM)
    second = await ingest_pdf(session, data, **FORM)
    assert first.id == second.id


async def test_scanned_page_goes_through_ocr(session, make_pdf):
    document = await ingest_pdf(session, make_pdf(TEXT, scanned=True), **FORM)
    assert document.pages[0].used_ocr
    assert "Tensile strength" in document.pages[0].text


async def test_slow_ocr_is_stopped(session, make_pdf, monkeypatch):
    monkeypatch.setattr(ingest, "OCR_TIMEOUT_S", 0.001)
    with pytest.raises(TimeoutError):
        await ingest_pdf(session, make_pdf(TEXT, scanned=True), **FORM)


async def test_damaged_and_locked_files_are_invalid(session, make_pdf):
    pdf = pymupdf.open(stream=make_pdf(TEXT))
    locked = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret")
    with pytest.raises(InvalidPdfError, match="password"):
        await ingest_pdf(session, locked, **FORM)
    with pytest.raises(InvalidPdfError):
        await ingest_pdf(session, b"%PDF-1.7 but nothing else", **FORM)


async def test_ingest_does_not_commit(session, make_pdf):
    await ingest_pdf(session, make_pdf(TEXT), **FORM)
    await session.rollback()
    assert await count(session, Document) == await count(session, Page) == 0


async def test_worker_finishes_a_job(queued_job, index, session):
    await worker.process_upload({"job_try": 1}, "job-1", **FORM)
    job = await read_job(session)
    assert (job.status, job.progress, job.error) == ("done", 2, None)
    assert job.document_id is not None
    assert await count(session, Page) == 2
    assert not storage.upload_path("job-1").exists()


async def test_failure_after_pages_are_written_leaves_nothing_behind(queued_job, index, session):
    index.error = RuntimeError("disk /private/path is full")
    with pytest.raises(Retry):
        await worker.process_upload({"job_try": 1}, "job-1", **FORM)
    for model in (Document, Page, Chunk):
        assert await count(session, model) == 0
    assert (await read_job(session)).status == "queued"
    assert storage.upload_path("job-1").exists()  # the retry needs it


async def test_last_failure_is_recorded_without_internal_details(queued_job, index, session):
    index.error = RuntimeError("disk /private/path is full")
    await worker.process_upload({"job_try": worker.MAX_RETRIES + 1}, "job-1", **FORM)
    job = await read_job(session)
    assert job.status == "failed"
    assert "/private/path" not in job.error
    assert not storage.upload_path("job-1").exists()


async def test_bad_file_fails_at_once_with_a_useful_message(queued_job, index, session):
    storage.upload_path("job-1").write_bytes(b"%PDF-1.7 but nothing else")
    await worker.process_upload({"job_try": 1}, "job-1", **FORM)
    job = await read_job(session)
    assert (job.status, job.error) == ("failed", "This PDF is damaged and could not be opened.")


async def test_job_that_keeps_killing_the_worker_is_failed(queued_job, index, session):
    await worker.process_upload({"job_try": worker.MAX_RETRIES + 2}, "job-1", **FORM)
    assert (await read_job(session)).status == "failed"


async def test_real_arq_worker_retries_three_times(app, queued_job, index, session, monkeypatch):
    """The other tests call the function directly; this one goes through Redis."""
    monkeypatch.setattr(worker, "RETRY_DELAY_S", 0)
    attempts = []
    original = index.index_document

    async def failing_index(session, document_id):
        attempts.append(document_id)
        await original(session, document_id)
        raise RuntimeError("still down")

    index.index_document = failing_index
    await app.state.queue.enqueue_job("process_upload", "job-1", **FORM)
    arq_worker = Worker(
        functions=worker.WorkerSettings.functions,
        redis_pool=app.state.queue,
        max_tries=worker.WorkerSettings.max_tries,
        burst=True,
        poll_delay=0.05,
        handle_signals=False,
    )
    await arq_worker.main()
    assert len(attempts) == 4  # the first try and three retries
    assert (await read_job(session)).status == "failed"
