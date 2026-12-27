# SpecDesk

Ask a question about a materials standard and get the value, a citation, and the scanned page it
came from next to it. If the documents do not contain the answer, it says so.

The library is 15 Indian Standards for iron and steel castings and their tests: 260 scanned pages
whose existing text layer is often wrong. [docs/data-mess.md](docs/data-mess.md) lists real
examples, such as a yield stress of 370 MPa that reads as 310.

## How it works

    PDF -> upload API -> background job -> pages (OCR if empty) -> chunks -> embeddings -> Postgres
    question -> keyword + meaning search -> merge -> rerank -> Claude -> answer with citations

- **Search:** Postgres full-text search and pgvector, merged by rank, then a small reranker model
  that reads the question and each passage together. All of it runs locally and costs nothing.
- **Citations:** they come from the Claude API's citations feature, which points at the passage it
  quoted. The page number is looked up from that passage, so the model cannot invent one.
- **Answers that need care are labelled:** not found, no citation, cut off, or declined.
- **History and ratings:** each user can reopen past answers and mark them helpful or wrong. Answers
  marked wrong are the best source of new test questions.
- **Claude connector:** `src/specdesk/mcp_server.py` gives Claude the same search as tools.

## Results

Retrieval on 43 questions that have an answer in the library ([raw run](evals/runs/f46eed9.json)):

| Search / chunking | Recall@10 | Hit@5 | MRR |
|---|---|---|---|
| keyword / fixed | 0.47 | 0.28 | 0.18 |
| dense / fixed | 0.83 | 0.74 | 0.55 |
| dense + rerank / fixed | 0.91 | 0.91 | 0.73 |
| hybrid / fixed | 0.78 | 0.63 | 0.43 |
| hybrid + rerank / fixed | 0.91 | 0.91 | 0.72 |
| keyword / clause | 0.49 | 0.30 | 0.19 |
| dense / clause | 0.79 | 0.77 | 0.52 |
| dense + rerank / clause | 0.93 | 0.91 | 0.71 |
| hybrid / clause | 0.81 | 0.72 | 0.38 |
| **hybrid + rerank / clause** | **0.94** | **0.93** | **0.75** |

What these numbers do and do not show:

- Reranking is the clear gain. It adds about 2 seconds on an 8 GB laptop, so answers use it and
  plain search does not.
- Keyword search adds almost nothing: 0.94 with it and 0.93 without, once results are reranked. It
  is weak here because the scanned text is damaged and the questions are full sentences.
- One question is worth 0.02, so 0.94 against 0.93 or 0.91 proves nothing. Hybrid with clause chunks
  is the default, but dense search with fixed chunks would be a fair simplification.
- The questions and expected answers were drafted by an AI and still need a review by a person:
  `uv run python scripts/review_questions.py` shows each one next to its page.
- The setup was chosen on the same questions it is scored on, so expect new questions to do worse.
- Written answers have not been scored yet. `specdesk.evals.answers` does it and needs an API key.

## Run it

Needs [uv](https://docs.astral.sh/uv/), Docker and `tesseract`.

    uv run python scripts/fetch_corpus.py                 # once: downloads the PDFs
    scripts/start.sh                               # http://localhost:8000
    uv run python -m specdesk.evals.load           # once, in a second terminal, a few minutes

Search works without an API key. For written answers, put `SPECDESK_ANTHROPIC_API_KEY=...` in
`.env` and restart. The default model is Claude Opus 5.6; `SPECDESK_ANSWER_MODEL` changes it and
`SPECDESK_ANSWERS_PER_DAY` (100) limits the spending.

Use it from Claude Code, with no API key:

    claude mcp add specdesk -- "$PWD/scripts/connector.sh"

Run everything in Docker instead, with `SPECDESK_JWT_SECRET` in `.env`:

    docker compose --profile app up --build --wait

## Hosting

A live copy runs at https://specdesk-alpha.vercel.app on free plans: Vercel for the app, Neon for
Postgres. It is invite only (`SPECDESK_SIGNUP_CODE`), because the standards should not be
republished to everyone. It offers search and page images, without written answers.

`vercel.json`, `index.py` and `scripts/download_models.py` set it up. There is no worker, so uploads
are off (`SPECDESK_UPLOADS_ENABLED=false`). Load the library from your own machine, with
`SPECDESK_DATABASE_URL` set to the hosted database. A reranked search takes about 5 seconds there.

## Checks

    uv run ruff check && uv run mypy && uv run pytest
    uv run python -m specdesk.evals.run --min-recall 0.9

## Known limits

- OCR runs only on pages without text, so wrong characters in an existing text layer stay wrong.
  This is why the page image is always shown next to the answer.
- Every logged-in user sees every document.
- The daily answer limit is shared by all users, and login attempts are limited by network address.

The PDFs are downloaded by script and not included, because the standards are not ours to
redistribute.
