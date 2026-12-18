"""Attach optional extension arm, filtered hybrid, transport and load probes.

This reuses the committed FiQA collections, cached embeddings and existing
rankings. It does not rerun the original quality arms. It re-scores the union
of rankings in DuckDB, rebuilds the aggregate Parquet tables and regenerates
the report.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import duckdb

from hybrid_lake import fiqa, filtered, native
from hybrid_lake.corpus import load
from hybrid_lake.duck_arm import connect, score_metrics, write_rankings
from hybrid_lake.meta import ROOT, machine, utc_now, versions, versions_match
from hybrid_lake.profile import COLLECTIONS, DENSE, FUSION
from hybrid_lake.qdrant_arm import QdrantStore
from hybrid_lake.report import write_report
from hybrid_lake.scoring import assign_ranks

RESULTS = ROOT / "results" / "fiqa"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qdrant", default="http://127.0.0.1:6335")
    parser.add_argument("--extension", default=None)
    parser.add_argument("--ext-grpc-url", default="http://127.0.0.1:6338")
    parser.add_argument("--extension-repo", default=None)
    parser.add_argument("--grpc-port", type=int, default=6338)
    args = parser.parse_args(argv)
    payload = run(
        qdrant_url=args.qdrant,
        extension=args.extension,
        ext_grpc_url=args.ext_grpc_url,
        extension_repo=args.extension_repo,
        grpc_port=args.grpc_port,
    )
    print(payload["report_path"])


def run(
    *,
    qdrant_url: str,
    extension: str | None,
    ext_grpc_url: str = "http://127.0.0.1:6338",
    extension_repo: str | None = None,
    grpc_port: int = 6338,
) -> dict:
    run_path = RESULTS / "run.json"
    payload = json.loads(run_path.read_text())
    expected_versions = payload["meta"]["versions"]
    store = QdrantStore(qdrant_url)
    if not store.ready():
        raise SystemExit(f"Qdrant is not ready at {qdrant_url}")
    qdrant_version = store.version()
    current_versions = versions(qdrant_version, store.commit())
    if current_versions != expected_versions:
        raise SystemExit(
            "Qdrant versions do not match results/fiqa/run.json; rerun the main "
            "benchmark instead of attaching to a different server."
        )

    corpus = load("fiqa")
    docs, queries, qrels, _paths, split_ids, _meta = fiqa._prepare(
        corpus, max_docs=None, max_queries=None
    )
    query_by_id = {row["query_id"]: row for row in queries}
    pairs = fiqa._pairs(split_ids["test"], query_by_id)
    query_vectors_array = _load_vectors("dense_queries.npy", len(queries))
    doc_vectors = _load_vectors("dense_docs.npy", len(docs))
    query_vector = {
        row["query_id"]: query_vectors_array[index]
        for index, row in enumerate(queries)
    }

    rankings = _load_rankings()
    configs = {row["arm"]: row.get("config", {}) for row in payload["arms"]}
    builds = [row for row in payload["builds"]]
    judge = fiqa.Judge(qrels)
    aligned_con = connect(
        RESULTS / "duckdb_aligned.duckdb",
        config={"allow_unsigned_extensions": "true"} if extension else None,
    )

    extension_armed = False
    extension_result = payload.get("extension") or {}
    text_single: list[dict] = []
    dense_single: list[dict] = []
    if extension:
        extension_arms = {
            "ext_qdrant_text",
            "ext_qdrant_dense",
            "duckdb_fts_qdrant_rrf",
        }
        rankings = [row for row in rankings if row["arm"] not in extension_arms]
        extension_result = fiqa._run_extension(
            store,
            aligned_con,
            extension,
            ext_grpc_url,
            extension_repo=extension_repo,
            split_ids=split_ids,
            query_by_id=query_by_id,
            query_vector=query_vector,
            rankings=rankings,
            judge=judge,
            configs=configs,
        )
        if extension_result["status"] == "ok":
            extension_armed = True
            rows = extension_result.pop("rows")
            text_single = [row for row in rows if row["arm"] == "ext_qdrant_text"]
            dense_single = [row for row in rows if row["arm"] == "ext_qdrant_dense"]
            rankings.extend(rows)

    # Filtered hybrid arm on the same judge.
    selected_query = (payload.get("fusion") or {}).get("selected", {}).get("query") or {
        "rrf": {"k": FUSION["rrf_default_k"]}
    }
    rankings = [row for row in rankings if row["arm"] not in filtered.FILTERED_ARMS]
    builds = [row for row in builds if row["collection"] != COLLECTIONS["fiqa_filtered"]]
    filtered_meta, filtered_rows, filtered_build, filtered_configs, _ = filtered.run(
        store,
        docs,
        doc_vectors,
        pairs,
        query_vector,
        qrels=qrels,
        test_query_ids=set(split_ids["test"]),
        limit=fiqa.CUTOFF,
        prefetch=FUSION["prefetch_limit"],
        fusion_query=selected_query,
    )
    rankings.extend(filtered_rows)
    configs.update(filtered_configs)
    builds.append(filtered_build)
    payload["filtered"] = filtered_meta

    # Native gRPC overhead plus the three-path transport comparison.
    grpc_rows = native.grpc_overhead_rows(
        pairs,
        query_vector,
        url=qdrant_url,
        grpc_port=grpc_port,
        text_collection=COLLECTIONS["fiqa_text"],
        dense_collection=COLLECTIONS["fiqa_dense"],
        limit=fiqa.CUTOFF,
        warmup=10,
        repeats=3,
    )
    single_rows: list[dict] = []
    if extension_armed:
        single_rows = list(extension_result["overhead"]["single_query"])
        single_rows.extend(grpc_rows)
        extension_result["overhead"]["single_query"] = single_rows
        payload["extension"] = extension_result
    else:
        single_rows = list(grpc_rows)

    if not text_single:
        text_single = [row for row in rankings if row["arm"] == "qdrant_text" and row["split"] == "test"]
    if not dense_single:
        dense_single = [row for row in rankings if row["arm"] == "qdrant_dense" and row["split"] == "test"]
    batch = native.batch_baselines(
        store,
        url=qdrant_url,
        grpc_port=grpc_port,
        text_collection=COLLECTIONS["fiqa_text"],
        dense_collection=COLLECTIONS["fiqa_dense"],
        pairs=pairs,
        query_vector=query_vector,
        single_rows={"text": text_single, "dense": dense_single},
        limit=fiqa.CUTOFF,
    )
    if extension_armed and extension_result.get("batch", {}).get("status") == "ok":
        for mode in ("text", "dense"):
            extension_batch = extension_result["batch"][mode]
            batch[mode]["rust_grpc_sql"] = {
                "queries": extension_batch["queries"],
                "rows": extension_batch["rows"],
                "calls": extension_batch["calls"],
                "total_ms": extension_batch["total_ms"],
                "per_query_ms": extension_batch["per_query_ms"],
                "matches_single": extension_batch["matches_single"],
                "server_evidence": extension_batch.get("server_evidence"),
            }
    concurrency = native.concurrency_probe(
        url=qdrant_url,
        text_collection=COLLECTIONS["fiqa_text"],
        dense_collection=COLLECTIONS["fiqa_dense"],
        hybrid_collection=COLLECTIONS["fiqa_hybrid"],
        pairs=pairs,
        query_vector=query_vector,
        clients=(1, 4, 16),
        queries_per_client=30,
        warmup=5,
        limit=fiqa.CUTOFF,
    )
    writes = native.write_load_probe(store, docs, doc_vectors)
    payload["transport"] = {
        "generated_at": utc_now(),
        "machine": machine(),
        "python_client": {
            "package": "qdrant-client",
            "version": native.client_version(),
            "grpc_port": grpc_port,
        },
        "measurement": "end_to_end",
        "warmup": 10,
        "repeats": 3,
        "limit": fiqa.CUTOFF,
        "note": (
            "Single-query rows include request construction, client parsing, RPC "
            "and row materialization; no phase split is claimed. All three paths "
            "use the same collection, limit 10 and full payload."
        ),
        "single_query": single_rows,
        "batch": batch,
        "concurrency": concurrency,
        "write_load": writes,
    }

    rankings = assign_ranks(rankings)
    write_rankings(aligned_con, rankings)
    metrics = score_metrics(aligned_con, fiqa.CUTOFF)
    fiqa._check_metrics(metrics, rankings, qrels)
    aligned_con.execute(
        f"COPY rankings TO '{RESULTS / 'rankings.parquet'}' (FORMAT parquet)"
    )
    aligned_con.execute(
        f"COPY metrics TO '{RESULTS / 'metrics.parquet'}' (FORMAT parquet)"
    )
    aligned_con.close()

    arm_stats = fiqa._arm_stats(metrics, rankings, builds, configs)
    fiqa._write_parquet_tables(arm_stats, builds)
    payload["arms"] = arm_stats
    payload["builds"] = builds
    payload.setdefault("meta", {})["addons_generated_at"] = utc_now()
    payload["report_path"] = fiqa.repo_path(
        write_report(payload, ROOT / "results" / "fiqa-report.md")
    )
    run_path.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def _load_vectors(name: str, count: int) -> np.ndarray:
    path = fiqa.DATA / "fiqa" / name
    if not path.exists():
        raise SystemExit(f"Missing cached embedding file: {path}")
    vectors = np.load(path)
    if vectors.shape[0] != count:
        raise SystemExit(
            f"Embedding cache {path} has {vectors.shape[0]} rows, expected {count}."
        )
    return vectors


def _load_rankings() -> list[dict]:
    con = duckdb.connect()
    try:
        rows = con.execute(
            """
            SELECT arm, split, query_id, doc_id, rank, score, latency_ms
            FROM read_parquet(?)
            """,
            [str(RESULTS / "rankings.parquet")],
        ).fetchall()
    finally:
        con.close()
    columns = ("arm", "split", "query_id", "doc_id", "rank", "score", "latency_ms")
    return [dict(zip(columns, row)) for row in rows]


if __name__ == "__main__":
    main()
