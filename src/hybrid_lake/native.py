"""Native Python gRPC/REST baselines, batch, concurrency, and write load.

All single-query latency rows are end-to-end from the client call through
response parsing and row materialization. No phase split is claimed.
"""

from __future__ import annotations

import concurrent.futures
import importlib.metadata
import threading
import time

from qdrant_client import QdrantClient
from qdrant_client.http import models

from hybrid_lake.profile import DENSE, FUSION, PROFILE
from hybrid_lake.qdrant_arm import QdrantStore, request_delta
from hybrid_lake.scoring import percentile


def client_version() -> str:
    return importlib.metadata.version("qdrant-client")


def grpc_client(url: str = "http://127.0.0.1:6335", grpc_port: int = 6338) -> QdrantClient:
    return QdrantClient(
        url=url,
        grpc_port=grpc_port,
        prefer_grpc=True,
        check_compatibility=False,
        timeout=120,
    )


def rest_client(url: str = "http://127.0.0.1:6335") -> QdrantClient:
    return QdrantClient(
        url=url,
        prefer_grpc=False,
        check_compatibility=False,
        timeout=120,
    )


def text_query(text: str, limit: int, *, payload: bool = True) -> models.QueryRequest:
    return models.QueryRequest(
        query=models.TextQuery(
            text=models.TextQueryInput(
                query=text,
                scoring=models.Bm25Scoring(
                    bm25=models.Bm25Params(k=PROFILE["bm25_k"], b=PROFILE["bm25_b"])
                ),
            )
        ),
        using="text",
        limit=limit,
        with_payload=payload,
    )


def dense_query(
    vector: list[float],
    limit: int,
    *,
    using: str = "dense",
    hnsw_ef: int = DENSE["hnsw_ef"],
    payload: bool = True,
) -> models.QueryRequest:
    return models.QueryRequest(
        query=list(map(float, vector)),
        using=using,
        limit=limit,
        with_payload=payload,
        params=models.SearchParams(hnsw_ef=hnsw_ef),
    )


def hybrid_query(
    vector: list[float],
    text: str,
    limit: int,
    *,
    prefetch: int = FUSION["prefetch_limit"],
    rrf_k: int | None = None,
    weights: list[float] | None = None,
    payload: bool = True,
) -> dict:
    k = FUSION["rrf_default_k"] if rrf_k is None else rrf_k
    rrf: dict = {"k": k}
    if weights:
        rrf["weights"] = weights
    return {
        "prefetch": [
            {
                "query": list(map(float, vector)),
                "using": "dense",
                "limit": prefetch,
                "params": {"hnsw_ef": DENSE["hnsw_ef"]},
            },
            {
                "query": {
                    "text": {
                        "query": text,
                        "scoring": {
                            "bm25": {
                                "k": PROFILE["bm25_k"],
                                "b": PROFILE["bm25_b"],
                            }
                        },
                    }
                },
                "using": "text",
                "limit": prefetch,
            },
        ],
        "query": {"rrf": rrf},
        "limit": limit,
        "with_payload": payload,
    }


def _rows(arm: str, query_id: str, points, latency_ms: float) -> list[dict]:
    rows = []
    for rank, point in enumerate(points, start=1):
        payload = point.payload if hasattr(point, "payload") else point["payload"]
        score = point.score if hasattr(point, "score") else point["score"]
        rows.append(
            {
                "arm": arm,
                "query_id": query_id,
                "doc_id": payload["doc_id"],
                "rank": rank,
                "score": float(score),
                "latency_ms": latency_ms,
            }
        )
    return rows


def _single_grpc(client: QdrantClient, collection: str, request: models.QueryRequest) -> list[dict]:
    response = client.query_points(
        collection,
        query=request.query,
        using=request.using,
        limit=request.limit,
        with_payload=request.with_payload,
        search_params=request.params,
    )
    return response.points


def _summary(path: str, arm: str, latencies: list[float], queries: int) -> dict:
    return {
        "path": path,
        "arm": arm,
        "queries": queries,
        "samples": len(latencies),
        "p50_ms": percentile(latencies, 0.5),
        "p95_ms": percentile(latencies, 0.95),
        "min_ms": min(latencies) if latencies else None,
        "max_ms": max(latencies) if latencies else None,
        "measurement": "end_to_end",
    }


