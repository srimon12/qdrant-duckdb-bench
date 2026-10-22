"""Local dense embeddings with a content-addressed cache.

FastEmbed is the only model runtime. A rerun with the same model and text
reuses the cache, so the long step is paid once and a reviewer can rerun the
bench without downloading an embedding twice.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from hybrid_lake.profile import DENSE


def embed_texts(
    texts: list[str],
    *,
    cache_path: Path,
    model_name: str = DENSE["model"],
    threads: int = 8,
    batch_size: int = 128,
) -> tuple[np.ndarray, dict]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path = cache_path.with_suffix(".json")
    digest = _digest(texts)
    if cache_path.exists() and manifest_path.exists():
        cached = json.loads(manifest_path.read_text())
        if (
            cached.get("sha256") == digest
            and cached.get("model") == model_name
            and cached.get("count") == len(texts)
        ):
            return np.load(cache_path), {**cached, "cached": True}

    from fastembed import TextEmbedding

    started = time.perf_counter()
    model = TextEmbedding(model_name=model_name, threads=threads)
    chunks = []
    for index, vector in enumerate(model.embed(texts, batch_size=batch_size), start=1):
        chunks.append(vector)
        if index % 5000 == 0:
            print(f"  embedded {index}/{len(texts)}", flush=True)
    vectors = np.asarray(chunks, dtype=np.float32)
    seconds = time.perf_counter() - started
    if vectors.ndim != 2 or vectors.shape[0] != len(texts):
        raise RuntimeError(
            f"Embedding shape {vectors.shape} does not match {len(texts)} texts"
        )
    np.save(cache_path, vectors)
    manifest = {
        "model": model_name,
        "count": len(texts),
        "dim": int(vectors.shape[1]),
        "sha256": digest,
        "seconds": seconds,
        "threads": threads,
        "batch_size": batch_size,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return vectors, {**manifest, "cached": False}


def _digest(texts: list[str]) -> str:
    hasher = hashlib.sha256()
    for text in texts:
        encoded = text.encode("utf-8")
        hasher.update(len(encoded).to_bytes(8, "little"))
        hasher.update(encoded)
    return hasher.hexdigest()
