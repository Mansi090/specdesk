"""Answer a question from retrieved passages, with citations the model cannot invent.

The API's citations feature returns, for each claim, the index of the passage it came from and the
exact quoted text. We map the index back to our own page number, so a made-up page is impossible.
What is still possible is a wrong number inside a passage, because some scans were misread. That is
why the UI shows the page image next to the answer.
"""

import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import anthropic
import structlog
from anthropic.types.beta import BetaRequestDocumentBlockParam, BetaTextBlockParam

from specdesk.config import get_settings
from specdesk.retrieval.search import Hit

log = structlog.get_logger()

PROMPT = (Path(__file__).parent / "answer_prompt.md").read_text()
NOT_FOUND = "Not in these documents."
MAX_TOKENS = 8000
# US dollars per million tokens (input, output), checked 2026-12-25.
PRICES = {
    "claude-opus-5-6": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-haiku-5-5": (0.1, 0.5),
}

Status = Literal["answered", "not_found", "uncited", "cut_off", "refused"]


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Citation:
    source: int  # position in the list of passages, from 0
    quote: str


@dataclass(frozen=True)
class Done:
    status: Status
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    seconds: float


@lru_cache
def get_client() -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, timeout=120)


async def stream_answer(
    question: str, hits: Sequence[Hit], client: anthropic.AsyncAnthropic
) -> AsyncIterator[Text | Citation | Done]:
    settings = get_settings()
    started = time.perf_counter()
    documents: list[BetaRequestDocumentBlockParam] = [
        {
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": hit.text},
            "title": f"{hit.code}, page {hit.page}: {hit.title}"[:250],
            "citations": {"enabled": True},
        }
        for hit in hits
    ]
    asked: BetaTextBlockParam = {"type": "text", "text": question}
    cited = False
    async with client.beta.messages.stream(
        model=settings.answer_model,
        max_tokens=MAX_TOKENS,
        system=PROMPT,
        messages=[{"role": "user", "content": [*documents, asked]}],
        output_config={"effort": "medium"},
        # If a safety filter declines by mistake, another model answers within the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        async for event in stream:
            if event.type != "content_block_delta":
                continue
            if event.delta.type == "text_delta":
                yield Text(event.delta.text)
            elif event.delta.type == "citations_delta":
                citation = event.delta.citation
                if citation.type == "char_location":
                    cited = True
                    yield Citation(citation.document_index, citation.cited_text.strip())
        message = await stream.get_final_message()

    text = "".join(block.text for block in message.content if block.type == "text")
    usage = message.usage
    done = Done(
        status=_status(message.stop_reason, text, cited),
        model=message.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost_usd=cost(message.model, usage.input_tokens, usage.output_tokens),
        seconds=round(time.perf_counter() - started, 2),
    )
    log.info("answered", **vars(done))
    yield done


def _status(stop_reason: str | None, text: str, cited: bool) -> Status:
    if stop_reason == "refusal":
        return "refused"
    if stop_reason == "max_tokens":
        return "cut_off"
    if text.strip().startswith(NOT_FOUND):
        return "not_found"
    # An answer with no citation may come from the model's memory, so the UI warns about it.
    return "answered" if cited else "uncited"


def cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    if model not in PRICES:
        return None  # unknown is better than a wrong number
    per_input, per_output = PRICES[model]
    return round((input_tokens * per_input + output_tokens * per_output) / 1_000_000, 6)
