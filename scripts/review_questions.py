"""Check the test questions against the scanned pages, one at a time, in the browser.

    uv run python scripts/review_questions.py      # opens http://127.0.0.1:8010

Needs only the PDFs from fetch_corpus.py, no Docker. Each verdict is saved at once in
evals/reviews.json, so you can stop at any time and continue later.
"""

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "evals" / "golden.jsonl"
REVIEWS = ROOT / "evals" / "reviews.json"
PAGE = Path(__file__).with_name("review_questions.html")
PDFS = ROOT / "data" / "pdfs"
PORT = 8010
VERDICTS = ("correct", "wrong", "unsure")


def load_questions() -> list[dict[str, Any]]:
    return [json.loads(line) for line in GOLDEN.read_text().splitlines() if line.strip()]


def load_reviews() -> dict[str, dict[str, str]]:
    reviews: dict[str, dict[str, str]] = json.loads(REVIEWS.read_text()) if REVIEWS.exists() else {}
    return reviews


def save_review(question_id: str, verdict: str, note: str) -> None:
    question = next((q for q in load_questions() if q["id"] == question_id), None)
    if question is None or verdict not in VERDICTS:
        raise ValueError("Unknown question or verdict.")
    reviews = load_reviews()
    # The answer that was judged is stored too, so a later edit of the question shows up as
    # not reviewed instead of silently keeping the old verdict.
    reviews[question_id] = {
        "verdict": verdict,
        "note": note.strip()[:1000],
        "judged": fingerprint(question),
    }
    temporary = REVIEWS.with_suffix(".tmp")
    temporary.write_text(json.dumps(reviews, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    temporary.replace(REVIEWS)  # in one step, so a crash cannot leave half a file


def fingerprint(question: dict[str, Any]) -> str:
    pages = ", ".join(f"{s['code']} p{s['page']}" for s in question["sources"])
    return f"{question['question']} | {question['expected_answer']} | {pages}"


def state() -> list[dict[str, Any]]:
    reviews = load_reviews()
    rows = []
    for question in load_questions():
        review = reviews.get(question["id"])
        current = review if review and review["judged"] == fingerprint(question) else None
        rows.append({**question, "review": current})
    return rows


def page_image(code: str, page: int) -> bytes:
    manifest = json.loads((ROOT / "corpus" / "manifest.json").read_text())
    filename = next(m["filename"] for m in manifest if m["code"] == code)
    with pymupdf.open(PDFS / filename) as pdf:
        if not 1 <= page <= pdf.page_count:
            raise ValueError("No such page.")
        return bytes(pdf[page - 1].get_pixmap(dpi=130).tobytes("png"))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = urlparse(self.path)
        if not self._is_local():
            return self._send(403, b"Forbidden.", "text/plain")
        if url.path == "/":
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/questions":
            self._send(200, json.dumps(state()).encode(), "application/json")
        elif url.path == "/page":
            query = parse_qs(url.query)
            try:
                image = page_image(query["code"][0], int(query["page"][0]))
            except (KeyError, StopIteration, ValueError, pymupdf.FileNotFoundError):
                self._send(404, b"Page not found. Run scripts/fetch_corpus.py first.", "text/plain")
            else:
                self._send(200, image, "image/png")
        else:
            self._send(404, b"Not found.", "text/plain")

    def do_POST(self) -> None:
        # Another website can post plain text here from your browser, but not JSON.
        if not self._is_local() or self.headers.get("Content-Type") != "application/json":
            return self._send(403, b"Forbidden.", "text/plain")
        try:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            save_review(body["id"], body["verdict"], body.get("note", ""))
        except (KeyError, TypeError, ValueError):
            self._send(400, b"The review could not be saved.", "text/plain")
        else:
            self._send(204, b"", "text/plain")

    def _is_local(self) -> bool:
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


if __name__ == "__main__":
    # One request at a time, because pymupdf must not run in two threads at once.
    server = HTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Open http://127.0.0.1:{PORT}. Press Ctrl+C to stop; everything is already saved.")
    threading.Timer(0.5, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
