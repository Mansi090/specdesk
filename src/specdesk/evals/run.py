"""Score every retrieval setup on the golden set.

uv run python -m specdesk.evals.run
uv run python -m specdesk.evals.run --min-recall 0.8   # fail if the best setup is worse
"""

import argparse
import asyncio
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean

from specdesk.db import SessionLocal, engine
from specdesk.evals.metrics import Source, hit_at_k, percentile, recall_at_k, reciprocal_rank
from specdesk.retrieval.chunking import STRATEGIES, Strategy
from specdesk.retrieval.search import Mode, search

GOLDEN = Path("evals/golden.jsonl")
RUNS = Path("evals/runs")
K = 10
DEPTH = 40  # chunks to fetch, so that ten different pages survive removing duplicates


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    kind: str
    sources: set[Source]


@dataclass(frozen=True)
class Result:
    setup: str
    recall_at_10: float
    hit_at_5: float
    mrr: float
    p50_ms: float
    p95_ms: float
    recall_by_kind: dict[str, float]
    missed: list[str]


def load_questions(path: Path) -> list[Question]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [
        Question(
            id=str(r["id"]),
            text=r["question"],
            kind=r["kind"],
            sources={(s["code"], s["page"]) for s in r["sources"]},
        )
        for r in rows
    ]


async def score(questions: list[Question], mode: Mode, strategy: Strategy, rerank: bool) -> Result:
    recalls: dict[str, float] = {}
    hits, ranks, times = [], [], []
    async with SessionLocal() as session:
        await search(session, "warm up", mode=mode, strategy=strategy, rerank=rerank)
        for q in questions:
            started = time.perf_counter()
            found = await search(
                session, q.text, mode=mode, strategy=strategy, k=DEPTH, rerank=rerank
            )
            times.append((time.perf_counter() - started) * 1000)
            pages = [(h.code, h.page) for h in found]
            # A "multi" question needs all its pages. For the others each listed page is a
            # complete answer, so finding any one of them is full marks.
            measure = recall_at_k if q.kind == "multi" else hit_at_k
            recalls[q.id] = measure(pages, q.sources, K)
            hits.append(hit_at_k(pages, q.sources, 5))
            ranks.append(reciprocal_rank(pages, q.sources))
    kinds = sorted({q.kind for q in questions})
    return Result(
        setup=f"{mode}{' + rerank' if rerank else ''} / {strategy}",
        recall_at_10=mean(recalls.values()),
        hit_at_5=mean(hits),
        mrr=mean(ranks),
        p50_ms=percentile(times, 50),
        p95_ms=percentile(times, 95),
        recall_by_kind={
            kind: mean(recalls[q.id] for q in questions if q.kind == kind) for kind in kinds
        },
        missed=[q.id for q in questions if recalls[q.id] == 0],
    )


def table(results: list[Result]) -> str:
    lines = [
        "| Setup (search / chunking) | Recall@10 | Hit@5 | MRR | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.setup} | {r.recall_at_10:.2f} | {r.hit_at_5:.2f} | {r.mrr:.2f} "
        f"| {r.p50_ms:.0f} | {r.p95_ms:.0f} |"
        for r in results
    ]
    return "\n".join(lines)


def git_sha() -> str:
    done = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "uncommitted"


async def run() -> list[Result]:
    # Unanswerable questions test the answer step, not retrieval: they have no right page.
    questions = [q for q in load_questions(GOLDEN) if q.sources]
    modes: list[tuple[Mode, bool]] = [
        ("keyword", False),
        ("dense", False),
        ("dense", True),
        ("hybrid", False),
        ("hybrid", True),
    ]
    results = []
    for strategy in STRATEGIES:
        for mode, rerank in modes:
            results.append(await score(questions, mode, strategy, rerank))
            print(f"done: {results[-1].setup}", file=sys.stderr)
    await engine.dispose()
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-recall", type=float, default=0.0)
    args = parser.parse_args()
    results = asyncio.run(run())
    print(table(results))
    RUNS.mkdir(parents=True, exist_ok=True)
    path = RUNS / f"{git_sha()}.json"
    path.write_text(json.dumps([asdict(r) for r in results], indent=2) + "\n")
    print(f"\nSaved {path}")
    best = max(r.recall_at_10 for r in results)
    if best < args.min_recall:
        sys.exit(f"recall@10 is {best:.2f}, below the required {args.min_recall:.2f}")


if __name__ == "__main__":
    main()
