"""Exact kNN baseline for the dense arms.

The HNSW arms return approximate neighbours. This module computes the exact
cosine top-k over the same vectors and reports overlap, so the report can say
how much of the dense result is graph approximation rather than relevance.
"""

from __future__ import annotations

import numpy as np


def normalize(vectors: np.ndarray) -> np.ndarray:
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    return matrix / norms


def exact_top_k(
    doc_vectors: np.ndarray,
    doc_ids: list[str],
    vector: np.ndarray,
    k: int = 10,
) -> list[str]:
    matrix = normalize(doc_vectors)
    query = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(query)) or 1.0
    scores = matrix @ (query / norm)
    index = np.argsort(-scores, kind="stable")[:k]
    return [doc_ids[int(position)] for position in index]


def sample_query_ids(query_ids: list[str], limit: int) -> list[str]:
    ordered = sorted(query_ids)
    if limit <= 0 or len(ordered) <= limit:
        return ordered
    step = len(ordered) / limit
    return [ordered[int(index * step)] for index in range(limit)]


def dense_recall(
    doc_vectors: np.ndarray,
    doc_ids: list[str],
    query_vectors: dict[str, np.ndarray],
    rankings: list[dict],
    *,
    arms: tuple[str, ...] = ("qdrant_dense", "duckdb_vss"),
    query_ids: list[str] | None = None,
    k: int = 10,
    sample: int = 100,
) -> dict:
    available = {
        row["query_id"]
        for row in rankings
        if row["arm"] == arms[0] and row["split"] == "test"
    }
    selected = sample_query_ids(
        [query_id for query_id in (query_ids or available) if query_id in available],
        sample,
    )
    if not selected:
        return {"k": k, "queries": 0, "arms": {}, "note": "No dense rows to score."}

    ranked: dict[tuple[str, str], list[tuple[int, str]]] = {}
    for row in rankings:
        if row["split"] != "test" or row["arm"] not in arms:
            continue
        ranked.setdefault((row["arm"], row["query_id"]), []).append(
            (int(row["rank"]), row["doc_id"])
        )
    ordered = {
        key: [doc_id for _rank, doc_id in sorted(found)]
        for key, found in ranked.items()
    }

    hits: dict[str, list[float]] = {arm: [] for arm in arms}
    for query_id in selected:
        exact = exact_top_k(doc_vectors, doc_ids, query_vectors[query_id], k)
        exact_set = set(exact)
        for arm in arms:
            found = ordered.get((arm, query_id), [])[:k]
            hits[arm].append(len(exact_set & set(found)) / len(exact_set))

    return {
        "k": k,
        "queries": len(selected),
        "sample": sample,
        "exact": "cosine top-k over the same MiniLM vectors in DuckDB",
        "arms": {
            arm: {
                "recall_at_k": sum(values) / len(values) if values else None,
                "n": len(values),
            }
            for arm, values in hits.items()
        },
        "note": (
            "This is graph recall against exact cosine neighbours, not relevance. "
            "It says how much of the dense top-10 is approximation."
        ),
    }
