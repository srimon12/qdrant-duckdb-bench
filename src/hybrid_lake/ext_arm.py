"""Extension transport arms: parity, cross-engine fusion, overhead, gaps.

The extension puts Qdrant retrieval inside DuckDB over gRPC. Quality stays with
the ranker, so the transport arms must return the same ranking rows as REST.
Any difference is a bug, not a result.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

import duckdb

from hybrid_lake.meta import repo_path
from hybrid_lake.profile import DENSE, FUSION, PROFILE
from hybrid_lake.scoring import percentile

REQUIRED_FUNCTIONS = ("qdrant_text", "qdrant_query")
OPTIONAL_FUNCTIONS = ("qdrant_batch", "qdrant_hybrid_text")

FEATURE_GAPS = [
    {
        "area": "Setup",
        "extension": "qdrant_collections and qdrant_collection_info read only",
        "rest": "create collection, payload indexes, aliases",
        "status": "gap: setup stays Python/REST",
    },
    {
        "area": "Writes",
        "extension": "thin qdrant_upsert and qdrant_upsert_one, writes disabled by default",
        "rest": "point delete, payload update, bulk loader",
        "status": "gap: no delete or payload update",
    },
    {
        "area": "Reads",
        "extension": "query, text, hybrid, hybrid_text, recommend, discover, context, scroll, raw_query, typed scan",
        "rest": "facet, group_by, formula/boost, MMR, vectors out",
        "status": "gap: facet, group, formula, MMR and vectors-out absent",
    },
    {
        "area": "Query params",
        "extension": "hnsw_ef and filter/filter_sql on query surfaces; raw query whitelist is narrow",
        "rest": "full REST query body including formula, MMR and lookup_from",
        "status": "partial: hnsw_ef matched; formula/MMR absent",
    },
    {
        "area": "Batch",
        "extension": "qdrant_batch: many queries, one query_batch RPC, per-query limit capped at 128",
        "rest": "batch search; this bench does not cap a query at 128",
        "status": "partial: a per-query limit above 128 is an extension error",
    },
    {
        "area": "Snapshot",
        "extension": "absent",
        "rest": "snapshot create, list, restore",
        "status": "gap: REST only",
    },
]


def connect(path: str | Path, grpc_url: str, base=None) -> duckdb.DuckDBPyConnection:
    con = base or duckdb.connect(config={"allow_unsigned_extensions": "true"})
    con.execute(f"LOAD '{_literal(str(path))}'")
    con.execute(f"SET qdrant_url = '{_literal(grpc_url)}'")
    return con


def available(con: duckdb.DuckDBPyConnection) -> dict[str, list[str]]:
    found = {
        row[0]
        for row in con.execute(
            "SELECT DISTINCT function_name FROM duckdb_functions() "
            "WHERE function_name LIKE 'qdrant%'"
        ).fetchall()
    }
    return {
        "required": sorted(name for name in REQUIRED_FUNCTIONS if name in found),
        "optional": sorted(name for name in OPTIONAL_FUNCTIONS if name in found),
        "missing_required": sorted(name for name in REQUIRED_FUNCTIONS if name not in found),
        "all": sorted(found),
    }


def text_rows(
    con: duckdb.DuckDBPyConnection,
    collection: str,
    pairs: list[tuple[str, str]],
    *,
    split: str,
    arm: str = "ext_qdrant_text",
    limit: int = PROFILE["cutoff"],
    field: str = "text",
    payload_fields: str = "doc_id",
    warmup: int = 10,
) -> list[dict]:
    text_field = field
    sql = (
        "SELECT id, score, payload FROM qdrant_text(?, ?, ?, ?, '', "
        "'NaN'::DOUBLE, ?, url := '', api_key := '', timeout_secs := 0, "
        "k := ?, b := ?)"
    )
    for _query_id, text in pairs[:warmup]:
        con.execute(
            sql,
            [
                collection,
                text,
                text_field,
                limit,
                payload_fields,
                PROFILE["bm25_k"],
                PROFILE["bm25_b"],
            ],
        ).fetchall()
    rows = []
    for query_id, text in pairs:
        started = time.perf_counter()
        found = con.execute(
            sql,
            [
                collection,
                text,
                text_field,
                limit,
                payload_fields,
                PROFILE["bm25_k"],
                PROFILE["bm25_b"],
            ],
        ).fetchall()
        latency_ms = (time.perf_counter() - started) * 1000
        rows.extend(_row(arm, split, query_id, found, latency_ms))
    return rows


def dense_rows(
    con: duckdb.DuckDBPyConnection,
    collection: str,
    pairs: list[tuple[str, str]],
    query_vectors: dict,
    *,
    split: str,
    arm: str = "ext_qdrant_dense",
    limit: int = PROFILE["cutoff"],
    using: str = "dense",
    payload_fields: str = "doc_id",
    warmup: int = 10,
    hnsw_ef: int | None = None,
) -> list[dict]:
    sql = (
        "SELECT id, score, payload FROM qdrant_query(?, ?::DOUBLE[], ?, '', ?, "
        "'NaN'::DOUBLE, ?"
    )
    if hnsw_ef:
        sql += f", url := '', api_key := '', timeout_secs := 0, hnsw_ef := {int(hnsw_ef)}"
    sql += ")"
    for query_id, _text in pairs[:warmup]:
        _dense_query(con, sql, collection, query_vectors[query_id], limit, using, payload_fields)
    rows = []
    for query_id, _text in pairs:
        found, latency_ms = _dense_query(
            con, sql, collection, query_vectors[query_id], limit, using, payload_fields
        )
        rows.extend(_row(arm, split, query_id, found, latency_ms))
    return rows


def _dense_query(con, sql, collection, vector, limit, using, payload_fields):
    started = time.perf_counter()
    found = con.execute(
        sql, [collection, list(map(float, vector)), limit, using, payload_fields]
    ).fetchall()
    return found, (time.perf_counter() - started) * 1000


def batch_rows(
    con: duckdb.DuckDBPyConnection,
    collection: str,
    pairs: list[tuple[str, str]],
    query_vectors: dict | None = None,
    *,
    mode: str = "text",
    limit: int = PROFILE["cutoff"],
    using: str = "dense",
    field: str = "text",
    hnsw_ef: int | None = None,
) -> dict:
    """One qdrant_batch call for every query. Returns rows plus call timing."""
    if mode == "text":
        queries = json.dumps([text for _query_id, text in pairs])
        sql = (
            "SELECT query_index, id, score, payload FROM qdrant_batch(?, ?, 'text', "
            "'', ?, ?, ?, ?, '', 'NaN'::DOUBLE, 'doc_id')"
        )
        args = [
            collection,
            queries,
            field,
            PROFILE["bm25_k"],
            PROFILE["bm25_b"],
            limit,
        ]
    elif mode == "dense":
        queries = json.dumps(
            [list(map(float, query_vectors[query_id])) for query_id, _text in pairs]
        )
        sql = (
            "SELECT query_index, id, score, payload FROM qdrant_batch(?, ?, 'dense', "
            "?, 'text', ?, ?, ?, '', 'NaN'::DOUBLE, 'doc_id'"
        )
        if hnsw_ef:
            sql += f", filter_sql := '', hnsw_ef := {int(hnsw_ef)}"
        sql += ")"
        args = [collection, queries, using, PROFILE["bm25_k"], PROFILE["bm25_b"], limit]
    else:
        raise ValueError(mode)
    started = time.perf_counter()
    found = con.execute(sql, args).fetchall()
    elapsed_ms = (time.perf_counter() - started) * 1000
    rows = []
    for query_index, point_id, score, payload in found:
        index = int(query_index)
        if index >= len(pairs):
            raise SystemExit(f"qdrant_batch returned query_index {index} for {len(pairs)} queries")
        rows.append(
            {
                "query_id": pairs[index][0],
                "doc_id": _doc_id(point_id, payload),
                "score": float(score),
                "rank": None,
            }
        )
    ordered = _canonical_map(rows, limit)
    return {
        "mode": mode,
        "queries": len(pairs),
        "rows": len(rows),
        "calls": 1,
        "total_ms": elapsed_ms,
        "per_query_ms": elapsed_ms / len(pairs) if pairs else None,
        "ranked": ordered,
    }


def _canonical_map(rows: list[dict], limit: int) -> dict[str, list[str]]:
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["query_id"], []).append(row)
    out = {}
    for query_id, found in grouped.items():
        found.sort(key=lambda row: (-row["score"], row["doc_id"]))
        out[query_id] = [row["doc_id"] for row in found[:limit]]
    return out


def _row(arm, split, query_id, found, latency_ms):
    rows = []
    for rank, (point_id, score, payload) in enumerate(found, start=1):
        rows.append(
            {
                "arm": arm,
                "split": split,
                "query_id": query_id,
                "doc_id": _doc_id(point_id, payload),
                "rank": rank,
                "score": float(score),
                "latency_ms": latency_ms,
            }
        )
    return rows


def _doc_id(point_id, payload) -> str:
    try:
        body = json.loads(payload) if payload else {}
    except json.JSONDecodeError:
        body = {}
    return str(body.get("doc_id", point_id))


def parity(
    extension_rows: list[dict],
    rest_rows: list[dict],
    *,
    limit: int = PROFILE["cutoff"],
    score_tolerance: float = 1e-6,
) -> dict:
    """Compare the ranking rows after the bench's score/doc_id tie-break.

    Qdrant may return two equal scores in either server order. The bench's row
    contract sorts by score descending and doc_id ascending, so parity compares
    that order. Raw server order differences on tied scores are reported, not
    hidden.
    """
    left = _by_query(extension_rows, limit)
    right = _by_query(rest_rows, limit)
    query_ids = sorted(set(left) | set(right))
    id_mismatches = []
    tie_order_mismatches = []
    score_delta = 0.0
    relative_delta = 0.0
    compared = 0
    for query_id in query_ids:
        ext_list = sorted(
            left.get(query_id, []), key=lambda row: (-row["score"], row["doc_id"])
        )
        rest_list = sorted(
            right.get(query_id, []), key=lambda row: (-row["score"], row["doc_id"])
        )
        ext_ids = [row["doc_id"] for row in ext_list]
        rest_ids = [row["doc_id"] for row in rest_list]
        if ext_ids != rest_ids:
            id_mismatches.append(
                {
                    "query_id": query_id,
                    "extension": ext_ids,
                    "rest": rest_ids,
                }
            )
        else:
            raw_ext = [row["doc_id"] for row in left.get(query_id, [])]
            raw_rest = [row["doc_id"] for row in right.get(query_id, [])]
            if raw_ext != raw_rest:
                tie_order_mismatches.append(query_id)
        rest_by_doc = {row["doc_id"]: row["score"] for row in rest_list}
        for ext_row in ext_list:
            rest_score = rest_by_doc.get(ext_row["doc_id"])
            if rest_score is None:
                continue
            compared += 1
            delta = abs(ext_row["score"] - rest_score)
            score_delta = max(score_delta, delta)
            relative_delta = max(relative_delta, delta / max(1.0, abs(rest_score)))
    return {
        "queries": len(query_ids),
        "rows_compared": compared,
        "limit": limit,
        "id_mismatches": id_mismatches[:10],
        "n_id_mismatches": len(id_mismatches),
        "n_server_order_mismatches": len(tie_order_mismatches),
        "server_order_queries": tie_order_mismatches[:10],
        "max_score_delta": score_delta,
        "max_relative_score_delta": relative_delta,
        "score_tolerance": score_tolerance,
        "score_tolerance_kind": (
            "relative to max(1, |REST score|); one f32 ULP at score 20 is about 2e-6"
        ),
        "ids_exact": not id_mismatches,
        "scores_within_tolerance": relative_delta <= score_tolerance,
    }


def _by_query(rows: list[dict], limit: int) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["query_id"], []).append(row)
    for found in grouped.values():
        found.sort(key=lambda row: (row["rank"], row["doc_id"]))
        del found[limit:]
    return grouped


FUSION_SQL = """
WITH fts AS (
    SELECT
        doc_id,
        score,
        row_number() OVER (ORDER BY score DESC, doc_id) AS rank,
        count(*) OVER () AS leg_count
    FROM (
        SELECT
            doc_id,
            fts_main_docs.match_bm25(doc_id, ?, k := {k}, b := {b}) AS score
        FROM docs
    ) AS scored
    WHERE score IS NOT NULL
    ORDER BY score DESC, doc_id
    LIMIT {prefetch}
),
qdrant AS (
    SELECT
        json_extract_string(payload, '$.doc_id') AS doc_id,
        score,
        row_number() OVER (
            ORDER BY score DESC, json_extract_string(payload, '$.doc_id')
        ) AS rank,
        count(*) OVER () AS leg_count
    FROM qdrant_text(?, ?, 'text', {prefetch}, '', 'NaN'::DOUBLE, 'doc_id')
),
fused AS (
    SELECT
        COALESCE(f.doc_id, q.doc_id) AS doc_id,
        COALESCE(1.0 / ({rrf_k} + f.rank), 0.0)
            + COALESCE(1.0 / ({rrf_k} + q.rank), 0.0) AS score,
        COALESCE(f.leg_count, 0) AS fts_hits,
        COALESCE(q.leg_count, 0) AS qdrant_hits
    FROM fts AS f
    FULL OUTER JOIN qdrant AS q USING (doc_id)
)
SELECT doc_id, score, fts_hits, qdrant_hits
FROM fused
ORDER BY score DESC, doc_id
LIMIT {limit}
"""


def fusion_rows(
    con: duckdb.DuckDBPyConnection,
    collection: str,
    pairs: list[tuple[str, str]],
    *,
    split: str,
    arm: str = "duckdb_fts_qdrant_rrf",
    limit: int = PROFILE["cutoff"],
    prefetch: int = FUSION["prefetch_limit"],
    warmup: int = 10,
) -> list[dict]:
    sql = FUSION_SQL.format(
        k=PROFILE["bm25_k"],
        b=PROFILE["bm25_b"],
        rrf_k=FUSION["rrf_default_k"],
        prefetch=int(prefetch),
        limit=int(limit),
    )
    for _query_id, text in pairs[:warmup]:
        con.execute(sql, [text, collection, text]).fetchall()
    rows = []
    for query_id, text in pairs:
        started = time.perf_counter()
        found = con.execute(sql, [text, collection, text]).fetchall()
        latency_ms = (time.perf_counter() - started) * 1000
        for rank, (doc_id, score, fts_hits, qdrant_hits) in enumerate(found, start=1):
            rows.append(
                {
                    "arm": arm,
                    "split": split,
                    "query_id": query_id,
                    "doc_id": doc_id,
                    "rank": rank,
                    "score": float(score),
                    "latency_ms": latency_ms,
                    "fts_hits": int(fts_hits),
                    "qdrant_hits": int(qdrant_hits),
                }
            )
    return rows


def fusion_edge_cases(
    con: duckdb.DuckDBPyConnection,
    collection: str,
    pairs: list[tuple[str, str]],
    *,
    limit: int = PROFILE["cutoff"],
) -> dict:
    """Check RRF when a leg is empty. The SQL must not error or invent rows."""
    cases = []
    nonsense = "zzzznotatermzzzz"
    cases.append(_edge(con, collection, "both legs empty", nonsense, limit))
    natural = next(
        (text for _query_id, text in pairs if _text_hits(con, text) == 0),
        None,
    )
    if natural is not None:
        cases.append(_edge(con, collection, "FTS leg empty", natural, limit))
    return {
        "cases": cases,
        "note": (
            "No natural query with only one empty leg was found because the aligned "
            "tokenizers agree. Both-empty is measured here; the one-empty cases are "
            "unit-tested only, including a synthetic Qdrant-empty leg. The fixture's "
            "q_absent was not run through the extension arm."
        ),
        "passes": all(
            case["rows"] == 0
            if case["fts_hits"] == 0 and case["qdrant_hits"] == 0
            else 0 < case["rows"] <= limit
            for case in cases
        ),
    }


def _text_hits(con, text: str) -> int:
    return int(
        con.execute(
            "SELECT count(*) FROM ("
            "SELECT doc_id, fts_main_docs.match_bm25(doc_id, ?, k := ?, b := ?) AS score "
            "FROM docs) WHERE score IS NOT NULL",
            [text, PROFILE["bm25_k"], PROFILE["bm25_b"]],
        ).fetchone()[0]
    )


def _edge(con, collection, name, text, limit) -> dict:
    rows = fusion_rows(con, collection, [("edge", text)], split="test", limit=limit, warmup=0)
    return {
        "name": name,
        "query": text,
        "rows": len(rows),
        "fts_hits": rows[0]["fts_hits"] if rows else 0,
        "qdrant_hits": rows[0]["qdrant_hits"] if rows else 0,
    }


def overhead(
    store,
    con: duckdb.DuckDBPyConnection,
    text_collection: str,
    dense_collection: str,
    pairs: list[tuple[str, str]],
    query_vectors: dict,
    *,
    limit: int = PROFILE["cutoff"],
    warmup: int = 10,
    repeats: int = 3,
) -> dict:
    """Per-query latency for REST and extension on the same query set."""
    started = time.perf_counter()
    rest_text = _rest_latencies(
        store, text_collection, pairs, query_vectors, limit, warmup, repeats, kind="text"
    )
    rest_dense = _rest_latencies(
        store, dense_collection, pairs, query_vectors, limit, warmup, repeats, kind="dense"
    )
    ext_text = _ext_latencies(
        con, text_collection, pairs, query_vectors, limit, warmup, repeats, kind="text"
    )
    ext_dense = _ext_latencies(
        con, dense_collection, pairs, query_vectors, limit, warmup, repeats, kind="dense"
    )
    return {
        "queries": len(pairs),
        "warmup": warmup,
        "repeats": repeats,
        "limit": limit,
        "payload": "full payload through REST and extension",
        "elapsed_seconds": time.perf_counter() - started,
        "single_query": [
            _summary("python_rest", "text", rest_text, len(pairs)),
            _summary("rust_grpc_sql", "text", ext_text, len(pairs)),
            _summary("python_rest", "dense", rest_dense, len(pairs)),
            _summary("rust_grpc_sql", "dense", ext_dense, len(pairs)),
        ],
    }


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


def ranked_map(rows: list[dict], limit: int = PROFILE["cutoff"]) -> dict[str, list[str]]:
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["query_id"], []).append(row)
    out = {}
    for query_id, found in grouped.items():
        found.sort(key=lambda row: (-row["score"], row["doc_id"]))
        out[query_id] = [row["doc_id"] for row in found[:limit]]
    return out


def query_latency_total(rows: list[dict]) -> float:
    seen: dict[str, float] = {}
    for row in rows:
        seen.setdefault(row["query_id"], float(row.get("latency_ms") or 0.0))
    return sum(seen.values())


def batch_status() -> dict:
    return {
        "status": "pending",
        "reason": (
            "qdrant_batch is missing from the loaded extension build. The batch "
            "table is not measured; the single-query table is not a batch result."
        ),
    }


def _rest_latencies(
    store, collection, pairs, query_vectors, limit, warmup, repeats, *, kind
) -> list[float]:
    for query_id, text in pairs[:warmup]:
        _rest_query(store, collection, query_id, text, query_vectors, limit, kind)
    values = []
    for _repeat in range(repeats):
        for query_id, text in pairs:
            started = time.perf_counter()
            _rest_query(store, collection, query_id, text, query_vectors, limit, kind)
            values.append((time.perf_counter() - started) * 1000)
    return values


def _rest_query(store, collection, query_id, text, query_vectors, limit, kind):
    if kind == "text":
        store.search_text(
            collection,
            "text",
            text,
            limit,
            PROFILE["bm25_k"],
            PROFILE["bm25_b"],
        )
    else:
        store.search_dense(
            collection,
            "dense",
            query_vectors[query_id].tolist(),
            limit,
            DENSE["hnsw_ef"],
        )


def _ext_latencies(
    con, collection, pairs, query_vectors, limit, warmup, repeats, *, kind
) -> list[float]:
    if kind == "text":
        text_rows(con, collection, pairs[:warmup], split="test", warmup=0, limit=limit)
        sql = (
            "SELECT id, score, payload FROM qdrant_text(?, ?, 'text', ?, '', "
            "'NaN'::DOUBLE, '', url := '', api_key := '', timeout_secs := 0, "
            "k := ?, b := ?)"
        )
    else:
        dense_rows(
            con,
            collection,
            pairs[:warmup],
            query_vectors,
            split="test",
            warmup=0,
            limit=limit,
            payload_fields="",
            hnsw_ef=DENSE["hnsw_ef"],
        )
        sql = (
            "SELECT id, score, payload FROM qdrant_query(?, ?::DOUBLE[], ?, '', "
            "'dense', 'NaN'::DOUBLE, '', url := '', api_key := '', timeout_secs := 0, "
            f"hnsw_ef := {int(DENSE['hnsw_ef'])})"
        )
    values = []
    for _repeat in range(repeats):
        for query_id, text in pairs:
            if kind == "text":
                query_args = [
                    collection,
                    text,
                    limit,
                    PROFILE["bm25_k"],
                    PROFILE["bm25_b"],
                ]
            else:
                query_args = [collection, query_vectors[query_id].tolist(), limit]
            started = time.perf_counter()
            con.execute(sql, query_args).fetchall()
            values.append((time.perf_counter() - started) * 1000)
    return values


def version_facts(path: str | Path, extension_repo: str | Path | None = None) -> dict:
    binary = Path(path)
    facts = {
        "path": repo_path(binary),
        "exists": binary.is_file(),
        "bytes": binary.stat().st_size if binary.is_file() else None,
        "mtime": binary.stat().st_mtime if binary.is_file() else None,
        "sha256": _sha256(binary) if binary.is_file() else None,
        "build_commit": _extension_version(binary) if binary.is_file() else None,
        "repo_head": _git_head(extension_repo) if extension_repo else None,
    }
    return facts


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extension_version(path: Path) -> str | None:
    """Read the binary's FIELD4 version from DuckDB, not from the repo."""
    try:
        con = duckdb.connect(config={"allow_unsigned_extensions": "true"})
        try:
            con.execute(f"LOAD '{_literal(str(path))}'")
            row = con.execute(
                "SELECT extension_version FROM duckdb_extensions() "
                "WHERE extension_name = 'qdrant'"
            ).fetchone()
        finally:
            con.close()
    except Exception:
        return None
    return row[0] if row and row[0] else None


def _git_head(repo: str | Path | None) -> str | None:
    if repo is None:
        return None
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _literal(text: str) -> str:
    return text.replace("'", "''")
