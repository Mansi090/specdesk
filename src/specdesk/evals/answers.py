"""Score the written answers on the golden set. This calls the paid API.

uv run python -m specdesk.evals.answers --limit 5   # a cheap first try
uv run python -m specdesk.evals.answers             # all questions

It checks what code can check: did the answer cite a right page, and did it say "not found" when
the documents have no answer. Whether the wording is correct still needs a person, so every answer
is saved next to the expected one.
"""

import argparse
import asyncio
import json
import sys
from typing import Any

from specdesk.api.ask import PASSAGES
from specdesk.config import get_settings
from specdesk.db import SessionLocal, engine
from specdesk.evals.run import GOLDEN, RUNS, git_sha
from specdesk.retrieval.search import search
from specdesk.services.answer import Citation, Done, Text, get_client, stream_answer

AT_ONCE = 4


def passed(expected: set[tuple[str, int]], cited: set[tuple[str, int]], status: str) -> bool:
    """No expected page means the right answer is "not in these documents"."""
    if not expected:
        return status == "not_found"
    return status == "answered" and bool(expected & cited)


async def answer(row: dict[str, Any], slots: asyncio.Semaphore) -> dict[str, Any]:
    async with slots:
        async with SessionLocal() as session:
            hits = await search(session, row["question"], k=PASSAGES, rerank=True)
        text, cited, done = "", set[tuple[str, int]](), None
        async for part in stream_answer(row["question"], hits, get_client()):
            if isinstance(part, Text):
                text += part.text
            elif isinstance(part, Citation):
                cited.add((hits[part.source].code, hits[part.source].page))
            else:
                done = part
    assert isinstance(done, Done)  # stream_answer always ends with it, or raises
    expected = {(s["code"], s["page"]) for s in row["sources"]}
    return {
        **row,
        "answer": text,
        "cited": sorted(cited),
        "status": done.status,
        "passed": passed(expected, cited, done.status),
        "cost_usd": done.cost_usd,
        "seconds": done.seconds,
    }


async def run(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    slots = asyncio.Semaphore(AT_ONCE)
    results = await asyncio.gather(*(answer(row, slots) for row in rows))
    await engine.dispose()
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if not get_settings().anthropic_api_key:
        sys.exit("Set SPECDESK_ANTHROPIC_API_KEY in .env first.")
    rows = [json.loads(line) for line in GOLDEN.read_text().splitlines() if line.strip()]
    results = asyncio.run(run(rows[: args.limit]))
    for name, group in {
        "Cited a right page": [r for r in results if r["sources"]],
        "Said not found when there is no answer": [r for r in results if not r["sources"]],
    }.items():
        print(f"{name}: {sum(r['passed'] for r in group)} of {len(group)}")
    print("Failed:", ", ".join(str(r["id"]) for r in results if not r["passed"]) or "none")
    print(f"Cost: ${sum(r['cost_usd'] or 0 for r in results):.2f}")
    RUNS.mkdir(parents=True, exist_ok=True)
    path = RUNS / f"{git_sha()}-answers.json"
    path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    print(f"Saved {path}. Read the answers before trusting these numbers.")


if __name__ == "__main__":
    main()
