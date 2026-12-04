"""DuckDB VSS dense and FTS + VSS hybrid arms.

The HNSW index is experimental and must fit in RAM. Persistence is enabled so
the index and the embeddings can be measured as one on-disk object.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from hybrid_lake.duck_arm import connect, db_bytes
from hybrid_lake.profile import DENSE, FUSION

RRF_K = FUSION["rrf_default_k"]

FTS_SQL = """
PRAGMA create_fts_index(
    'docs',
    'doc_id',
    'text',
    stemmer = 'none',
    stopwords = 'none',
    ignore = '(\\.|[^a-z0-9])+',
    strip_accents = 1,
    lower = 1,
    overwrite = 1
)
"""

DENSE_SQL = """
SELECT
    doc_id,
    array_cosine_distance(embedding, {vector}::FLOAT[384]) AS distance
FROM docs
ORDER BY distance
LIMIT {limit}
"""

HYBRID_SQL = """
WITH fts AS (
    SELECT doc_id, score, row_number() OVER (ORDER BY score DESC, doc_id) AS rank
    FROM (
        SELECT
            doc_id,
            fts_main_docs.match_bm25(doc_id, ?, k := 1.2, b := 0.75) AS score
        FROM docs
    )
    WHERE score IS NOT NULL
    ORDER BY score DESC, doc_id
    LIMIT {prefetch}
),
dense AS (
    SELECT doc_id, distance, row_number() OVER (ORDER BY distance, doc_id) AS rank
    FROM (
        SELECT
            doc_id,
            array_cosine_distance(embedding, {vector}::FLOAT[384]) AS distance
        FROM docs
        ORDER BY distance
        LIMIT {prefetch}
    )
),
fused AS (
    SELECT
        COALESCE(f.doc_id, d.doc_id) AS doc_id,
        COALESCE(1.0 / ({rrf_k} + f.rank), 0.0) + COALESCE(1.0 / ({rrf_k} + d.rank), 0.0) AS score
    FROM fts AS f
    FULL OUTER JOIN dense AS d USING (doc_id)
)
SELECT doc_id, score
FROM fused
ORDER BY score DESC, doc_id
LIMIT {limit}
"""


def build(
    path: Path,
    docs: list[dict],
    vectors: np.ndarray,
    *,
    metric: str = "cosine",
    M: int = 16,
    ef_construction: int = 100,
    ef_search: int = 128,
    batch_size: int = 256,
) -> tuple[object, dict]:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = connect(path)
    con.execute("INSTALL vss")
    con.execute("LOAD vss")
    con.execute("SET hnsw_enable_experimental_persistence = true")
    con.execute("INSTALL fts")
    con.execute("LOAD fts")
    con.execute(
        "CREATE TABLE docs (doc_id VARCHAR PRIMARY KEY, text VARCHAR, embedding FLOAT[384])"
    )

    load_started = time.perf_counter()
    for start in range(0, len(docs), batch_size):
        batch = [
            (
                docs[index]["doc_id"],
                docs[index]["text"],
                vectors[index].tolist(),
            )
            for index in range(start, min(start + batch_size, len(docs)))
        ]
        con.executemany("INSERT INTO docs VALUES (?, ?, ?)", batch)
    load_seconds = time.perf_counter() - load_started

    fts_started = time.perf_counter()
    con.execute(FTS_SQL)
    fts_seconds = time.perf_counter() - fts_started

    hnsw_started = time.perf_counter()
    con.execute(
        f"""
        CREATE INDEX docs_hnsw ON docs USING HNSW (embedding)
        WITH (metric = '{metric}', M = {M}, ef_construction = {ef_construction}, ef_search = {ef_search})
        """
    )
    hnsw_seconds = time.perf_counter() - hnsw_started
    con.execute(f"SET hnsw_ef_search = {ef_search}")

    build = {
        "collection": "duckdb_vss",
        "kind": "duckdb_vss",
        "points": len(docs),
        "build_seconds": load_seconds + fts_seconds + hnsw_seconds,
        "load_seconds": load_seconds,
        "fts_seconds": fts_seconds,
        "hnsw_seconds": hnsw_seconds,
        "text_profile": "aligned",
        "dense_model": DENSE["model"],
        "dim": DENSE["dim"],
        "hnsw_m": M,
        "ef_construction": ef_construction,
        "ef_search": ef_search,
        "metric": metric,
    }
    return con, build


def search_dense(
    con,
    pairs: list[tuple[str, str]],
    query_vectors: dict[str, np.ndarray],
    *,
    split: str,
    limit: int = 10,
) -> list[dict]:
    for query_id, _text in pairs[:10]:
        _dense_query(con, query_vectors[query_id], limit)
    rows = []
    for query_id, _text in pairs:
        found, latency_ms = _dense_query(con, query_vectors[query_id], limit)
        for rank, (doc_id, distance) in enumerate(found, start=1):
            rows.append(
                {
                    "arm": "duckdb_vss",
                    "split": split,
                    "query_id": query_id,
                    "doc_id": doc_id,
                    "rank": rank,
                    "score": 1.0 - float(distance),
                    "latency_ms": latency_ms,
                }
            )
    return rows


def search_hybrid(
    con,
    pairs: list[tuple[str, str]],
    query_vectors: dict[str, np.ndarray],
    *,
    split: str,
    limit: int = 20,
    prefetch: int = 200,
) -> list[dict]:
    for query_id, text in pairs[:10]:
        _hybrid_query(con, text, query_vectors[query_id], limit, prefetch)
    rows = []
    for query_id, text in pairs:
        found, latency_ms = _hybrid_query(
            con, text, query_vectors[query_id], limit, prefetch
        )
        for rank, (doc_id, score) in enumerate(found, start=1):
            rows.append(
                {
                    "arm": "duckdb_hybrid_rrf",
                    "split": split,
                    "query_id": query_id,
                    "doc_id": doc_id,
                    "rank": rank,
                    "score": float(score),
                    "latency_ms": latency_ms,
                }
            )
    return rows


def _dense_query(con, vector: np.ndarray, limit: int) -> tuple[list[tuple], float]:
    started = time.perf_counter()
    sql = DENSE_SQL.format(vector=_literal(vector), limit=int(limit))
    found = con.execute(sql).fetchall()
    return found, (time.perf_counter() - started) * 1000


def _hybrid_query(
    con,
    text: str,
    vector: np.ndarray,
    limit: int,
    prefetch: int,
) -> tuple[list[tuple], float]:
    started = time.perf_counter()
    sql = HYBRID_SQL.format(
        vector=_literal(vector),
        limit=int(limit),
        prefetch=int(prefetch),
        rrf_k=RRF_K,
    )
    found = con.execute(sql, [text]).fetchall()
    return found, (time.perf_counter() - started) * 1000


def _literal(vector: np.ndarray) -> str:
    return "[" + ",".join(f"{value:.8f}" for value in vector.tolist()) + "]"


def finalize(build: dict, path: Path) -> None:
    size = db_bytes(path)
    build["bytes_total"] = size
    build["bytes_per_point"] = size / build["points"] if size else None
    build["bytes_source"] = "duckdb_file"