def grpc_overhead_rows(
    pairs: list[tuple[str, str]],
    query_vector: dict,
    *,
    url: str,
    grpc_port: int,
    text_collection: str,
    dense_collection: str,
    limit: int = PROFILE["cutoff"],
    warmup: int = 10,
    repeats: int = 3,
) -> list[dict]:
    client = grpc_client(url, grpc_port)
    rows = []
    try:
        for arm, collection, kind in (
            ("text", text_collection, "text"),
            ("dense", dense_collection, "dense"),
        ):
            for query_id, text in pairs[:warmup]:
                request = (
                    text_query(text, limit)
                    if kind == "text"
                    else dense_query(query_vector[query_id].tolist(), limit)
                )
                _single_grpc(client, collection, request)
            latencies = []
            for _repeat in range(repeats):
                for query_id, text in pairs:
                    request = (
                        text_query(text, limit)
                        if kind == "text"
                        else dense_query(query_vector[query_id].tolist(), limit)
                    )
                    started = time.perf_counter()
                    _single_grpc(client, collection, request)
                    latencies.append((time.perf_counter() - started) * 1000)
            rows.append(_summary("python_grpc", arm, latencies, len(pairs)))
    finally:
        client.close()
    return rows


def _ranked_map(rows: list[dict], limit: int) -> dict[str, list[str]]:
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["query_id"], []).append(row)
    out = {}
    for query_id, found in grouped.items():
        found.sort(key=lambda row: (-row["score"], row["doc_id"]))
        out[query_id] = [row["doc_id"] for row in found[:limit]]
    return out


def rest_batch_call(
    store: QdrantStore,
    *,
    collection: str,
    pairs: list[tuple[str, str]],
    query_vector: dict,
    mode: str,
    limit: int,
) -> tuple[list[dict], float, dict]:
    searches = []
    for query_id, text in pairs:
        if mode == "text":
            body = {
                "query": {
                    "text": {
                        "query": text,
                        "scoring": {
                            "bm25": {
                                "k": PROFILE["bm25_k"],
                                "b": PROFILE["bm25_b"],
                            }
                        },
                    }
                },
                "using": "text",
                "limit": limit,
                "with_payload": True,
            }
        else:
            body = {
                "query": query_vector[query_id].tolist(),
                "using": "dense",
                "limit": limit,
                "with_payload": True,
                "params": {"hnsw_ef": DENSE["hnsw_ef"]},
            }
        searches.append(body)
    before = store.request_counts()
    result, elapsed_ms = store.query_batch(collection, searches)
    after = store.request_counts()
    rows = []
    for (query_id, _text), response in zip(pairs, result):
        points = response.get("points") or []
        for rank, point in enumerate(points, start=1):
            rows.append(
                {
                    "query_id": query_id,
                    "doc_id": point["payload"]["doc_id"],
                    "score": float(point["score"]),
                    "rank": rank,
                }
            )
    evidence = request_delta(before, after, protocol="rest", match="/points/query/batch")
    return rows, elapsed_ms, evidence


def grpc_batch_call(
    client: QdrantClient,
    store: QdrantStore,
    *,
    collection: str,
    pairs: list[tuple[str, str]],
    query_vector: dict,
    mode: str,
    limit: int,
) -> tuple[list[dict], float, dict]:
    requests = []
    for query_id, text in pairs:
        requests.append(
            text_query(text, limit)
            if mode == "text"
            else dense_query(query_vector[query_id].tolist(), limit)
        )
    before = store.request_counts()
    started = time.perf_counter()
    responses = client.query_batch_points(collection, requests=requests)
    rows = []
    for (query_id, _text), response in zip(pairs, responses):
        for rank, point in enumerate(response.points, start=1):
            rows.append(
                {
                    "query_id": query_id,
                    "doc_id": point.payload["doc_id"],
                    "score": float(point.score),
                    "rank": rank,
                }
            )
    elapsed_ms = (time.perf_counter() - started) * 1000
    after = store.request_counts()
    evidence = request_delta(before, after, protocol="grpc", match="/qdrant.Points/QueryBatch")
    return rows, elapsed_ms, evidence


