import json
from collections.abc import AsyncIterator
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

import anthropic
import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sse_starlette import EventSourceResponse, ServerSentEvent

from specdesk.api.deps import CurrentUser, QueueDep, SessionDep
from specdesk.api.search import HitOut
from specdesk.config import get_settings
from specdesk.db import SessionLocal
from specdesk.models import Answer
from specdesk.retrieval.search import search
from specdesk.services.answer import Citation, Text, get_client, stream_answer

router = APIRouter(tags=["ask"])
log = structlog.get_logger()

PASSAGES = 8


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    document_id: int | None = None  # search inside one standard only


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

    # Reranking is slow but found the right page most often in evals/runs/f46eed9.json.
    hits = await search(
        session, body.question, k=PASSAGES, rerank=True, document_id=body.document_id
    )
    sources = [HitOut.model_validate(h).model_dump() for h in hits]
    user_id = user.id  # `user` cannot be read after its session is closed
    # An answer takes seconds; without this the connection would be held until it ends.
    await session.close()

    async def events() -> AsyncIterator[ServerSentEvent]:
        yield _event("sources", sources)
        parts: list[dict[str, Any]] = []
        try:
            async for part in stream_answer(body.question, hits, get_client()):
                if isinstance(part, Text):
                    parts.append(asdict(part))
                    yield _event("text", part.text)
                elif isinstance(part, Citation):
                    parts.append(asdict(part))
                    yield _event("citation", asdict(part))
                else:
                    answer = Answer(
                        user_id=user_id,
                        question=body.question,
                        sources=sources,
                        parts=parts,
                        status=part.status,
                        model=part.model,
                        cost_usd=part.cost_usd,
                        seconds=part.seconds,
                    )
                    yield _event("done", {**asdict(part), "id": await _save(answer)})
        except anthropic.APIError:
            # The response has already started, so the status code can no longer change.
            log.exception("answer_failed")
            yield _event("error", "The answer could not be finished. Please try again.")

    return EventSourceResponse(events())


async def _save(answer: Answer) -> int | None:
    """The reader already has the answer, so a failed save must not turn it into an error."""
    try:
        async with SessionLocal() as session:
            session.add(answer)
            await session.commit()
            return answer.id
    except SQLAlchemyError:
        log.exception("answer_not_saved")
        return None


def _event(name: str, data: object) -> ServerSentEvent:
    return ServerSentEvent(event=name, data=json.dumps(data))
