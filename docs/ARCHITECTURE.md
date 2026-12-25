# SpecDesk: shared contract

Upload a materials standard (PDF), search it, and ask questions answered with `[document, page]`
citations, or an honest "not in these documents".

    PDF -> upload API -> arq job -> pages -> chunks (fixed | clause) -> embeddings
    question -> keyword + dense -> RRF -> reranker -> answer with citations

## Fixed decisions
- Python 3.12, uv, FastAPI, SQLAlchemy 2 async, Postgres 17 + pgvector, Redis + arq.
- Embeddings and reranking run locally with `fastembed` (CPU, no key, no cost).
- The LLM is behind one interface. No key means `/ask` answers 503, never a made-up answer.
- Page numbers are 1-based PDF positions everywhere, including the golden set.
- PDFs are downloaded by script and never committed: the standards are not ours to redistribute.
- No employer data, names or documents anywhere in this repo.

## Interfaces between the parts
- `corpus/manifest.json`: `[{"code","title","filename","url","sha256","pages","needs_ocr"}]`
- PDFs live in `data/pdfs/<filename>` (git-ignored).
- `evals/golden.jsonl`: `{"id","question","expected_answer","sources":[{"code","page"}],"kind"}`
  with kind in `fact|table|multi|typo|unanswerable`; unanswerable rows have `sources: []`.
  For `multi`, all sources are needed. For the other kinds, each source answers on its own.
- `specdesk.services.ingest.ingest_pdf(session, data: bytes, code, title, on_page=None) -> Document`
  extracts pages (OCR fallback), is idempotent on sha256, and does not commit. `on_page` is an
  async function that receives the 1-based page number.
- `specdesk.retrieval.index.index_document(session, document_id) -> int` builds both chunk sets
  with embeddings, replacing old ones, and does not commit.
- `specdesk.retrieval.search.search(session, query, *, mode="hybrid", strategy="clause", k=10,
  rerank=False) -> list[Hit]`; mode is `keyword|dense|hybrid`;
  `Hit(chunk_id, document_id, code, title, page, clause, text, score)`.