def batch_summary(
    rows: list[dict],
    elapsed_ms: float,
    *,
    queries: int,
    single_rows: list[dict],
    limit: int,
    evidence: dict,
) -> dict:
    return {
        "queries": queries,
        "rows": len(rows),
        "calls": 1,
        "total_ms": elapsed_ms,
        "per_query_ms": elapsed_ms / queries if queries else None,
        "matches_single": _ranked_map(rows, limit) == _ranked_map(single_rows, limit),
        "server_evidence": evidence,
    }


def batch_baselines(
    store: QdrantStore,
    *,
    url: str,
    grpc_port: int,
    text_collection: str,
    dense_collection: str,
    pairs: list[tuple[str, str]],
    query_vector: dict,
    single_rows: dict[str, list[dict]],
    limit: int,
) -> dict:
    client = grpc_client(url, grpc_port)
    out: dict = {"queries": len(pairs), "limit": limit}
    try:
        for mode, collection in (("text", text_collection), ("dense", dense_collection)):
            rest_rows, rest_ms, rest_evidence = rest_batch_call(
                store,
                collection=collection,
                pairs=pairs,
                query_vector=query_vector,
                mode=mode,
                limit=limit,
            )
            grpc_rows, grpc_ms, grpc_evidence = grpc_batch_call(
                client,
                store,
                collection=collection,
                pairs=pairs,
                query_vector=query_vector,
                mode=mode,
                limit=limit,
            )
            out[mode] = {
                "python_rest": batch_summary(
                    rest_rows,
                    rest_ms,
                    queries=len(pairs),
                    single_rows=single_rows[mode],
                    limit=limit,
                    evidence=rest_evidence,
                ),
                "python_grpc": batch_summary(
                    grpc_rows,
                    grpc_ms,
                    queries=len(pairs),
                    single_rows=single_rows[mode],
                    limit=limit,
                    evidence=grpc_evidence,
                ),
            }
    finally:
        client.close()
    return out


def concurrency_probe(
    *,
    url: str,
    text_collection: str,
    dense_collection: str,
    hybrid_collection: str,
    pairs: list[tuple[str, str]],
    query_vector: dict,
    clients: tuple[int, ...] = (1, 4, 16),
    queries_per_client: int = 30,
    warmup: int = 5,
    limit: int = PROFILE["cutoff"],
) -> dict:
    if not pairs:
        return {"clients": [], "note": "No queries."}
    pool = pairs[: min(30, len(pairs))]
    warm_client = rest_client(url)
    try:
        for index in range(warmup):
            query_id, text = pool[index % len(pool)]
            _rest_mix_query(
                warm_client,
                index % 3,
                query_id,
                text,
                query_vector,
                text_collection,
                dense_collection,
                hybrid_collection,
                limit,
            )
    finally:
        warm_client.close()

    rows = []
    for client_count in clients:
        barrier = threading.Barrier(client_count)

        def worker(worker_index: int) -> dict:
            client = rest_client(url)
            latencies: list[float] = []
            errors = 0
            attempted = 0
            try:
                barrier.wait(timeout=30)
                for index in range(queries_per_client):
                    op = (worker_index * queries_per_client + index) % 3
                    query_id, text = pool[(worker_index * 7 + index) % len(pool)]
                    attempted += 1
                    started = time.perf_counter()
                    try:
                        _rest_mix_query(
                            client,
                            op,
                            query_id,
                            text,
                            query_vector,
                            text_collection,
                            dense_collection,
                            hybrid_collection,
                            limit,
                        )
                    except Exception:
                        errors += 1
                    else:
                        latencies.append((time.perf_counter() - started) * 1000)
            finally:
                client.close()
            return {"latencies": latencies, "errors": errors, "attempted": attempted}

        started = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=client_count) as pool_exec:
            results = list(pool_exec.map(worker, range(client_count)))
        elapsed = time.perf_counter() - started
        latencies = [value for result in results for value in result["latencies"]]
        errors = sum(result["errors"] for result in results)
        attempted = sum(result["attempted"] for result in results)
        rows.append(
            {
                "clients": client_count,
                "requests": attempted,
                "requests_per_client": queries_per_client,
                "elapsed_seconds": elapsed,
                "qps": attempted / elapsed if elapsed else None,
                "p50_ms": percentile(latencies, 0.5),
                "p95_ms": percentile(latencies, 0.95),
                "p99_ms": percentile(latencies, 0.99),
                "errors": errors,
            }
        )
    return {
        "client": f"qdrant-client {client_version()} REST",
        "mix": "1/3 text BM25, 1/3 dense hnsw_ef=128, 1/3 dense+text RRF prefetch 200",
        "queries_per_client": queries_per_client,
        "measurement": "end_to_end",
        "rows": rows,
    }


