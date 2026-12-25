import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest
from fake_claude import HITS

from specdesk.api import ask
from specdesk.config import get_settings
from specdesk.retrieval.search import Hit


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[dict[str, Any]]]:
    """`sent = claude(body)` makes the API answer with `body` and records each request."""

    def _claude(body: str, status: int = 200) -> list[dict[str, Any]]:
        sent: list[dict[str, Any]] = []

        def handler(request: httpx2.Request) -> httpx2.Response:
            sent.append(json.loads(request.content))
            kind = "text/event-stream" if status == 200 else "application/json"
            return httpx2.Response(status, text=body, headers={"content-type": kind})

        fake = anthropic.AsyncAnthropic(
            api_key="test",
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
        )

        async def fake_search(*args: object, **kwargs: object) -> list[Hit]:
            return HITS

        monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
        monkeypatch.setattr(ask, "get_client", lambda: fake)
        monkeypatch.setattr(ask, "search", fake_search)
        return sent

    return _claude
