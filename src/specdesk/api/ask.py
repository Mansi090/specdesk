import json
from collections.abc import AsyncIterator
from dataclasses import asdict
from datetime import UTC, datetime

import anthropic
import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sse_starlette import EventSourceResponse, ServerSentEvent

from specdesk.api.deps import CurrentUser, QueueDep, SessionDep
from specdesk.api.search import HitOut
from specdesk.config import get_settings
from specdesk.retrieval.search import search
from specdesk.services.answer import Citation, Text, get_client, stream_answer

router = APIRouter(tags=["ask"])
log = structlog.get_logger()

PASSAGES = 8


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@router.get("/ask/status")
async def ask_status() -> dict[str, bool]:
    """Lets the page offer search alone when no API key is configured."""
    return {"enabled": bool(get_settings().anthropic_api_key)}


@router.post("/ask")
async def ask(
    body: Question, user: CurrentUser, session: SessionDep, redis: QueueDep
) -> EventSourceResponse:
    """Streams `sources`, then `text` and `citation` as they arrive, then `done` or `error`."""
    settings = get_settings()
    if not settings.anthropic_api_key:
        raise HTTPException(503, "Answers are not set up. Search still works.")
    # Answers cost money and anyone can register, so the limit is for the whole site.
    key = f"asked:{datetime.now(UTC):%Y-%m-%d}"
    asked = await redis.incr(key)
    await redis.expire(key, 2 * 24 * 3600)
    if asked > settings.answers_per_day:
        raise HTTPException(429, "Today's limit for answers is used up. Search still works.")

    # Reranking is slow but found the right page most often in evals/runs/d18e5d5.json.
    hits = await search(session, body.question, k=PASSAGES, rerank=True)
    # An answer takes seconds; without this the connection would be held until it ends.
    await session.close()

    async def events() -> AsyncIterator[ServerSentEvent]:
        yield _event("sources", [HitOut.model_validate(h).model_dump() for h in hits])
        try:
            async for part in stream_answer(body.question, hits, get_client()):
                if isinstance(part, Text):
                    yield _event("text", part.text)
                elif isinstance(part, Citation):
                    yield _event("citation", asdict(part))
                else:
                    yield _event("done", asdict(part))
        except anthropic.APIError:
            # The response has already started, so the status code can no longer change.
            log.exception("answer_failed")
            yield _event("error", "The answer could not be finished. Please try again.")

    return EventSourceResponse(events())


def _event(name: str, data: object) -> ServerSentEvent:
    return ServerSentEvent(event=name, data=json.dumps(data))
