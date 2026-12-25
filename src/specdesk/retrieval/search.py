from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from sqlalchemy import ColumnElement, Select, Text, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.models import Chunk, Document
from specdesk.retrieval.chunking import Strategy
from specdesk.retrieval.embeddings import embed_query, rerank_scores

Mode = Literal["keyword", "dense", "hybrid"]
Row = tuple[int, int, str, str, int, str | None, str, float]
CANDIDATES = 50  # how many each search contributes before fusing or reranking
RRF_K = 60  # the constant from the original RRF paper


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    document_id: int
    code: str
    title: str
    page: int
    clause: str | None
    text: str
    score: float


def rrf(rankings: Sequence[Sequence[int]], *, k: int = RRF_K) -> dict[int, float]:
    """Reciprocal Rank Fusion: add 1 / (k + rank) for each list an item appears in.

    Keyword and vector scores are on different scales, so only their ranks are comparable.
    """
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return scores


async def search(
    session: AsyncSession,
    query: str,
    *,
    mode: Mode = "hybrid",
    strategy: Strategy = "clause",
    k: int = 10,
    rerank: bool = False,
    document_id: int | None = None,
) -> list[Hit]:
    if not query.strip():
        return []
    limit = max(k, CANDIDATES)
    if mode == "keyword":
        hits = await _keyword(session, query, strategy, limit, document_id)
    elif mode == "dense":
        hits = await _dense(session, query, strategy, limit, document_id)
    else:
        # One session cannot run two queries at once, so these are sequential.
        keyword = await _keyword(session, query, strategy, limit, document_id)
        dense = await _dense(session, query, strategy, limit, document_id)
        by_id = {hit.chunk_id: hit for hit in [*keyword, *dense]}
        fused = rrf([[h.chunk_id for h in keyword], [h.chunk_id for h in dense]])
        order = sorted(fused, key=lambda i: (-fused[i], i))
        hits = [replace(by_id[i], score=fused[i]) for i in order[:limit]]

    if rerank and hits:
        scores = await rerank_scores(query, [f"{h.code} {h.title}\n{h.text}" for h in hits])
        hits = [replace(h, score=s) for h, s in zip(hits, scores, strict=True)]
        hits.sort(key=lambda h: (-h.score, h.chunk_id))
    return hits[:k]


async def _keyword(
    session: AsyncSession, query: str, strategy: Strategy, n: int, document_id: int | None
) -> list[Hit]:
    # plainto_tsquery needs every word to match, which a natural question almost never does.
    # Turning & into | matches any word and lets ts_rank_cd order the results.
    any_word = func.replace(func.plainto_tsquery("english", query).cast(Text), "&", "|")
    tsquery = func.to_tsquery("english", any_word)
    score = func.ts_rank_cd(Chunk.search, tsquery, 1)
    statement = (
        _base(score, strategy, document_id)
        .where(Chunk.search.op("@@")(tsquery))
        .order_by(score.desc(), Chunk.id)
        .limit(n)
    )
    return await _hits(session, statement)


async def _dense(
    session: AsyncSession, query: str, strategy: Strategy, n: int, document_id: int | None
) -> list[Hit]:
    # HNSW filters after its scan and returns 40 rows by default, so ask for more and let it
    # continue scanning until enough rows pass the strategy filter.
    await session.execute(select(func.set_config("hnsw.ef_search", str(2 * n), True)))
    await session.execute(select(func.set_config("hnsw.iterative_scan", "strict_order", True)))
    distance = Chunk.embedding.cosine_distance(await embed_query(query))
    statement = _base(1 - distance, strategy, document_id).order_by(distance).limit(n)
    return await _hits(session, statement)


def _base(score: ColumnElement[float], strategy: Strategy, document_id: int | None) -> Select[*Row]:
    statement = (
        select(
            Chunk.id,
            Chunk.document_id,
            Document.code,
            Document.title,
            Chunk.page_number,
            Chunk.clause,
            Chunk.text,
            score,
        )
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.strategy == strategy)
    )
    if document_id is not None:
        statement = statement.where(Chunk.document_id == document_id)
    return statement


async def _hits(session: AsyncSession, statement: Select[*Row]) -> list[Hit]:
    return [Hit(*row._tuple()) for row in (await session.execute(statement)).all()]
