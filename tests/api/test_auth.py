from datetime import UTC, datetime, timedelta

import jwt
import pytest

from specdesk.config import get_settings
from specdesk.main import create_app
from specdesk.services.security import create_token

BODY = {"email": "user@example.com", "password": "correct horse"}


async def test_register_then_login_gives_a_working_token(client, login):
    headers = await login()
    assert (await client.get("/documents", headers=headers)).status_code == 200


async def test_register_never_returns_or_stores_the_password(client):
    response = await client.post("/auth/register", json=BODY)
    assert response.status_code == 201
    assert response.json() == {"id": 1, "email": "user@example.com"}


async def test_same_email_in_other_case_is_a_conflict(client):
    await client.post("/auth/register", json=BODY)
    response = await client.post("/auth/register", json=BODY | {"email": "USER@example.com"})
    assert response.status_code == 409


async def test_wrong_password_and_unknown_email_look_the_same(client):
    await client.post("/auth/register", json=BODY)
    wrong = await client.post("/auth/login", json=BODY | {"password": "wrong password"})
    unknown = await client.post("/auth/login", json=BODY | {"email": "no@example.com"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def _token(secret: str, **claims) -> str:
    in_an_hour = datetime.now(UTC) + timedelta(hours=1)
    return jwt.encode({"sub": "1", "exp": in_an_hour} | claims, secret, algorithm="HS256")


async def test_bad_tokens_are_rejected(client, login):
    await login()  # user 1 exists, so only the token itself can be the reason for a 401
    secret = get_settings().jwt_secret
    bad_tokens = {
        "garbage": "abc",
        "forged": _token("another-secret-that-is-also-long-enough"),
        "expired": _token(secret, exp=datetime.now(UTC) - timedelta(seconds=1)),
        "unsigned": jwt.encode({"sub": "1", "exp": 9999999999}, None, algorithm="none"),
        "deleted user": create_token(999),
    }
    for reason, token in bad_tokens.items():
        response = await client.get("/documents", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, reason


@pytest.mark.parametrize("path", ["/documents", "/documents/1", "/jobs/x"])
async def test_reading_needs_login(client, path):
    response = await client.get(path)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("secret", ["", "short"])
def test_app_refuses_to_start_without_a_real_secret(monkeypatch, secret):
    monkeypatch.setattr(get_settings(), "jwt_secret", secret)
    with pytest.raises(RuntimeError, match="SPECDESK_JWT_SECRET"):
        create_app()