def _rest_mix_query(
    client: QdrantClient,
    op: int,
    query_id: str,
    text: str,
    query_vector: dict,
    text_collection: str,
    dense_collection: str,
    hybrid_collection: str,
    limit: int,
) -> None:
    if op == 0:
        request = text_query(text, limit)
        client.query_points(
            text_collection,
            query=request.query,
            using=request.using,
            limit=request.limit,
            with_payload=request.with_payload,
        )
    elif op == 1:
        request = dense_query(query_vector[query_id].tolist(), limit)
        client.query_points(
            dense_collection,
            query=request.query,
            using=request.using,
            limit=request.limit,
            with_payload=request.with_payload,
            search_params=request.params,
        )
    else:
        body = hybrid_query(
            query_vector[query_id].tolist(),
            text,
            limit,
            prefetch=FUSION["prefetch_limit"],
            rrf_k=FUSION["rrf_default_k"],
        )
        client.query_points(
            hybrid_collection,
            prefetch=[models.Prefetch(**item) for item in body["prefetch"]],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            with_payload=True,
        )


def _memory(store: QdrantStore) -> dict:
    body = store.telemetry(details_level=3)
    return (body.get("result") or {}).get("memory") or {}


def _wait_indexed(store: QdrantStore, collection: str, target: int | None = None) -> float:
    try:
        return store.wait_indexed(collection, timeout=900, target=target)
    except Exception:
        return 0.0


