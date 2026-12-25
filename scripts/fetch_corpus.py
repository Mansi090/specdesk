"""Download the PDF corpus listed in corpus/manifest.json into data/pdfs/.

The standards are not ours to redistribute, so the repo holds only links and checksums.
Files that are already present with the right sha256 are skipped. A file is moved into
place only after its checksum matches, so data/pdfs/ never holds a partial or altered PDF.

Usage: uv run python scripts/fetch_corpus.py
Exit code: 0 when every file is correct, 1 when any file failed or the manifest is bad.
"""

import hashlib
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "corpus" / "manifest.json"
PDF_DIR = ROOT / "data" / "pdfs"
USER_AGENT = "corpus-fetcher/1.0"
TIMEOUT_SECONDS = 60
ATTEMPTS = 3
MAX_BYTES = 50 * 1024 * 1024
CHUNK = 1 << 16


class FetchError(Exception):
    """A file could not be downloaded or did not match the manifest."""


def sha256_of(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load_manifest(path: Path) -> list[dict]:
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FetchError(f"cannot read {path}: {exc}") from exc
    if not isinstance(entries, list) or not entries:
        raise FetchError(f"{path} must be a non-empty JSON list")

    seen: set[str] = set()
    for i, entry in enumerate(entries):
        name, url, sha = (str(entry.get(k, "")) for k in ("filename", "url", "sha256"))
        # A plain name only, so a manifest entry can never write outside data/pdfs/.
        if not re.fullmatch(r"[\w-][\w.-]*\.pdf", name) or name in seen:
            raise FetchError(f"entry {i}: bad or duplicate filename {name!r}")
        if not url.startswith("https://"):
            raise FetchError(f"entry {i} ({name}): url must be https")
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise FetchError(f"entry {i} ({name}): sha256 must be 64 lowercase hex digits")
        seen.add(name)
    return entries


def download(url: str, dest: Path) -> str:
    """Stream url to dest and return its sha256."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    size = 0
    with (
        urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response,
        dest.open("wb") as out,
    ):
        while chunk := response.read(CHUNK):
            size += len(chunk)
            if size > MAX_BYTES:
                raise FetchError(f"larger than the {MAX_BYTES}-byte limit")
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


def fetch(entry: dict, pdf_dir: Path) -> str:
    """Make sure one manifest entry is on disk and correct. Returns what happened."""
    target = pdf_dir / entry["filename"]
    if target.exists() and sha256_of(target) == entry["sha256"]:
        return "already correct"

    partial = target.with_name(target.name + ".part")
    try:
        for attempt in range(1, ATTEMPTS + 1):
            try:
                actual = download(entry["url"], partial)
                break
            except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
                permanent = isinstance(exc, urllib.error.HTTPError) and exc.code in (403, 404, 410)
                if permanent or attempt == ATTEMPTS:
                    raise FetchError(f"download failed: {exc}") from exc
                time.sleep(2 * attempt)
        if actual != entry["sha256"]:
            raise FetchError(f"checksum mismatch: expected {entry['sha256']}, got {actual}")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return "downloaded"


def main() -> int:
    try:
        entries = load_manifest(MANIFEST)
    except FetchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    PDF_DIR.mkdir(parents=True, exist_ok=True)
    failed = 0
    for entry in entries:
        try:
            print(f"{entry['filename']}: {fetch(entry, PDF_DIR)}", flush=True)
        except FetchError as exc:
            failed += 1
            print(f"{entry['filename']}: FAILED, {exc}", file=sys.stderr, flush=True)
    print(f"{len(entries) - failed} of {len(entries)} files correct in {PDF_DIR}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
