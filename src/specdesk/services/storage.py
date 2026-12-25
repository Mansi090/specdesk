"""Where an uploaded PDF waits between the API and the worker.

Files on disk, not bytes in Redis: a queue of 40 MB PDFs would sit in memory, and Redis would
lose them on restart. The cost is that the API and the worker must share this directory.
Files are named by job id, not by hash, so each job can delete its own file safely.
"""

import hashlib
import shutil
from pathlib import Path
from typing import BinaryIO

UPLOAD_DIR = Path("data/uploads")
LIBRARY_DIR = Path("data/library")  # PDFs of finished documents, to show pages as images


def upload_path(job_id: str) -> Path:
    return UPLOAD_DIR / f"{job_id}.pdf"


def sha256_of(source: BinaryIO) -> str:
    source.seek(0)
    digest = hashlib.sha256()
    while piece := source.read(1024 * 1024):
        digest.update(piece)
    return digest.hexdigest()


def save_upload(job_id: str, source: BinaryIO) -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    source.seek(0)
    with upload_path(job_id).open("wb") as target:
        shutil.copyfileobj(source, target)  # copies in pieces, never the whole file in memory


def library_path(sha256: str) -> Path:
    return LIBRARY_DIR / f"{sha256}.pdf"


def keep_pdf(sha256: str, data: bytes) -> None:
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    library_path(sha256).write_bytes(data)


def delete_upload(job_id: str) -> None:
    upload_path(job_id).unlink(missing_ok=True)
