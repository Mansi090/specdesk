"""Local models. They run on the CPU, so text never leaves the machine and costs nothing."""

import asyncio
from collections.abc import Sequence
from functools import lru_cache

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from specdesk.config import get_settings

THREADS = 2  # leave the rest of the machine usable


@lru_cache
def _embedder() -> TextEmbedding:
    return TextEmbedding(get_settings().embedding_model, threads=THREADS)


@lru_cache
def _reranker() -> TextCrossEncoder:
    return TextCrossEncoder(get_settings().reranker_model, threads=THREADS)


async def embed_passages(texts: Sequence[str]) -> list[list[float]]:
    def run() -> list[list[float]]:
        return [v.tolist() for v in _embedder().passage_embed(list(texts), batch_size=16)]

    # CPU work would freeze every other request if it ran on the event loop.
    return await asyncio.to_thread(run)


async def embed_query(text: str) -> list[float]:
    def run() -> list[float]:
        vector: list[float] = next(iter(_embedder().query_embed(text))).tolist()
        return vector

    return await asyncio.to_thread(run)


async def rerank_scores(query: str, texts: Sequence[str]) -> list[float]:
    def run() -> list[float]:
        return [float(s) for s in _reranker().rerank(query, list(texts), batch_size=8)]

    return await asyncio.to_thread(run)