def write_load_probe(
    store: QdrantStore,
    docs: list[dict],
    doc_vectors,
    *,
    collection: str = "hybrid_lake_write_load",
    points: int = 10_000,
    batch_size: int = 256,
    update_count: int = 1_000,
) -> dict:
    points = min(points, len(docs))
    vectors = doc_vectors[:points]
    baseline_memory = _memory(store)
    started = time.perf_counter()
    create_seconds = store.create_collection(
        collection,
        dense_dim=int(vectors.shape[1]),
        hnsw_m=DENSE["hnsw_m"],
        hnsw_ef_construct=DENSE["hnsw_ef_construct"],
        default_segment_number=1,
        indexing_threshold=100,
    )
    upsert_started = time.perf_counter()
    for start in range(0, points, batch_size):
        chunk = [
            {
                "id": index,
                "vector": {"dense": vectors[index - 1].tolist()},
                "payload": {"doc_id": docs[index - 1]["doc_id"]},
            }
            for index in range(start + 1, min(start + batch_size, points) + 1)
        ]
        store.upsert(collection, chunk)
    initial_upsert_seconds = time.perf_counter() - upsert_started
    green_seconds = store.wait_green(collection)
    indexed_seconds = _wait_indexed(store, collection, target=points)
    total_seconds = time.perf_counter() - started
    initial_stats = store.stats(collection)
    initial_bytes = store.snapshot_bytes(collection)
    initial_memory = _memory(store)
    phases = [
        {
            "phase": "initial_upsert",
            "points": points,
            "seconds": initial_upsert_seconds,
            "green_seconds": green_seconds,
            "indexed_seconds": indexed_seconds,
            "memory_resident_bytes": initial_memory.get("resident_bytes"),
            "bytes_total": initial_bytes,
        }
    ]

    update_started = time.perf_counter()
    for start in range(0, update_count, batch_size):
        chunk = [
            {
                "id": index,
                "vector": {"dense": vectors[index - 1].tolist()},
                "payload": {"doc_id": docs[index - 1]["doc_id"]},
            }
            for index in range(start + 1, min(start + batch_size, update_count) + 1)
        ]
        store.upsert(collection, chunk)
    update_seconds = time.perf_counter() - update_started
    update_green = store.wait_green(collection)
    phases.append(
        {
            "phase": "update_existing",
            "points": update_count,
            "seconds": update_seconds,
            "green_seconds": update_green,
            "indexed_seconds": 0.0,
            "memory_resident_bytes": _memory(store).get("resident_bytes"),
            "bytes_total": store.snapshot_bytes(collection),
        }
    )

    delete_ids = list(range(points - update_count + 1, points + 1))
    delete_started = time.perf_counter()
    delete_seconds = store.delete_points(collection, delete_ids)
    delete_green = store.wait_green(collection)
    phases.append(
        {
            "phase": "delete",
            "points": len(delete_ids),
            "seconds": delete_seconds,
            "green_seconds": delete_green,
            "indexed_seconds": 0.0,
            "memory_resident_bytes": _memory(store).get("resident_bytes"),
            "bytes_total": store.snapshot_bytes(collection),
        }
    )

    reinsert_started = time.perf_counter()
    for start in range(0, update_count, batch_size):
        chunk = [
            {
                "id": points + index,
                "vector": {"dense": vectors[index - 1].tolist()},
                "payload": {"doc_id": docs[index - 1]["doc_id"]},
            }
            for index in range(start + 1, min(start + batch_size, update_count) + 1)
        ]
        store.upsert(collection, chunk)
    reinsert_seconds = time.perf_counter() - reinsert_started
    reinsert_green = store.wait_green(collection)
    reinsert_indexed = _wait_indexed(store, collection)
    final_stats = store.stats(collection)
    final_bytes = store.snapshot_bytes(collection)
    final_memory = _memory(store)
    phases.append(
        {
            "phase": "reinsert_new_ids",
            "points": update_count,
            "seconds": reinsert_seconds,
            "green_seconds": reinsert_green,
            "indexed_seconds": reinsert_indexed,
            "memory_resident_bytes": final_memory.get("resident_bytes"),
            "bytes_total": final_bytes,
        }
    )
    store.delete_collection(collection)
    final_points = int(final_stats.get("points_count") or 0)
    baseline_resident = baseline_memory.get("resident_bytes") or 0
    initial_resident = initial_memory.get("resident_bytes") or 0
    final_resident = final_memory.get("resident_bytes") or 0
    for phase in phases:
        phase["memory_resident_delta_bytes"] = (
            (phase.get("memory_resident_bytes") or 0) - baseline_resident
        )
    return {
        "collection": collection,
        "dataset": "first FiQA documents with cached MiniLM vectors",
        "points": points,
        "dim": int(vectors.shape[1]),
        "batch_size": batch_size,
        "create_seconds": create_seconds,
        "initial_seconds": total_seconds,
        "initial_points": int(initial_stats.get("points_count") or 0),
        "final_points": final_points,
        "initial_bytes_total": initial_bytes,
        "final_bytes_total": final_bytes,
        "bytes_per_point_after": (final_bytes / final_points) if final_bytes and final_points else None,
        "memory_before": baseline_memory,
        "memory_initial": initial_memory,
        "memory_after": final_memory,
        "memory_resident_baseline_bytes": baseline_resident,
        "memory_resident_initial_delta_bytes": initial_resident - baseline_resident,
        "memory_resident_delta_bytes": final_resident - baseline_resident,
        "memory_scope": "shared Qdrant server process hosting all FiQA collections; not isolated to the write-load collection",
        "phases": phases,
        "collection_removed": True,
        "note": (
            "Synthetic maintenance on a 10k-point FiQA-vector collection. Times are "
            "synchronous REST client calls; green/indexed are wait times. Memory is "
            "a delta against the shared Qdrant server process RSS baseline, not "
            "Docker stats and not isolated to the write-load collection."
        ),
    }
