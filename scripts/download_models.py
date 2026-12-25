"""Download the two search models into FASTEMBED_CACHE_PATH, so the first visitor does not wait.

The download cache keeps every file more than once and links the copies. A host that copies links
as whole files would store each model three times, so this keeps one real copy.
"""

import os
import shutil
from pathlib import Path

from specdesk.retrieval.embeddings import _embedder, _reranker

cache = Path(os.environ["FASTEMBED_CACHE_PATH"])
_embedder()
_reranker()
for file in cache.glob("models--*/snapshots/**/*"):
    if file.is_symlink():
        real = file.resolve()
        file.unlink()
        shutil.copyfile(real, file)
for blobs in [cache / "blobs", *cache.glob("models--*/blobs")]:
    shutil.rmtree(blobs, ignore_errors=True)
size = sum(file.stat().st_size for file in cache.rglob("*") if file.is_file())
print(f"Models are ready: {size / 1e6:.0f} MB")
