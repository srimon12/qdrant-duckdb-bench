"""FiQA-2018 bench: DuckDB FTS, the four Qdrant arms, and fusion.

The judge is DuckDB. Every arm returns ranking rows. Metrics are computed once
in SQL and cross-checked in Python. Fusion is selected on a dev split and
reported on the held-out test split.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import numpy as np

from hybrid_lake import duckdb_vss, exact
from hybrid_lake.corpus import Corpus, load, split_queries
from hybrid_lake.dense import embed_texts
from hybrid_lake.duck_arm import (
    CREATE_FTS,
    CREATE_FTS_DEFAULT,
    ROOT,
    avgdl,
    build_fts,
    connect,
    db_bytes,
    load_jsonl,
    score_metrics,
    search_fts,
    tokenize,
    write_rankings,
)
from hybrid_lake.meta import (
    duckdb_version,
    machine,
    repo_path,
    utc_now,
    versions,
    versions_match,
)
from hybrid_lake.profile import COLLECTIONS, DENSE, FUSION, TEXT_PROFILES
from hybrid_lake.qdrant_arm import QdrantStore, request_delta
from hybrid_lake.scoring import (
    assign_ranks,
    bootstrap_mean_ci,
    mrr_at_k,
    ndcg_at_k,
    paired_bootstrap,
    percentile,
    recall_at_k,
)
from hybrid_lake.token_diff import summarize

DATA = ROOT / "data"
RESULTS = ROOT / "results" / "fiqa"
CUTOFF = 10
FUSION_DEPTH = 20


class Judge:
    """Grades live once; every selection and report reads them from here."""

    def __init__(self, qrels: list[dict], k: int = CUTOFF):
        self.k = k
        self.grades: dict[str, dict[str, float]] = {}
        for row in qrels:
            self.grades.setdefault(row["query_id"], {})[row["doc_id"]] = float(
                row["grade"]
            )

    def per_query(self, rankings: list[dict], arm: str, split: str) -> dict[str, float]:
        out = {}
        for query_id, group in _group(rankings, arm, split).items():
            group.sort(key=lambda row: (-row["score"], row["doc_id"]))
            value = ndcg_at_k(
                [row["doc_id"] for row in group[: self.k]],
                self.grades.get(query_id, {}),
                self.k,
            )
            if value is not None:
                out[query_id] = value
        return out

    def ndcg(self, rankings: list[dict], arm: str, split: str) -> float | None:
        values = self.per_query(rankings, arm, split)
        return sum(values.values()) / len(values) if values else None

    def summary(self, rankings: list[dict], arm: str, split: str) -> dict:
        ndcg = []
        recall = []
        mrr = []
        for query_id, group in _group(rankings, arm, split).items():
            group.sort(key=lambda row: (-row["score"], row["doc_id"]))
            doc_ids = [row["doc_id"] for row in group[: self.k]]
            value = ndcg_at_k(doc_ids, self.grades.get(query_id, {}), self.k)
            if value is None:
                continue
            ndcg.append(value)
            recall.append(recall_at_k(doc_ids, self.grades.get(query_id, {}), self.k))
            mrr.append(mrr_at_k(doc_ids, self.grades.get(query_id, {}), self.k))
        return {
            "n_queries": len(ndcg),
            "ndcg": sum(ndcg) / len(ndcg) if ndcg else None,
            "recall": sum(recall) / len(recall) if recall else None,
            "mrr": sum(mrr) / len(mrr) if mrr else None,
        }


def _group(rankings: list[dict], arm: str, split: str) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in rankings:
        if row["arm"] == arm and row["split"] == split:
            grouped.setdefault(row["query_id"], []).append(row)
    return grouped


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description="FiQA-2018 hybrid bench")
    parser.add_argument("--qdrant", default="http://127.0.0.1:6335")
    parser.add_argument("--corpus", default="fiqa")
    parser.add_argument("--max-docs", type=int)
    parser.add_argument("--max-queries", type=int)
    parser.add_argument("--rebuild-embeddings", action="store_true")
    parser.add_argument(
        "--extension",
        default=None,
        help="Optional path to a built .duckdb_extension; omit for the standalone benchmark.",
    )
    parser.add_argument("--ext-grpc-url", default="http://127.0.0.1:6338")
    parser.add_argument(
        "--extension-repo",
        default=None,
        help="Optional source checkout for extension provenance; never auto-discovered.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    payload = run(
        qdrant_url=args.qdrant,
        corpus_name=args.corpus,
        max_docs=args.max_docs,
        max_queries=args.max_queries,
        rebuild_embeddings=args.rebuild_embeddings,
        extension=args.extension,
        ext_grpc_url=args.ext_grpc_url,
        extension_repo=args.extension_repo,
    )
    print(payload["report_path"])


def run(
    qdrant_url: str,
    corpus_name: str = "fiqa",
    *,
    max_docs: int | None = None,
    max_queries: int | None = None,
    rebuild_embeddings: bool = False,
    extension: str | None = None,
    ext_grpc_url: str = "http://127.0.0.1:6338",
    extension_repo: str | None = None,
) -> dict:
    RESULTS.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    corpus = load(corpus_name)
    docs, queries, qrels, paths, split_ids, corpus_meta = _prepare(
        corpus, max_docs=max_docs, max_queries=max_queries
    )
    _log(
        f"{corpus_name}: docs={len(docs)} judged_queries={corpus_meta['judged_queries']} "
        f"dev={len(split_ids['dev'])} test={len(split_ids['test'])}"
    )

    store = QdrantStore(qdrant_url)
    if not store.ready():
        raise SystemExit(f"Qdrant is not ready at {qdrant_url}. Run `make up` and retry.")
    qdrant_version = store.version()

    aligned_path = RESULTS / "duckdb_aligned.duckdb"
    default_path = RESULTS / "duckdb_default.duckdb"
    _log("building DuckDB FTS arms")
    aligned_con, aligned_build = _build_duckdb(
        aligned_path,
        paths,
        len(docs),
        CREATE_FTS,
        "aligned",
        config={"allow_unsigned_extensions": "true"} if extension else None,
    )
    default_con, default_build = _build_duckdb(
        default_path, paths, len(docs), CREATE_FTS_DEFAULT, "default"
    )
    avgdl_aligned = avgdl(aligned_con)
    avgdl_default = avgdl(default_con)
    _log(f"avgdl aligned={avgdl_aligned:.3f} default={avgdl_default:.3f}")

    _log("embedding documents")
    doc_vectors, doc_embed = _embed_documents(
        docs, corpus_name, max_docs=max_docs, rebuild=rebuild_embeddings
    )
    _log("embedding queries")
    query_vectors, query_embed = _embed_queries(
        queries, corpus_name, max_docs=max_docs, rebuild=rebuild_embeddings
    )
    query_vector = {row["query_id"]: query_vectors[index] for index, row in enumerate(queries)}

    _log("building Qdrant collections")
    qdrant_builds = _build_qdrant(
        store,
        docs,
        doc_vectors,
        avgdl_default=avgdl_default,
        avgdl_aligned=avgdl_aligned,
    )
    _log("building DuckDB VSS collection")
    vss_path = RESULTS / "duckdb_vss.duckdb"
    vss_started = time.perf_counter()
    vss_con, vss_build = duckdb_vss.build(vss_path, docs, doc_vectors)
    _log(f"DuckDB VSS built in {time.perf_counter() - vss_started:.1f}s")
    builds = [aligned_build, default_build, vss_build, *qdrant_builds.values()]

    _log("running arms")
    arms_started = time.perf_counter()
    judge = Judge(qrels)
    rankings, configs, fusion = _run_arms(
        store,
        aligned_con,
        default_con,
        vss_con,
        split_ids,
        {row["query_id"]: row for row in queries},
        query_vector,
        judge=judge,
        avgdl_default=avgdl_default,
        avgdl_aligned=avgdl_aligned,
    )
    rankings = assign_ranks(rankings)
    _log(f"arms finished in {time.perf_counter() - arms_started:.1f}s")
    _log("dense recall against exact cosine top-10")
    exact_started = time.perf_counter()
    exact_recall = exact.dense_recall(
        doc_vectors,
        [row["doc_id"] for row in docs],
        query_vector,
        rankings,
        query_ids=split_ids["test"],
    )
    _log(f"exact recall finished in {time.perf_counter() - exact_started:.1f}s")
    _log("running extension transport arms")
    extension_started = time.perf_counter()
    extension = _run_extension(
        store,
        aligned_con,
        extension,
        ext_grpc_url,
        extension_repo=extension_repo,
        split_ids=split_ids,
        query_by_id={row["query_id"]: row for row in queries},
        query_vector=query_vector,
        rankings=rankings,
        judge=judge,
        configs=configs,
    )
    if extension["status"] == "ok":
        rankings = assign_ranks(rankings + extension.pop("rows"))
    _log(f"extension arms finished in {time.perf_counter() - extension_started:.1f}s")
    stack_comparison = _stack_comparison(rankings, judge)
    vss_con.close()
    duckdb_vss.finalize(vss_build, vss_path)

    _log("scoring in DuckDB")
    write_rankings(aligned_con, rankings)
    metrics = score_metrics(aligned_con, CUTOFF)
    _check_metrics(metrics, rankings, qrels)
    RESULTS.mkdir(parents=True, exist_ok=True)
    aligned_con.execute(f"COPY rankings TO '{RESULTS / 'rankings.parquet'}' (FORMAT parquet)")
    aligned_con.execute(f"COPY metrics TO '{RESULTS / 'metrics.parquet'}' (FORMAT parquet)")
    aligned_con.close()
    default_con.close()

    _finalize_build_bytes(builds, aligned_path, default_path, len(docs))
    arm_stats = _arm_stats(metrics, rankings, builds, configs)
    _write_parquet_tables(arm_stats, builds)

    token_diff = _token_diff(docs, aligned_path, default_path)

    payload = {
        "meta": {
            "corpus": corpus_name,
            "generated_at": utc_now(),
            "machine": machine(),
            "versions": versions(qdrant_version, store.commit()),
            "counts": corpus_meta,
            "dense": {
                "model": DENSE["model"],
                "dim": DENSE["dim"],
                "documents": doc_embed,
                "queries": query_embed,
            },
            "bm25": {"k": 1.2, "b": 0.75, "avgdl_aligned": avgdl_aligned, "avgdl_default": avgdl_default},
            "profiles": TEXT_PROFILES,
            "fusion": FUSION,
            "smoke": bool(max_docs or max_queries),
            "max_docs": max_docs,
            "max_queries": max_queries,
        },
        "builds": builds,
        "arms": arm_stats,
        "fusion": fusion,
        "stack_comparison": stack_comparison,
        "exact_recall": exact_recall,
        "extension": extension,
        "score_scale": _score_scale(rankings),
        "token_diff": token_diff,
        "timing": {"total_seconds": time.perf_counter() - started},
        "caveats": _caveats(),
    }
    for key, filename in (
        ("scaling", "scaling.json"),
        ("tenants", "tenants.json"),
        ("qdrant_probes", "qdrant-1.20.4.json"),
    ):
        path = RESULTS / filename
        if path.exists():
            sidecar = json.loads(path.read_text())
            if versions_match(payload, sidecar):
                payload[key] = sidecar
    payload["report_path"] = repo_path(_write_report(payload))
    (RESULTS / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    _log(f"wrote {payload['report_path']} in {payload['timing']['total_seconds']:.1f}s")
    return payload


def _prepare(
    corpus: Corpus,
    *,
    max_docs: int | None,
    max_queries: int | None,
) -> tuple[list[dict], list[dict], list[dict], dict[str, Path], dict[str, list[str]], dict]:
    docs = corpus.docs[:max_docs] if max_docs else corpus.docs
    doc_ids = {row["doc_id"] for row in docs}
    qrels = [row for row in corpus.qrels if row["doc_id"] in doc_ids]
    filtered = Corpus(corpus.name, docs, corpus.queries, qrels, corpus.manifest)
    split_ids = split_queries(filtered, FUSION["dev_fraction"])
    if max_queries:
        split_ids = {
            split: ids[:max_queries] for split, ids in split_ids.items()
        }
    if max_docs or max_queries:
        paths = _write_smoke_paths(corpus.name, docs, corpus.queries, qrels)
    else:
        paths = {
            name: DATA / corpus.name / f"{name}.jsonl"
            for name in ("docs", "queries", "qrels")
        }
    judged = {row["query_id"] for row in qrels if row["grade"] > 0}
    meta = {
        "docs": len(docs),
        "queries": len(corpus.queries),
        "qrels": len(qrels),
        "judged_queries": len(judged),
        "dev_queries": len(split_ids["dev"]),
        "test_queries": len(split_ids["test"]),
        "dropped_qrels": corpus.manifest.get("dropped_qrels", 0),
    }
    return docs, corpus.queries, qrels, paths, split_ids, meta


def _write_smoke_paths(
    name: str,
    docs: list[dict],
    queries: list[dict],
    qrels: list[dict],
) -> dict[str, Path]:
    out = RESULTS / "_smoke"
    out.mkdir(parents=True, exist_ok=True)
    for filename, rows in (
        ("docs.jsonl", docs),
        ("queries.jsonl", queries),
        ("qrels.jsonl", qrels),
    ):
        path = out / filename
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"docs": out / "docs.jsonl", "queries": out / "queries.jsonl", "qrels": out / "qrels.jsonl"}


def _build_duckdb(
    path: Path,
    paths: dict[str, Path],
    points: int,
    script: str,
    profile: str,
    config: dict | None = None,
) -> tuple:
    path.unlink(missing_ok=True)
    con = connect(path, config=config)
    load_started = time.perf_counter()
    load_jsonl(con, "docs", paths["docs"], "{doc_id: 'VARCHAR', text: 'VARCHAR'}")
    load_jsonl(con, "queries", paths["queries"], "{query_id: 'VARCHAR', text: 'VARCHAR'}")
    load_jsonl(
        con, "qrels", paths["qrels"], "{query_id: 'VARCHAR', doc_id: 'VARCHAR', grade: 'INTEGER'}"
    )
    load_seconds = time.perf_counter() - load_started
    fts_seconds = build_fts(con, script)
    return con, {
        "collection": path.stem,
        "kind": "duckdb_fts",
        "points": points,
        "build_seconds": load_seconds + fts_seconds,
        "load_seconds": load_seconds,
        "fts_seconds": fts_seconds,
        "text_profile": profile,
    }


def _embed_documents(
    docs: list[dict],
    corpus_name: str,
    *,
    max_docs: int | None,
    rebuild: bool,
) -> tuple[np.ndarray, dict]:
    cache = DATA / corpus_name / ("dense_docs.npy" if not max_docs else f"dense_docs_{max_docs}.npy")
    if rebuild:
        cache.unlink(missing_ok=True)
        cache.with_suffix(".json").unlink(missing_ok=True)
    return embed_texts([row["text"] for row in docs], cache_path=cache)


def _embed_queries(
    queries: list[dict],
    corpus_name: str,
    *,
    max_docs: int | None,
    rebuild: bool,
) -> tuple[np.ndarray, dict]:
    cache = DATA / corpus_name / "dense_queries.npy"
    if rebuild:
        cache.unlink(missing_ok=True)
        cache.with_suffix(".json").unlink(missing_ok=True)
    return embed_texts([row["text"] for row in queries], cache_path=cache)


def _build_qdrant(
    store: QdrantStore,
    docs: list[dict],
    doc_vectors: np.ndarray,
    *,
    avgdl_default: float,
    avgdl_aligned: float,
) -> dict[str, dict]:
    aligned = TEXT_PROFILES["aligned"]["qdrant"]
    sparse_aligned = {
        "avg_len": avgdl_aligned,
        "stemmer": {"type": "none"},
        "stopwords": {},
        "ascii_folding": True,
    }
    sparse_avg = {"avg_len": avgdl_default}
    builds = {}

    builds["fiqa_text"] = _timed_collection(
        store,
        COLLECTIONS["fiqa_text"],
        _text_points(docs),
        dense_dim=4,
        sparse_vectors=None,
        text_profile=aligned,
        hnsw_m=0,
        kind="qdrant_text",
        text_profile_name="aligned",
    )
    builds["fiqa_sparse_default"] = _timed_collection(
        store,
        COLLECTIONS["fiqa_sparse_default"],
        _sparse_points(docs, options=None),
        dense_dim=None,
        sparse_vectors=["sparse"],
        text_profile=None,
        hnsw_m=None,
        kind="qdrant_sparse",
        sparse_options=None,
    )
    builds["fiqa_sparse_avg"] = _timed_collection(
        store,
        COLLECTIONS["fiqa_sparse_avg"],
        _sparse_points(docs, options=sparse_avg),
        dense_dim=None,
        sparse_vectors=["sparse"],
        text_profile=None,
        hnsw_m=None,
        kind="qdrant_sparse",
        sparse_options=sparse_avg,
    )
    builds["fiqa_sparse_aligned"] = _timed_collection(
        store,
        COLLECTIONS["fiqa_sparse_aligned"],
        _sparse_points(docs, options=sparse_aligned),
        dense_dim=None,
        sparse_vectors=["sparse"],
        text_profile=None,
        hnsw_m=None,
        kind="qdrant_sparse",
        sparse_options=sparse_aligned,
    )
    builds["fiqa_dense"] = _timed_collection(
        store,
        COLLECTIONS["fiqa_dense"],
        _dense_points(docs, doc_vectors),
        dense_dim=DENSE["dim"],
        sparse_vectors=None,
        text_profile=None,
        hnsw_m=DENSE["hnsw_m"],
        kind="qdrant_dense",
    )
    builds["fiqa_hybrid"] = _timed_collection(
        store,
        COLLECTIONS["fiqa_hybrid"],
        _hybrid_points(docs, doc_vectors),
        dense_dim=DENSE["dim"],
        sparse_vectors=["sparse"],
        text_profile=aligned,
        hnsw_m=DENSE["hnsw_m"],
        kind="qdrant_hybrid",
        text_profile_name="aligned",
    )
    return builds


def _timed_collection(
    store: QdrantStore,
    collection: str,
    points,
    *,
    dense_dim: int | None,
    sparse_vectors: list[str] | None,
    text_profile: dict | None,
    hnsw_m: int | None,
    kind: str,
    text_profile_name: str | None = None,
    sparse_options: dict | None = None,
) -> dict:
    started = time.perf_counter()
    dense_optimizer = dense_dim == DENSE["dim"]
    create_seconds = store.create_collection(
        collection,
        dense_dim=dense_dim,
        hnsw_m=hnsw_m or 0,
        hnsw_ef_construct=DENSE["hnsw_ef_construct"],
        sparse_vectors=sparse_vectors,
        default_segment_number=1 if dense_optimizer else None,
        indexing_threshold=100 if dense_optimizer else None,
    )
    index_seconds = (
        store.create_text_index(collection, text_profile) if text_profile else 0.0
    )
    upsert_seconds = store.upsert(collection, list(points))
    green_seconds = store.wait_green(collection)
    indexed_seconds = store.wait_indexed(collection) if dense_optimizer else 0.0
    stats = store.stats(collection)
    # One source for the table: a REST snapshot. `docker du` needs a container
    # name and a Docker host, so it is not portable and is not used here.
    disk = store.snapshot_bytes(collection)
    points_count = int(stats.get("points_count") or 0)
    build_seconds = time.perf_counter() - started
    _log(f"  {collection} built in {build_seconds:.1f}s, {points_count} points")
    return {
        "collection": collection,
        "kind": kind,
        "points": points_count,
        "build_seconds": build_seconds,
        "create_seconds": create_seconds,
        "index_seconds": index_seconds,
        "upsert_seconds": upsert_seconds,
        "green_seconds": green_seconds,
        "indexed_seconds": indexed_seconds,
        "bytes_total": disk,
        "bytes_per_point": (disk / points_count) if disk is not None and points_count else None,
        "bytes_source": "snapshot" if disk is not None else None,
        "text_profile": text_profile_name,
        "sparse_options": sparse_options,
        "dense_model": DENSE["model"] if dense_dim == DENSE["dim"] else None,
        "dim": dense_dim,
        "hnsw_m": hnsw_m,
        "segments": stats.get("segments_count"),
    }


def _text_points(docs: list[dict]):
    for index, doc in enumerate(docs, start=1):
        yield {
            "id": index,
            "vector": {"dense": [1.0, 0.0, 0.0, 0.0]},
            "payload": {"doc_id": doc["doc_id"], "text": doc["text"]},
        }


def _sparse_points(docs: list[dict], *, options: dict | None):
    for index, doc in enumerate(docs, start=1):
        sparse: dict = {"text": doc["text"], "model": "qdrant/bm25"}
        if options:
            sparse["options"] = options
        yield {
            "id": index,
            "vector": {"sparse": sparse},
            "payload": {"doc_id": doc["doc_id"], "text": doc["text"]},
        }


def _dense_points(docs: list[dict], vectors: np.ndarray):
    for index, doc in enumerate(docs, start=1):
        yield {
            "id": index,
            "vector": {"dense": vectors[index - 1].tolist()},
            "payload": {"doc_id": doc["doc_id"], "text": doc["text"]},
        }


def _hybrid_points(docs: list[dict], vectors: np.ndarray):
    for index, doc in enumerate(docs, start=1):
        yield {
            "id": index,
            "vector": {
                "dense": vectors[index - 1].tolist(),
                "sparse": {"text": doc["text"], "model": "qdrant/bm25"},
            },
            "payload": {"doc_id": doc["doc_id"], "text": doc["text"]},
        }


def _run_arms(
    store: QdrantStore,
    aligned_con,
    default_con,
    vss_con,
    split_ids: dict[str, list[str]],
    query_by_id: dict[str, dict],
    query_vector: dict[str, np.ndarray],
    *,
    judge: Judge,
    avgdl_default: float,
    avgdl_aligned: float,
) -> tuple[list[dict], dict[str, dict], dict]:
    rankings: list[dict] = []
    configs: dict[str, dict] = {}
    sparse_aligned = {
        "avg_len": avgdl_aligned,
        "stemmer": {"type": "none"},
        "stopwords": {},
        "ascii_folding": True,
    }
    sparse_avg = {"avg_len": avgdl_default}

    for arm, con, profile in (
        ("duckdb_fts_aligned", aligned_con, "aligned"),
        ("duckdb_fts_default", default_con, "default"),
    ):
        configs[arm] = {"kind": "duckdb_fts", "text_profile": profile}
        for split in ("dev", "test"):
            rankings.extend(
                _duckdb_rows(con, arm, split, _pairs(split_ids[split], query_by_id))
            )

    configs["duckdb_vss"] = {
        "kind": "duckdb_vss",
        "collection": "duckdb_vss",
        "metric": "cosine",
        "M": DENSE["hnsw_m"],
        "ef_construction": DENSE["hnsw_ef_construct"],
        "ef_search": DENSE["hnsw_ef"],
    }
    configs["duckdb_hybrid_rrf"] = {
        "kind": "duckdb_hybrid_rrf",
        "collection": "duckdb_vss",
        "prefetch": FUSION["prefetch_limit"],
        "rrf_k": FUSION["rrf_default_k"],
    }
    for split in ("dev", "test"):
        pairs = _pairs(split_ids[split], query_by_id)
        rankings.extend(
            duckdb_vss.search_dense(
                vss_con, pairs, query_vector, split=split, limit=CUTOFF
            )
        )
        rankings.extend(
            duckdb_vss.search_hybrid(
                vss_con,
                pairs,
                query_vector,
                split=split,
                limit=FUSION_DEPTH,
                prefetch=FUSION["prefetch_limit"],
            )
        )

    singles = [
        ("qdrant_text", "text", COLLECTIONS["fiqa_text"], None),
        ("qdrant_sparse_default_256", "sparse", COLLECTIONS["fiqa_sparse_default"], None),
        ("qdrant_sparse_avg", "sparse", COLLECTIONS["fiqa_sparse_avg"], sparse_avg),
        ("qdrant_sparse_aligned", "sparse", COLLECTIONS["fiqa_sparse_aligned"], sparse_aligned),
        ("qdrant_dense", "dense", COLLECTIONS["fiqa_dense"], None),
    ]
    for arm, kind, collection, options in singles:
        configs[arm] = {"kind": kind, "collection": collection}
        if options:
            configs[arm]["sparse_options"] = options
        for split in ("dev", "test"):
            rankings.extend(
                _single_rows(
                    store,
                    arm,
                    kind,
                    collection,
                    split,
                    _pairs(split_ids[split], query_by_id),
                    query_vector,
                    sparse_options=options,
                )
            )

    fusion_configs = [
        ("qdrant_hybrid_rrf_k2", "text", {"rrf": {"k": FUSION["rrf_default_k"]}}),
        ("qdrant_hybrid_dbsf", "text", {"fusion": "dbsf"}),
        ("qdrant_hybrid_rrf_k2_sparse", "sparse", {"rrf": {"k": FUSION["rrf_default_k"]}}),
    ]
    for arm, prefetch, fusion_query in fusion_configs:
        configs[arm] = {
            "kind": "fusion",
            "collection": COLLECTIONS["fiqa_hybrid"],
            "prefetch": prefetch,
            "query": fusion_query,
        }
        for split in ("dev", "test"):
            rankings.extend(
                _fusion_rows(
                    store,
                    arm,
                    split,
                    _pairs(split_ids[split], query_by_id),
                    query_vector,
                    prefetch=prefetch,
                    fusion_query=fusion_query,
                )
            )

    k_sweep = _rrf_k_sweep(
        store,
        split_ids,
        query_by_id,
        query_vector,
        rankings,
        configs,
        judge,
    )
    best_k = max(k_sweep, key=lambda item: item["ndcg"] or -1.0)
    _log(f"best RRF k on dev={best_k['k']}")
    weight_sweep = _rrf_weight_sweep(
        store,
        best_k["k"],
        split_ids,
        query_by_id,
        query_vector,
        rankings,
        configs,
        judge,
    )
    dbsf_dev = judge.ndcg(rankings, "qdrant_hybrid_dbsf", "dev")
    selected = _select_fusion(
        best_k,
        weight_sweep,
        dbsf_dev=dbsf_dev,
    )
    selected_rows = _rows_for_config(
        store,
        selected,
        split_ids["test"],
        query_by_id,
        query_vector,
        rankings=rankings,
    )
    rankings.extend(selected_rows)
    configs["qdrant_hybrid_selected"] = {
        "kind": "fusion",
        "collection": COLLECTIONS["fiqa_hybrid"],
        "prefetch": "text",
        "query": selected["query"],
        "selected_on": "dev",
        "source_arm": selected["source_arm"],
    }

    fusion = {
        "k_sweep": k_sweep,
        "weight_sweep": weight_sweep,
        "dbsf_dev": judge.summary(rankings, "qdrant_hybrid_dbsf", "dev"),
        "selected": selected,
        "comparison": _comparison(rankings, judge),
    }
    return rankings, configs, fusion


def _rrf_k_sweep(
    store: QdrantStore,
    split_ids: dict[str, list[str]],
    query_by_id: dict[str, dict],
    query_vector: dict[str, np.ndarray],
    rankings: list[dict],
    configs: dict[str, dict],
    judge: Judge,
) -> list[dict]:
    sweep = []
    for k in FUSION["rrf_k_values"]:
        arm = f"qdrant_hybrid_rrf_k{k}"
        if arm != "qdrant_hybrid_rrf_k2":
            configs[arm] = {
                "kind": "fusion",
                "collection": COLLECTIONS["fiqa_hybrid"],
                "prefetch": "text",
                "query": {"rrf": {"k": k}},
            }
            rankings.extend(
                _fusion_rows(
                    store,
                    arm,
                    "dev",
                    _pairs(split_ids["dev"], query_by_id),
                    query_vector,
                    prefetch="text",
                    fusion_query={"rrf": {"k": k}},
                )
            )
        sweep.append(
            {
                "arm": arm,
                "k": k,
                "split": "dev",
                **judge.summary(rankings, arm, "dev"),
            }
        )
    return sweep


def _rrf_weight_sweep(
    store: QdrantStore,
    best_k: int,
    split_ids: dict[str, list[str]],
    query_by_id: dict[str, dict],
    query_vector: dict[str, np.ndarray],
    rankings: list[dict],
    configs: dict[str, dict],
    judge: Judge,
) -> list[dict]:
    sweep = []
    for dense_weight, text_weight in FUSION["weights"]:
        arm = f"qdrant_hybrid_rrf_k{best_k}_w{dense_weight}_{text_weight}"
        equal = dense_weight == 1 and text_weight == 1
        source_arm = f"qdrant_hybrid_rrf_k{best_k}" if equal else arm
        if not equal:
            configs[arm] = {
                "kind": "fusion",
                "collection": COLLECTIONS["fiqa_hybrid"],
                "prefetch": "text",
                "query": {
                    "rrf": {
                        "k": best_k,
                        "weights": [dense_weight, text_weight],
                    }
                },
            }
            rankings.extend(
                _fusion_rows(
                    store,
                    arm,
                    "dev",
                    _pairs(split_ids["dev"], query_by_id),
                    query_vector,
                    prefetch="text",
                    fusion_query={
                        "rrf": {
                            "k": best_k,
                            "weights": [dense_weight, text_weight],
                        }
                    },
                )
            )
        sweep.append(
            {
                "arm": source_arm,
                "k": best_k,
                "weights": [dense_weight, text_weight],
                "split": "dev",
                **judge.summary(rankings, source_arm, "dev"),
            }
        )
    return sweep


def _select_fusion(
    best_k: dict,
    weight_sweep: list[dict],
    *,
    dbsf_dev: float | None,
) -> dict:
    candidates = [
        {
            "family": "rrf",
            "k": row["k"],
            "weights": row["weights"],
            "dev_ndcg": row["ndcg"],
            "query": {
                "rrf": {
                    "k": row["k"],
                    "weights": row["weights"],
                }
            },
            "source_arm": row["arm"],
        }
        for row in weight_sweep
        if row["k"] == best_k["k"]
    ]
    if dbsf_dev is not None:
        candidates.append(
            {
                "family": "dbsf",
                "k": None,
                "weights": None,
                "dev_ndcg": dbsf_dev,
                "query": {"fusion": "dbsf"},
                "source_arm": "qdrant_hybrid_dbsf",
            }
        )
    return max(candidates, key=lambda candidate: candidate["dev_ndcg"] or -1.0)


def _rows_for_config(
    store: QdrantStore,
    selected: dict,
    query_ids: list[str],
    query_by_id: dict[str, dict],
    query_vector: dict[str, np.ndarray],
    *,
    rankings: list[dict],
) -> list[dict]:
    existing = [
        {**row, "arm": "qdrant_hybrid_selected"}
        for row in rankings
        if row["arm"] == selected["source_arm"] and row["split"] == "test"
    ]
    if existing:
        return existing
    return _fusion_rows(
        store,
        "qdrant_hybrid_selected",
        "test",
        _pairs(query_ids, query_by_id),
        query_vector,
        prefetch="text",
        fusion_query=selected["query"],
    )


def _single_rows(
    store: QdrantStore,
    arm: str,
    kind: str,
    collection: str,
    split: str,
    pairs: list[tuple[str, str]],
    query_vector: dict[str, np.ndarray],
    *,
    sparse_options: dict | None,
) -> list[dict]:
    warm = pairs[: min(10, len(pairs))]
    for query_id, text in warm:
        _single_query(store, arm, kind, collection, query_id, text, query_vector, sparse_options)
    rows = []
    for query_id, text in pairs:
        found = _single_query(
            store, arm, kind, collection, query_id, text, query_vector, sparse_options
        )
        for row in found:
            row["split"] = split
            rows.append(row)
    return rows


def _single_query(
    store: QdrantStore,
    arm: str,
    kind: str,
    collection: str,
    query_id: str,
    text: str,
    query_vector: dict[str, np.ndarray],
    sparse_options: dict | None,
) -> list[dict]:
    if kind == "text":
        points, latency_ms = store.search_text(
            collection, "text", text, CUTOFF, 1.2, 0.75
        )
    elif kind == "sparse":
        points, latency_ms = store.search_sparse(
            collection, "sparse", text, CUTOFF, sparse_options
        )
    elif kind == "dense":
        points, latency_ms = store.search_dense(
            collection,
            "dense",
            query_vector[query_id].tolist(),
            CUTOFF,
            DENSE["hnsw_ef"],
        )
    else:
        raise ValueError(kind)
    return _rows(arm, query_id, points, latency_ms)


def _duckdb_rows(con, arm: str, split: str, pairs: list[tuple[str, str]]) -> list[dict]:
    warm = pairs[: min(10, len(pairs))]
    if warm:
        search_fts(con, warm)
    rows, _elapsed = search_fts(con, pairs)
    for row in rows:
        row["arm"] = arm
        row["split"] = split
    return rows


def _fusion_rows(
    store: QdrantStore,
    arm: str,
    split: str,
    pairs: list[tuple[str, str]],
    query_vector: dict[str, np.ndarray],
    *,
    prefetch: str,
    fusion_query: dict,
) -> list[dict]:
    warm = pairs[: min(10, len(pairs))]
    for query_id, text in warm:
        _fusion_query(store, query_id, text, query_vector, prefetch, fusion_query)
    rows = []
    for query_id, text in pairs:
        points, latency_ms = _fusion_query(
            store, query_id, text, query_vector, prefetch, fusion_query
        )
        for row in _rows(arm, query_id, points, latency_ms):
            row["split"] = split
            rows.append(row)
    return rows


def _fusion_query(
    store: QdrantStore,
    query_id: str,
    text: str,
    query_vector: dict[str, np.ndarray],
    prefetch: str,
    fusion_query: dict,
) -> tuple[list[dict], float]:
    prefetches = [
        {
            "query": query_vector[query_id].tolist(),
            "using": "dense",
            "limit": FUSION["prefetch_limit"],
            "params": {"hnsw_ef": DENSE["hnsw_ef"]},
        }
    ]
    if prefetch == "text":
        prefetches.append(
            {
                "query": {
                    "text": {
                        "query": text,
                        "scoring": {"bm25": {"k": 1.2, "b": 0.75}},
                    }
                },
                "using": "text",
                "limit": FUSION["prefetch_limit"],
            }
        )
    else:
        prefetches.append(
            {
                "query": {"text": text, "model": "qdrant/bm25"},
                "using": "sparse",
                "limit": FUSION["prefetch_limit"],
            }
        )
    return store.search_fusion(
        COLLECTIONS["fiqa_hybrid"],
        prefetches,
        fusion_query,
        FUSION_DEPTH,
    )


def _rows(arm: str, query_id: str, points: list[dict], latency_ms: float) -> list[dict]:
    return [
        {
            "arm": arm,
            "split": None,
            "query_id": query_id,
            "doc_id": point["payload"]["doc_id"],
            "rank": rank,
            "score": float(point["score"]),
            "latency_ms": latency_ms,
        }
        for rank, point in enumerate(points, start=1)
    ]


def _pairs(query_ids: list[str], query_by_id: dict[str, dict]) -> list[tuple[str, str]]:
    return [(query_id, query_by_id[query_id]["text"]) for query_id in query_ids]


def _comparison(rankings: list[dict], judge: Judge) -> dict:
    test_arms = {
        "qdrant_text": judge.ndcg(rankings, "qdrant_text", "test"),
        "qdrant_dense": judge.ndcg(rankings, "qdrant_dense", "test"),
        "qdrant_sparse_default_256": judge.ndcg(
            rankings, "qdrant_sparse_default_256", "test"
        ),
        "qdrant_sparse_aligned": judge.ndcg(rankings, "qdrant_sparse_aligned", "test"),
        "qdrant_hybrid_selected": judge.ndcg(rankings, "qdrant_hybrid_selected", "test"),
    }
    best_leg = max(
        (
            name
            for name in test_arms
            if name != "qdrant_hybrid_selected"
        ),
        key=lambda name: test_arms[name] or -1.0,
    )
    return {
        "test_ndcg": test_arms,
        "best_leg": best_leg,
        "best_leg_ndcg": test_arms[best_leg],
        "selected_ndcg": test_arms["qdrant_hybrid_selected"],
        "bootstrap": paired_bootstrap(
            judge.per_query(rankings, "qdrant_hybrid_selected", "test"),
            judge.per_query(rankings, best_leg, "test"),
            samples=FUSION["bootstrap_samples"],
            seed=FUSION["bootstrap_seed"],
        ),
    }


def _stack_comparison(rankings: list[dict], judge: Judge) -> dict:
    arms = {
        "duckdb_vss": judge.ndcg(rankings, "duckdb_vss", "test"),
        "duckdb_hybrid_rrf": judge.ndcg(rankings, "duckdb_hybrid_rrf", "test"),
        "qdrant_dense": judge.ndcg(rankings, "qdrant_dense", "test"),
        "qdrant_hybrid_selected": judge.ndcg(rankings, "qdrant_hybrid_selected", "test"),
    }
    duckdb_best = max(
        ("duckdb_vss", "duckdb_hybrid_rrf"),
        key=lambda name: arms[name] or -1.0,
    )
    qdrant_best = max(
        ("qdrant_dense", "qdrant_hybrid_selected"),
        key=lambda name: arms[name] or -1.0,
    )
    return {
        "arms": arms,
        "duckdb_best": duckdb_best,
        "qdrant_best": qdrant_best,
        "bootstrap": paired_bootstrap(
            judge.per_query(rankings, duckdb_best, "test"),
            judge.per_query(rankings, qdrant_best, "test"),
            samples=FUSION["bootstrap_samples"],
            seed=FUSION["bootstrap_seed"],
        ),
    }


def _check_metrics(metrics: list[dict], rankings: list[dict], qrels: list[dict]) -> None:
    grades: dict[str, dict[str, float]] = {}
    for row in qrels:
        grades.setdefault(row["query_id"], {})[row["doc_id"]] = float(row["grade"])
    ranked: dict[tuple[str, str, str], list[str]] = {}
    for row in rankings:
        ranked.setdefault((row["arm"], row["split"], row["query_id"]), []).append(row["doc_id"])
    sql_lookup = {
        (row["arm"], row["split"], row["query_id"]): row for row in metrics
    }
    for key, doc_ids in ranked.items():
        arm, _split, query_id = key
        python = {
            "ndcg": ndcg_at_k(doc_ids, grades.get(query_id, {}), CUTOFF),
            "recall": recall_at_k(doc_ids, grades.get(query_id, {}), CUTOFF),
            "mrr": mrr_at_k(doc_ids, grades.get(query_id, {}), CUTOFF),
        }
        sql = sql_lookup.get(key)
        if sql is None and all(value is None for value in python.values()):
            continue
        if sql is None:
            raise SystemExit(f"SQL missing metrics for {key}")
        for name, value in python.items():
            if value is None:
                continue
            if abs(value - sql[name]) > 1e-9:
                raise SystemExit(
                    f"{name} mismatch on {key}: python={value} sql={sql[name]}"
                )
    extra = set(sql_lookup) - set(ranked)
    if extra:
        raise SystemExit(f"SQL has metrics with no rankings: {sorted(extra)[:3]}")


def _arm_stats(
    metrics: list[dict],
    rankings: list[dict],
    builds: list[dict],
    configs: dict[str, dict],
) -> list[dict]:
    build_by_collection = {build["collection"]: build for build in builds}
    latencies: dict[tuple[str, str, str], float] = {}
    for row in rankings:
        latencies.setdefault(
            (row["arm"], row["split"], row["query_id"]), row["latency_ms"]
        )
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in metrics:
        grouped.setdefault((row["arm"], row["split"]), []).append(row)
    out = []
    for (arm, split), rows in grouped.items():
        ndcg = [row["ndcg"] for row in rows]
        recall = [row["recall"] for row in rows]
        mrr = [row["mrr"] for row in rows]
        ci = bootstrap_mean_ci(
            ndcg,
            samples=FUSION["bootstrap_samples"],
            seed=FUSION["bootstrap_seed"],
        )
        query_latencies = [
            value
            for (row_arm, row_split, _query_id), value in latencies.items()
            if row_arm == arm and row_split == split
        ]
        config = configs.get(arm, {})
        collection = config.get("collection") or (
            "duckdb_aligned" if arm == "duckdb_fts_aligned" else "duckdb_default"
        )
        build = build_by_collection.get(collection, {})
        out.append(
            {
                "arm": arm,
                "split": split,
                "n_queries": len(rows),
                "ndcg": sum(ndcg) / len(ndcg),
                "ndcg_low": ci["low"] if ci else None,
                "ndcg_high": ci["high"] if ci else None,
                "recall": sum(recall) / len(recall),
                "mrr": sum(mrr) / len(mrr),
                "p50_ms": percentile(query_latencies, 0.5),
                "p95_ms": percentile(query_latencies, 0.95),
                "build_seconds": build.get("build_seconds"),
                "bytes_per_point": build.get("bytes_per_point"),
                "bytes_total": build.get("bytes_total"),
                "points": build.get("points"),
                "collection": collection,
                "config": config,
            }
        )
    out.sort(key=lambda row: (row["split"], -(row["ndcg"] or 0.0), row["arm"]))
    return out


def _finalize_build_bytes(
    builds: list[dict],
    aligned_path: Path,
    default_path: Path,
    points: int,
) -> None:
    for build in builds:
        if build["collection"] == "duckdb_aligned":
            size = db_bytes(aligned_path)
            build["bytes_total"] = size
            build["bytes_per_point"] = size / points if size else None
            build["bytes_source"] = "duckdb_file"
        elif build["collection"] == "duckdb_default":
            size = db_bytes(default_path)
            build["bytes_total"] = size
            build["bytes_per_point"] = size / points if size else None
            build["bytes_source"] = "duckdb_file"


def _write_parquet_tables(arm_stats: list[dict], builds: list[dict]) -> None:
    con = connect()
    con.execute(
        """
        CREATE TABLE arm_stats (
            arm VARCHAR, split VARCHAR, n_queries INTEGER,
            ndcg DOUBLE, ndcg_low DOUBLE, ndcg_high DOUBLE,
            recall DOUBLE, mrr DOUBLE, p50_ms DOUBLE, p95_ms DOUBLE,
            build_seconds DOUBLE, bytes_per_point DOUBLE, bytes_total BIGINT,
            points INTEGER, collection VARCHAR, config VARCHAR
        )
        """
    )
    con.executemany(
        "INSERT INTO arm_stats VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                row["arm"], row["split"], row["n_queries"],
                row["ndcg"], row["ndcg_low"], row["ndcg_high"],
                row["recall"], row["mrr"], row["p50_ms"], row["p95_ms"],
                row["build_seconds"], row["bytes_per_point"], row["bytes_total"],
                row["points"], row["collection"], json.dumps(row["config"], sort_keys=True),
            )
            for row in arm_stats
        ],
    )
    con.execute(f"COPY arm_stats TO '{RESULTS / 'arms.parquet'}' (FORMAT parquet)")
    con.execute(
        """
        CREATE TABLE builds (
            collection VARCHAR, kind VARCHAR, points INTEGER,
            build_seconds DOUBLE, load_seconds DOUBLE, fts_seconds DOUBLE,
            create_seconds DOUBLE, index_seconds DOUBLE, upsert_seconds DOUBLE,
            green_seconds DOUBLE, indexed_seconds DOUBLE, bytes_total BIGINT, bytes_per_point DOUBLE,
            bytes_source VARCHAR, text_profile VARCHAR, dense_model VARCHAR,
            dim INTEGER, hnsw_m INTEGER, segments INTEGER, sparse_options VARCHAR,
            hnsw_seconds DOUBLE, ef_construction INTEGER, ef_search INTEGER, metric VARCHAR
        )
        """
    )
    con.executemany(
        "INSERT INTO builds VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                row.get("collection"), row.get("kind"), row.get("points"),
                row.get("build_seconds"), row.get("load_seconds"), row.get("fts_seconds"),
                row.get("create_seconds"), row.get("index_seconds"), row.get("upsert_seconds"),
                row.get("green_seconds"), row.get("indexed_seconds"), row.get("bytes_total"), row.get("bytes_per_point"),
                row.get("bytes_source"), row.get("text_profile"), row.get("dense_model"),
                row.get("dim"), row.get("hnsw_m"), row.get("segments"),
                json.dumps(row.get("sparse_options"), sort_keys=True) if row.get("sparse_options") else None,
                row.get("hnsw_seconds"), row.get("ef_construction"), row.get("ef_search"),
                row.get("metric"),
            )
            for row in builds
        ],
    )
    con.execute(f"COPY builds TO '{RESULTS / 'builds.parquet'}' (FORMAT parquet)")
    con.close()


def _token_diff(docs: list[dict], aligned_path: Path, default_path: Path) -> dict:
    aligned_con = connect(aligned_path)
    default_con = connect(default_path)
    try:
        return summarize(
            docs,
            aligned_tokens=lambda text: tokenize(aligned_con, text),
            default_tokens=lambda text: tokenize(default_con, text),
        )
    finally:
        aligned_con.close()
        default_con.close()


def _score_scale(rankings: list[dict]) -> dict:
    pairs = (
        ("duckdb_fts_aligned", "qdrant_text"),
        ("duckdb_fts_default", "qdrant_sparse_default_256"),
    )
    scores: dict[tuple[str, str], dict[str, float]] = {}
    for row in rankings:
        if row["split"] != "test":
            continue
        scores.setdefault((row["query_id"], row["doc_id"]), {})[row["arm"]] = row["score"]
    out = {}
    for left, right in pairs:
        ratios = []
        for values in scores.values():
            if left in values and right in values and values[left]:
                ratios.append(values[right] / values[left])
        if not ratios:
            out[f"{left}_vs_{right}"] = None
            continue
        median = statistics.median(ratios)
        out[f"{left}_vs_{right}"] = {
            "n": len(ratios),
            "min": min(ratios),
            "max": max(ratios),
            "mean": sum(ratios) / len(ratios),
            "median": median,
            "stdev": statistics.pstdev(ratios),
            "within_1pct_of_median": sum(
                1 for ratio in ratios if abs(ratio - median) / median <= 0.01
            )
            / len(ratios),
        }
    return out


def _write_report(payload: dict) -> Path:
    from hybrid_lake.report import write_report

    return write_report(payload, ROOT / "results" / "fiqa-report.md")


def _run_extension(
    store: QdrantStore,
    aligned_con,
    extension_path: str | None,
    grpc_url: str,
    *,
    extension_repo: str | None,
    split_ids: dict[str, list[str]],
    query_by_id: dict[str, dict],
    query_vector: dict[str, np.ndarray],
    rankings: list[dict],
    judge: Judge,
    configs: dict[str, dict],
) -> dict:
    """Run the parity arms and the cross-engine ranker. Never fake a missing function."""
    if not extension_path:
        return {
            "status": "skipped",
            "reason": (
                "No --extension was supplied. The standalone benchmark ran without "
                "the optional extension transport arm."
            ),
        }
    from hybrid_lake import ext_arm

    facts = ext_arm.version_facts(extension_path, extension_repo)
    facts["grpc_url"] = grpc_url
    facts["duckdb"] = duckdb_version()
    if not facts["exists"]:
        return {
            "status": "blocked",
            "reason": f"Extension binary not found: {extension_path}",
            "versions": facts,
        }
    try:
        ext_con = ext_arm.connect(extension_path, grpc_url)
    except Exception as exc:  # DuckDB raises its own exception type on LOAD.
        return {
            "status": "blocked",
            "reason": f"Extension did not load: {exc}",
            "versions": facts,
        }

    functions = ext_arm.available(ext_con)
    if functions["missing_required"]:
        ext_con.close()
        return {
            "status": "blocked",
            "reason": "Missing required functions: " + ", ".join(functions["missing_required"]),
            "versions": facts,
            "functions": functions,
        }

    pairs = _pairs(split_ids["test"], query_by_id)
    text_rows = ext_arm.text_rows(
        ext_con, COLLECTIONS["fiqa_text"], pairs, split="test"
    )
    rest_text = [
        row
        for row in rankings
        if row["arm"] == "qdrant_text" and row["split"] == "test"
    ]
    text_parity = ext_arm.parity(text_rows, rest_text, limit=CUTOFF)
    text_parity["ndcg_rest"] = judge.ndcg(rankings, "qdrant_text", "test")
    text_parity["ndcg_extension"] = judge.ndcg(text_rows, "ext_qdrant_text", "test")
    _assert_parity("text", text_parity)

    dense_rows = ext_arm.dense_rows(
        ext_con,
        COLLECTIONS["fiqa_dense"],
        pairs,
        query_vector,
        split="test",
        hnsw_ef=DENSE["hnsw_ef"],
    )
    # Dense parity uses the same hnsw_ef=128 REST query shape as qdrant_dense;
    # the server-default REST comparison is recorded separately as vs_default.
    rest_dense_default = _rest_dense_default(
        store, COLLECTIONS["fiqa_dense"], pairs, query_vector, split="test"
    )
    rest_dense = [
        row
        for row in rankings
        if row["arm"] == "qdrant_dense" and row["split"] == "test"
    ]
    dense_parity = ext_arm.parity(dense_rows, rest_dense, limit=CUTOFF)
    dense_parity["rest_params"] = f"hnsw_ef={DENSE['hnsw_ef']}"
    dense_parity["ndcg_rest"] = judge.ndcg(rankings, "qdrant_dense", "test")
    dense_parity["ndcg_extension"] = judge.ndcg(dense_rows, "ext_qdrant_dense", "test")
    dense_parity["vs_default"] = ext_arm.parity(dense_rows, rest_dense_default, limit=CUTOFF)
    _assert_parity("dense", dense_parity)

    ext_arm.connect(extension_path, grpc_url, base=aligned_con)
    fusion_rows = ext_arm.fusion_rows(
        aligned_con, COLLECTIONS["fiqa_text"], pairs, split="test"
    )
    edge_cases = ext_arm.fusion_edge_cases(
        aligned_con, COLLECTIONS["fiqa_text"], pairs
    )
    if not edge_cases["passes"]:
        raise SystemExit(f"fusion edge cases failed: {edge_cases['cases']}")
    fusion = {
        "arm": "duckdb_fts_qdrant_rrf",
        "prefetch": FUSION["prefetch_limit"],
        "limit": CUTOFF,
        "rrf_k": FUSION["rrf_default_k"],
        "test": judge.summary(
            fusion_rows, "duckdb_fts_qdrant_rrf", "test"
        ),
        "legs": {
            "duckdb_fts_aligned": judge.summary(
                rankings, "duckdb_fts_aligned", "test"
            ),
            "ext_qdrant_text": judge.summary(text_rows, "ext_qdrant_text", "test"),
        },
        "edge_cases": edge_cases,
        "note": (
            "This fuses one DuckDB FTS leg with one Qdrant text leg in one SQL "
            "statement. It is not Qdrant server-side RRF or DBSF."
        ),
    }
    overhead = ext_arm.overhead(
        store,
        ext_con,
        COLLECTIONS["fiqa_text"],
        COLLECTIONS["fiqa_dense"],
        pairs,
        query_vector,
        limit=CUTOFF,
    )
    if "qdrant_batch" in functions["optional"]:
        before_text = store.request_counts()
        text_batch = ext_arm.batch_rows(
            ext_con, COLLECTIONS["fiqa_text"], pairs, mode="text", limit=CUTOFF
        )
        after_text = store.request_counts()
        dense_batch = ext_arm.batch_rows(
            ext_con,
            COLLECTIONS["fiqa_dense"],
            pairs,
            query_vector,
            mode="dense",
            limit=CUTOFF,
            hnsw_ef=DENSE["hnsw_ef"],
        )
        after_dense = store.request_counts()
        batch = {
            "status": "ok",
            "note": (
                "One qdrant_batch call per mode for the whole test set. The "
                "serial total is the same rows through the single-query path, not "
                "a latency comparison. Text rows match after the score/doc_id "
                f"tie-break; {text_parity['n_server_order_mismatches']} queries "
                "differ only in server tie order."
            ),
            "text": _batch_summary(
                text_batch,
                text_rows,
                request_delta(
                    before_text, after_text, protocol="grpc", match="/qdrant.Points/QueryBatch"
                ),
            ),
            "dense": _batch_summary(
                dense_batch,
                dense_rows,
                request_delta(
                    after_text, after_dense, protocol="grpc", match="/qdrant.Points/QueryBatch"
                ),
            ),
        }
    else:
        batch = ext_arm.batch_status()
    ext_con.close()
    configs["ext_qdrant_text"] = {
        "kind": "ext_qdrant_text",
        "collection": COLLECTIONS["fiqa_text"],
        "transport": "grpc_sql",
    }
    configs["ext_qdrant_dense"] = {
        "kind": "ext_qdrant_dense",
        "collection": COLLECTIONS["fiqa_dense"],
        "transport": "grpc_sql",
        "hnsw_ef": DENSE["hnsw_ef"],
    }
    configs["duckdb_fts_qdrant_rrf"] = {
        "kind": "duckdb_fts_qdrant_rrf",
        "collection": COLLECTIONS["fiqa_text"],
        "prefetch": FUSION["prefetch_limit"],
        "rrf_k": FUSION["rrf_default_k"],
        "transport": "grpc_sql",
    }
    return {
        "status": "ok",
        "versions": facts,
        "functions": functions,
        "parity": {"text": text_parity, "dense": dense_parity},
        "fusion": fusion,
        "overhead": overhead,
        "batch": batch,
        "features": ext_arm.FEATURE_GAPS,
        "rows": text_rows + dense_rows + fusion_rows,
    }


def _rest_dense_default(
    store: QdrantStore,
    collection: str,
    pairs: list[tuple[str, str]],
    query_vector: dict[str, np.ndarray],
    *,
    split: str,
) -> list[dict]:
    """REST dense rows with server-default hnsw_ef for comparison with ef=128."""
    rows = []
    for query_id, _text in pairs:
        points, latency_ms = store.query(
            collection,
            {
                "query": query_vector[query_id].tolist(),
                "using": "dense",
                "limit": CUTOFF,
                "with_payload": True,
            },
        )
        for rank, point in enumerate(points, start=1):
            rows.append(
                {
                    "arm": "qdrant_dense_default_ef",
                    "split": split,
                    "query_id": query_id,
                    "doc_id": point["payload"]["doc_id"],
                    "rank": rank,
                    "score": float(point["score"]),
                    "latency_ms": latency_ms,
                }
            )
    return rows


def _batch_summary(
    batch: dict,
    single_rows: list[dict],
    server_evidence: dict | None = None,
) -> dict:
    from hybrid_lake import ext_arm

    return {
        "queries": batch["queries"],
        "calls": batch["calls"],
        "rows": batch["rows"],
        "total_ms": batch["total_ms"],
        "per_query_ms": batch["per_query_ms"],
        "single_query_serial_ms": ext_arm.query_latency_total(single_rows),
        "matches_single": batch["ranked"] == ext_arm.ranked_map(single_rows),
        "server_evidence": server_evidence,
    }


def _assert_parity(kind: str, parity: dict) -> None:
    if not parity["ids_exact"]:
        raise SystemExit(
            f"{kind} parity failed: {parity['n_id_mismatches']} id mismatches, "
            f"first={parity['id_mismatches'][:1]}"
        )
    if not parity["scores_within_tolerance"]:
        raise SystemExit(
            f"{kind} parity failed: max relative score delta "
            f"{parity['max_relative_score_delta']} over tolerance "
            f"{parity['score_tolerance']} (absolute max {parity['max_score_delta']})"
        )
    rest = parity.get("ndcg_rest")
    extension = parity.get("ndcg_extension")
    if rest is not None and extension is not None and abs(rest - extension) > 1e-9:
        raise SystemExit(
            f"{kind} parity failed: nDCG rest={rest} extension={extension}"
        )


def _caveats() -> list[str]:
    return [
        "One machine, one Qdrant shard, one run, localhost HTTP. Latency is directional, not a service-level result.",
        "Dense vectors come from a local CPU model. A different embedding model changes the dense and fusion rows.",
        "The Qdrant `word` tokenizer is approximated in Python for the diff. Qdrant does not expose its index terms.",
        "Fusion parameters were selected on the dev split and reported on the test split. Single arms were not tuned.",
        "The core quality arms are sequential; concurrency, transport baselines, filtered hybrid and write load are separate extras. No quantization or pgvector arm is in this run. The tenant and filtered category probes use synthetic keyword assignments, not customer workloads.",
    ]


def _log(message: str) -> None:
    print(message, flush=True)


if __name__ == "__main__":
    main()
