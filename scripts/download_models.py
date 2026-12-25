"""Download the two search models into FASTEMBED_CACHE_PATH, so the first visitor does not wait."""

from specdesk.retrieval.embeddings import _embedder, _reranker

_embedder()
_reranker()
print("Models are ready.")
