from sqlalchemy import event, select

from specdesk.db import SessionLocal
from specdesk.models import Job
from specdesk.services import storage
from specdesk.services.ingest import ingest_pdf

FORM = {"code": "IS 210:1993", "title": "Grey iron castings"}


async def upload(client, headers, data: bytes, filename: str = "a.pdf"):
    return await client.post(
        "/documents/upload", headers=headers, data=FORM, files={"file": (filename, data)}
    )


async def test_upload_saves_the_file_and_queues_a_job(app, client, login, make_pdf):
    headers = await login()
    data = make_pdf("Tensile strength of grade FG 200 is 200 MPa")
    response = await upload(client, headers, data)

    assert response.status_code == 202
    job = response.json()
    assert job["status"] == "queued"
    assert storage.upload_path(job["id"]).read_bytes() == data
    assert [queued.function for queued in await app.state.queue.queued_jobs()] == ["process_upload"]
    assert (await client.get(f"/jobs/{job['id']}", headers=headers)).json() == job


async def test_same_bytes_again_reuse_the_document(app, client, login, session, make_pdf):
    headers = await login()
    data = make_pdf("Tensile strength of grade FG 200 is 200 MPa")
    document = await ingest_pdf(session, data, **FORM)
    await session.commit()

    response = await upload(client, headers, data, filename="other-name.pdf")

    assert response.status_code == 202
    assert response.json()["status"] == "done"
    assert response.json()["document_id"] == document.id
    assert await app.state.queue.queued_jobs() == []
    assert len((await client.get("/documents", headers=headers)).json()) == 1


async def test_upload_needs_login(client, make_pdf):
    assert (await upload(client, {}, make_pdf("text"))).status_code == 401


async def test_file_is_judged_by_content_not_by_name(client, login):
    response = await upload(client, await login(), b"PK\x03\x04 not a pdf", filename="real.pdf")
    assert response.status_code == 415


async def test_file_just_over_the_limit(client, login):
    response = await upload(client, await login(), b"%PDF-" + b"0" * 1024 * 1024)
    assert response.status_code == 413
    assert response.json()["error"]["message"] == "The file is larger than 1 MB."


async def test_endless_body_is_cut_off_while_reading(client, login):
    sent = 0

    async def endless():  # no Content-Length, so only counting the bytes can stop it
        nonlocal sent
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n%PDF-'
        while sent < 100:
            sent += 1
            yield b"0" * 1024 * 1024

    headers = await login() | {"Content-Type": "multipart/form-data; boundary=x"}
    response = await client.post("/documents/upload", headers=headers, content=endless())

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_entity_too_large"
    assert sent < 5  # the limit is 1 MB plus 1 MB for the form


async def test_job_is_failed_when_redis_is_down(app, client, login, session, make_pdf, monkeypatch):
    async def broken(*args, **kwargs):
        raise ConnectionError("redis://secret-host refused")

    monkeypatch.setattr(app.state.queue, "enqueue_job", broken)
    response = await upload(client, await login(), make_pdf("text"))
    assert response.status_code == 503
    assert "secret-host" not in response.text
    assert list(storage.UPLOAD_DIR.iterdir()) == []
    assert await session.scalar(select(Job.status)) == "failed"


async def test_job_of_another_user_looks_missing(client, login, make_pdf):
    job = (await upload(client, await login("owner@example.com"), make_pdf("text"))).json()
    other = await login("other@example.com")
    theirs = await client.get(f"/jobs/{job['id']}", headers=other)
    missing = await client.get("/jobs/nope", headers=other)
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json()["error"]["message"] == missing.json()["error"]["message"]


async def test_reading_documents_takes_a_fixed_number_of_queries(client, login, session, make_pdf):
    headers = await login()
    for n in range(3):
        await ingest_pdf(session, make_pdf(*[f"Document {n}, a page with text"] * 4), **FORM)
    await session.commit()

    statements = []
    engine = SessionLocal.kw["bind"].sync_engine
    event.listen(engine, "before_cursor_execute", lambda *args: statements.append(args[2]))

    listing = await client.get("/documents", headers=headers)
    assert len(listing.json()) == 3
    assert len(statements) == 2  # the user, the documents

    statements.clear()
    detail = await client.get("/documents/1", headers=headers)
    assert [page["number"] for page in detail.json()["pages"]] == [1, 2, 3, 4]
    assert len(statements) == 3  # the user, the document, its pages
    assert "pages.text" not in statements[-1]


async def test_unknown_document(client, login):
    assert (await client.get("/documents/99", headers=await login())).status_code == 404
