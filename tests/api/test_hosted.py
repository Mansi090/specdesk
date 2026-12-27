"""The settings used where the app is hosted: invite only, no uploads."""

from specdesk.config import Settings, get_settings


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


def test_a_database_url_from_a_host_works_with_asyncpg() -> None:
    given = "postgresql://u:p%40@h.example/db?sslmode=require&channel_binding=require"
    expected = "postgresql+asyncpg://u:p%40@h.example/db?ssl=require"
    assert Settings(database_url=given).database_url == expected
