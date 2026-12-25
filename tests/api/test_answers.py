"""Saved answers and the login limit."""

from datetime import timedelta

import pytest
from fake_claude import CITATION, events, reply, text
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.api import ask, deps
from specdesk.services.limits import count_up


async def test_an_answer_can_be_reopened_and_rated(client, login, claude) -> None:
    claude(reply(text("FG 200 needs 200 MPa."), CITATION))
    headers = await login()
    done = (await events(client, headers))[-1][1]
    url = f"/answers/{done['id']}"

    saved = (await client.get(url, headers=headers)).json()
    assert saved["parts"][0] == {"text": "FG 200 needs 200 MPa."}
    assert saved["sources"][saved["parts"][1]["source"]]["page"] == 8
    assert saved["helpful"] is None

    rating = await client.put(f"{url}/rating", json={"helpful": False}, headers=headers)
    assert rating.status_code == 204
    listed = (await client.get("/answers", headers=headers)).json()
    assert [(a["id"], a["helpful"]) for a in listed] == [(done["id"], False)]


async def test_answers_are_private(client, login, claude) -> None:
    claude(reply(text("Yes."), CITATION))
    done = (await events(client, await login("a@example.com")))[-1][1]
    other = await login("b@example.com")
    url = f"/answers/{done['id']}"
    assert (await client.get("/answers", headers=other)).json() == []
    assert (await client.get(url, headers=other)).status_code == 404
    rating = await client.put(f"{url}/rating", json={"helpful": True}, headers=other)
    assert rating.status_code == 404
    assert (await client.get(url)).status_code == 401


async def test_the_reader_keeps_an_answer_that_could_not_be_saved(
    client, login, claude, monkeypatch
) -> None:
    claude(reply(text("Yes."), CITATION))
    headers = await login()

    def broken() -> None:
        raise ask.SQLAlchemyError("database is down")

    monkeypatch.setattr(ask, "SessionLocal", broken)
    name, done = (await events(client, headers))[-1]
    assert (name, done["status"], done["id"]) == ("done", "answered", None)


async def test_password_guessing_is_slowed_down(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(deps, "LOGIN_ATTEMPTS", 2)
    body = {"email": "user@example.com", "password": "wrong guess"}
    codes = [(await client.post("/auth/login", json=body)).status_code for _ in range(3)]
    assert codes == [401, 401, 429]


async def test_a_limit_starts_again_after_its_window(session: AsyncSession) -> None:
    long, over = timedelta(hours=1), timedelta(seconds=-1)
    assert [await count_up(session, "a", long) for _ in range(3)] == [1, 2, 3]
    assert [await count_up(session, "b", over) for _ in range(2)] == [1, 1]
