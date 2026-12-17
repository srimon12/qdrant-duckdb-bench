"""Filtered dense + text hybrid arm on FiQA with the same judge.

The filter is a deterministic keyword taxonomy field (category = general),
not a customer workload. It changes the candidate corpus, so recall is judged
against the full FiQA qrels and excludes filtered-out positives by definition.
"""

from __future__ import annotations

import time

import numpy as np

from hybrid_lake.profile import COLLECTIONS, DENSE, FUSION, TEXT_PROFILES
from hybrid_lake.qdrant_arm import QdrantStore


FILTER_FIELD = "category"
FILTER_VALUE = "general"


def _category(text: str) -> str:
    from hybrid_lake.tenants import _tenant

    return _tenant(text)


def run(
    store: QdrantStore,
    docs: list[dict],
    doc_vectors: np.ndarray,
    pairs: list[tuple[str, str]],
    query_vector: dict,
    *,
    qrels: list[dict],
    test_query_ids: set[str] | None = None,
    limit: int = 10,
    prefetch: int = FUSION["prefetch_limit"],
    fusion_query: dict | None = None,
) -> tuple[dict, list[dict], dict, dict[str, dict], dict]:
    collection = COLLECTIONS["fiqa_filtered"]
    fusion_query = fusion_query or {"rrf": {"k": 5, "weights": [2, 1]}}
    filter_body = {"must": [{"key": FILTER_FIELD, "match": {"value": FILTER_VALUE}}]}
    categories = {row["doc_id"]: _category(row["text"]) for row in docs}
    filtered_ids = {doc_id for doc_id, value in categories.items() if value == FILTER_VALUE}
    positive_qrels = [row for row in qrels if row["grade"] > 0]
    positive_in_filter = sum(1 for row in positive_qrels if row["doc_id"] in filtered_ids)
    test_qrels = (
        [row for row in positive_qrels if row["query_id"] in test_query_ids]
        if test_query_ids is not None
        else []
    )
    test_in_filter = sum(1 for row in test_qrels if row["doc_id"] in filtered_ids)

    started = time.perf_counter()
    create_seconds = store.create_collection(
        collection,
        dense_dim=DENSE["dim"],
        hnsw_m=DENSE["hnsw_m"],
        hnsw_ef_construct=DENSE["hnsw_ef_construct"],
        default_segment_number=1,
        indexing_threshold=100,
    )
    index_started = time.perf_counter()
    store.create_text_index(collection, TEXT_PROFILES["aligned"]["qdrant"])
    store.create_keyword_index(collection, FILTER_FIELD)
    index_seconds = time.perf_counter() - index_started

    upsert_started = time.perf_counter()
    chunk: list[dict] = []
    for index, doc in enumerate(docs, start=1):
        chunk.append(
            {
                "id": index,
                "vector": {"dense": doc_vectors[index - 1].tolist()},
                "payload": {
                    "doc_id": doc["doc_id"],
                    "text": doc["text"],
                    FILTER_FIELD: categories[doc["doc_id"]],
                },
            }
        )
        if len(chunk) >= 1024:
            store.upsert(collection, chunk)
            chunk = []
    if chunk:
        store.upsert(collection, chunk)
    upsert_seconds = time.perf_counter() - upsert_started
    green_seconds = store.wait_green(collection)
    indexed_seconds = store.wait_indexed(collection, timeout=900)
    stats = store.stats(collection)
    disk = store.snapshot_bytes(collection)
    build = {
        "collection": collection,
        "kind": "qdrant_filtered_hybrid",
        "points": int(stats.get("points_count") or 0),
        "build_seconds": time.perf_counter() - started,
        "create_seconds": create_seconds,
        "index_seconds": index_seconds,
        "upsert_seconds": upsert_seconds,
        "green_seconds": green_seconds,
        "indexed_seconds": indexed_seconds,
        "bytes_total": disk,
        "bytes_per_point": (disk / len(docs)) if disk else None,
        "bytes_source": "snapshot" if disk is not None else None,
        "text_profile": "aligned",
        "dense_model": DENSE["model"],
        "dim": DENSE["dim"],
        "hnsw_m": DENSE["hnsw_m"],
        "segments": stats.get("segments_count"),
        "sparse_options": {"filter": filter_body},
    }

    rows: list[dict] = []
    warm = pairs[: min(10, len(pairs))]
    for arm, kind in (
        ("qdrant_filtered_dense", "dense"),
        ("qdrant_filtered_text", "text"),
        ("qdrant_filtered_hybrid", "hybrid"),
    ):
        for query_id, text in warm:
            _query(
                store,
                collection,
                kind,
                query_id,
                text,
                query_vector,
                filter_body,
                limit,
                prefetch,
                fusion_query,
            )
        for query_id, text in pairs:
            points, latency_ms = _query(
                store,
                collection,
                kind,
                query_id,
                text,
                query_vector,
                filter_body,
                limit,
                prefetch,
                fusion_query,
            )
            for rank, point in enumerate(points, start=1):
                rows.append(
                    {
                        "arm": arm,
                        "split": "test",
                        "query_id": query_id,
                        "doc_id": point["payload"]["doc_id"],
                        "rank": rank,
                        "score": float(point["score"]),
                        "latency_ms": latency_ms,
                    }
                )

    configs = {
        "qdrant_filtered_dense": {
            "kind": "qdrant_dense",
            "collection": collection,
            "filter": filter_body,
            "hnsw_ef": DENSE["hnsw_ef"],
        },
        "qdrant_filtered_text": {
            "kind": "qdrant_text",
            "collection": collection,
            "filter": filter_body,
            "text_profile": "aligned",
        },
        "qdrant_filtered_hybrid": {
            "kind": "fusion",
            "collection": collection,
            "filter": filter_body,
            "prefetch": "text",
            "query": fusion_query,
        },
    }
    meta = {
        "collection": collection,
        "filter": {
            "field": FILTER_FIELD,
            "value": FILTER_VALUE,
            "documents": len(filtered_ids),
            "fraction": len(filtered_ids) / len(docs) if docs else None,
            "positive_qrels_test": test_in_filter,
            "positive_qrels_total_test": len(test_qrels),
            "positive_qrel_coverage_test": (
                test_in_filter / len(test_qrels) if test_qrels else None
            ),
            "positive_qrels_all": positive_in_filter,
            "positive_qrels_total_all": len(positive_qrels),
            "positive_qrel_coverage_all": (
                positive_in_filter / len(positive_qrels) if positive_qrels else None
            ),
        },
        "prefetch": prefetch,
        "limit": limit,
        "fusion_query": fusion_query,
        "build": build,
        "collection_points": int(stats.get("points_count") or 0),
        "note": "The taxonomy is deterministic, not a customer workload.",
    }
    return meta, rows, build, configs, {}


