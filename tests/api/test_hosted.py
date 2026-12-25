"""The settings used where the app is hosted: invite only, no uploads, no lasting disk."""

import hashlib
import json

import pytest

from specdesk.config import Settings, get_settings
from specdesk.services import storage


async def test_registering_needs_the_invite_code(client, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "signup_code", "let me in")
    body = {"email": "a@example.com", "password": "correct horse"}
    assert (await client.post("/auth/register", json=body)).status_code == 403
    wrong = await client.post("/auth/register", json=body | {"signup_code": "guess \u00e9"})
    assert wrong.status_code == 403
    right = await client.post("/auth/register", json=body | {"signup_code": "let me in"})
    assert right.status_code == 201


async def test_uploads_can_be_turned_off(client, login, monkeypatch, make_pdf) -> None:
    monkeypatch.setattr(get_settings(), "uploads_enabled", False)
    response = await client.post(
        "/documents/upload",
        files={"file": ("a.pdf", make_pdf("text"), "application/pdf")},
        data={"code": "IS 1", "title": "T"},
        headers=await login(),
    )
    assert response.status_code == 403
    assert (await client.get("/features")).json()["uploads"] is False


def test_a_missing_pdf_is_fetched_once_and_checked(tmp_path, monkeypatch) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(b"%PDF-original")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps([{"sha256": digest, "url": source.as_uri()}]))
    monkeypatch.setattr(storage, "MANIFEST", manifest)
    monkeypatch.setattr(storage, "LIBRARY_DIR", tmp_path / "library")

    with pytest.raises(FileNotFoundError):
        storage.read_pdf("0" * 64)  # not in the manifest
    source.write_bytes(b"%PDF-changed")
    with pytest.raises(OSError, match="different file"):
        storage.read_pdf(digest)
    source.write_bytes(b"%PDF-original")
    assert storage.read_pdf(digest) == b"%PDF-original"
    source.unlink()
    assert storage.read_pdf(digest) == b"%PDF-original"


def test_a_database_url_from_a_host_works_with_asyncpg() -> None:
    given = "postgresql://u:p%40@h.example/db?sslmode=require&channel_binding=require"
    expected = "postgresql+asyncpg://u:p%40@h.example/db?ssl=require"
    assert Settings(database_url=given).database_url == expected
