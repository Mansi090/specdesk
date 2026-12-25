import pytest


async def broken(*args, **kwargs):
    raise ConnectionError("password=hunter2 host=internal")


async def test_every_error_has_the_same_shape(app, client, login):
    @app.get("/crash")
    async def crash():
        raise ValueError("secret detail")

    headers = await login()
    responses = {
        404: await client.get("/no-such-url"),
        405: await client.delete("/health"),
        401: await client.get("/documents"),
        422: await client.get("/documents/abc", headers=headers),
        500: await client.get("/crash"),
    }
    for status, response in responses.items():
        assert response.status_code == status
        error = response.json()["error"]
        assert set(error) == {"code", "message", "request_id", "fields"}
        assert error["request_id"] == response.headers["X-Request-ID"]
    assert "secret detail" not in responses[500].text


async def test_validation_errors_name_the_field_but_not_its_value(client):
    body = {"email": "nope", "password": "hunter2"}
    response = await client.post("/auth/register", json=body)
    fields = [field["field"] for field in response.json()["error"]["fields"]]
    assert fields == ["email", "password"]
    assert "hunter2" not in response.text


async def test_health_ok(client):
    response = await client.get("/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


@pytest.mark.parametrize("name", ["database", "redis"])
async def test_health_names_what_is_down(app, client, session, monkeypatch, name):
    if name == "redis":
        monkeypatch.setattr(app.state.queue, "ping", broken)
    else:
        monkeypatch.setattr("sqlalchemy.ext.asyncio.AsyncSession.execute", broken)
    response = await client.get("/health")
    monkeypatch.undo()  # the session fixture still needs a working database to clean up
    assert response.status_code == 503
    assert response.json()["error"]["message"] == f"Unavailable: {name}"
    assert "hunter2" not in response.text