def _query(
    store: QdrantStore,
    collection: str,
    kind: str,
    query_id: str,
    text: str,
    query_vector: dict,
    filter_body: dict,
    limit: int,
    prefetch: int,
    fusion_query: dict,
) -> tuple[list[dict], float]:
    if kind == "dense":
        body = {
            "query": query_vector[query_id].tolist(),
            "using": "dense",
            "filter": filter_body,
            "limit": limit,
            "with_payload": True,
            "params": {"hnsw_ef": DENSE["hnsw_ef"]},
        }
    elif kind == "text":
        body = {
            "query": {
                "text": {
                    "query": text,
                    "scoring": {"bm25": {"k": 1.2, "b": 0.75}},
                }
            },
            "using": "text",
            "filter": filter_body,
            "limit": limit,
            "with_payload": True,
        }
    else:
        body = {
            "prefetch": [
                {
                    "query": query_vector[query_id].tolist(),
                    "using": "dense",
                    "limit": prefetch,
                    "params": {"hnsw_ef": DENSE["hnsw_ef"]},
                    "filter": filter_body,
                },
                {
                    "query": {
                        "text": {
                            "query": text,
                            "scoring": {"bm25": {"k": 1.2, "b": 0.75}},
                        }
                    },
                    "using": "text",
                    "limit": prefetch,
                    "filter": filter_body,
                },
            ],
            "query": fusion_query,
            "filter": filter_body,
            "limit": limit,
            "with_payload": True,
        }
    return store.query(collection, body)


# Kept here so the module can be imported without touching the rest of the bench.
FILTERED_ARMS = (
    "qdrant_filtered_dense",
    "qdrant_filtered_text",
    "qdrant_filtered_hybrid",
)
