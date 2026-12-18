"""Text-index scaling probe: DuckDB FTS against Qdrant text BM25.

One fixed query set, three corpus sizes, the same machine. This measures the
shape of the latency curve, not a service-level guarantee.
"""

from __future__ import annotations

import argparse
import json
import time

from hybrid_lake.corpus import load, split_queries
from hybrid_lake.duck_arm import (
    ROOT,
    build_fts,
    connect,
    search_fts,
)
from hybrid_lake.meta import machine, utc_now, versions, versions_match
from hybrid_lake.profile import COLLECTIONS, TEXT_PROFILES
from hybrid_lake.qdrant_arm import QdrantError, QdrantStore
from hybrid_lake.report import write_report
from hybrid_lake.scoring import percentile

DATA = ROOT / "data"
RESULTS = ROOT / "results" / "fiqa"
SIZES = [10_000, 25_000, 57_638]
QUERIES = 100


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qdrant", default="http://127.0.0.1:6335")
    args = parser.parse_args(argv)
    run(qdrant_url=args.qdrant)


def run(qdrant_url: str) -> dict:
    corpus = load("fiqa")
    test_ids = split_queries(corpus, 0.3)["test"][:QUERIES]
    query_by_id = {row["query_id"]: row for row in corpus.queries}
    pairs = [(query_id, query_by_id[query_id]["text"]) for query_id in test_ids]
    store = QdrantStore(qdrant_url)
    if not store.ready():
        raise SystemExit(f"Qdrant is not ready at {qdrant_url}. Run `make up` and retry.")
    qdrant_version = store.version()
    previous = _previous_builds()

    rows = []
    for size in [value for value in SIZES if value <= len(corpus.docs)]:
        print(f"{size:,} documents", flush=True)
        duck = _duckdb(size, corpus, pairs, previous)
        qdrant = _qdrant(size, corpus, pairs, store, previous)
        rows.append({"docs": size, "duckdb": duck, "qdrant": qdrant})

    payload = {
        "generated_at": utc_now(),
        "machine": machine(),
        "versions": versions(qdrant_version, store.commit()),
        "queries": len(pairs),
        "sizes": SIZES,
        "rows": rows,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "scaling.json").write_text(json.dumps(payload, indent=2) + "\n")
    path = RESULTS / "scaling.md"
    path.write_text(_markdown(payload))
    _publish(payload)
    print(path)
    return payload


def _publish(scaling: dict) -> None:
    path = RESULTS / "run.json"
    if not path.exists():
        return
    payload = json.loads(path.read_text())
    if not versions_match(payload, scaling):
        return
    payload["scaling"] = scaling
    path.write_text(json.dumps(payload, indent=2) + "\n")
    write_report(payload, ROOT / "results" / "fiqa-report.md")


def _duckdb(size: int, corpus, pairs, previous: dict) -> dict:
    if size == len(corpus.docs) and (RESULTS / "duckdb_aligned.duckdb").exists():
        con = connect(RESULTS / "duckdb_aligned.duckdb")
        build_seconds = previous.get("duckdb_aligned", {}).get("build_seconds")
        path = RESULTS / "duckdb_aligned.duckdb"
    else:
        path = RESULTS / "scale" / f"duckdb_{size}.duckdb"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        con = connect(path)
        con.execute(
            f"""
            CREATE TABLE docs AS
            SELECT * FROM read_json(
                ?,
                format = 'newline_delimited',
                columns = {{doc_id: 'VARCHAR', text: 'VARCHAR'}}
            )
            LIMIT {size}
            """,
            [str(DATA / "fiqa" / "docs.jsonl")],
        )
        build_seconds = build_fts(con)
    _warm(con, pairs)
    latencies = _duckdb_latencies(con, pairs)
    con.close()
    total = path.stat().st_size
    return {
        "build_seconds": build_seconds,
        "p50_ms": percentile(latencies, 0.5),
        "p95_ms": percentile(latencies, 0.95),
        "bytes_total": total,
        "bytes_per_point": total / size,
    }


def _qdrant(size: int, corpus, pairs, store: QdrantStore, previous: dict) -> dict:
    collection = (
        COLLECTIONS["fiqa_text"]
        if size == len(corpus.docs)
        else f"hybrid_lake_fiqa_scale_{size}"
    )
    stats = _collection_stats(store, collection)
    known_build = previous.get(collection, {}).get("build_seconds")
    if stats and int(stats.get("points_count") or 0) == size and known_build is not None:
        build_seconds = known_build
        disk = store.snapshot_bytes(collection)
    else:
        started = time.perf_counter()
        store.create_collection(collection, dense_dim=4, hnsw_m=0)
        store.create_text_index(collection, TEXT_PROFILES["aligned"]["qdrant"])
        store.upsert(collection, list(_text_points(corpus.docs[:size])))
        store.wait_green(collection)
        build_seconds = time.perf_counter() - started
        disk = store.snapshot_bytes(collection)
    _warm_qdrant(store, collection, pairs)
    latencies = _qdrant_latencies(store, collection, pairs)
    return {
        "build_seconds": build_seconds,
        "p50_ms": percentile(latencies, 0.5),
        "p95_ms": percentile(latencies, 0.95),
        "bytes_total": disk,
        "bytes_per_point": (disk / size) if disk is not None else None,
    }


def _warm(con, pairs) -> None:
    if pairs:
        search_fts(con, pairs[:10])


def _duckdb_latencies(con, pairs) -> list[float]:
    rows, _elapsed = search_fts(con, pairs)
    first: dict[str, float] = {}
    for row in rows:
        first.setdefault(row["query_id"], row["latency_ms"])
    return list(first.values())


def _warm_qdrant(store: QdrantStore, collection: str, pairs) -> None:
    for query_id, text in pairs[:10]:
        store.search_text(collection, "text", text, 10, 1.2, 0.75)


def _qdrant_latencies(store: QdrantStore, collection: str, pairs) -> list[float]:
    latencies = []
    for _query_id, text in pairs:
        _points, elapsed_ms = store.search_text(collection, "text", text, 10, 1.2, 0.75)
        latencies.append(elapsed_ms)
    return latencies


def _collection_stats(store: QdrantStore, collection: str) -> dict | None:
    try:
        return store.stats(collection)
    except QdrantError:
        return None


def _text_points(docs):
    for index, doc in enumerate(docs, start=1):
        yield {
            "id": index,
            "vector": {"dense": [1.0, 0.0, 0.0, 0.0]},
            "payload": {"doc_id": doc["doc_id"], "text": doc["text"]},
        }


def _previous_builds() -> dict:
    path = RESULTS / "run.json"
    if not path.exists():
        return {}
    payload = json.loads(path.read_text())
    return {row["collection"]: row for row in payload.get("builds", [])}


def _markdown(payload: dict) -> str:
    lines = [
        "# Text-index scaling on FiQA",
        "",
        f"One machine, one Qdrant shard, {payload['queries']} fixed test queries, localhost HTTP. DuckDB runs in process. Qdrant runs over HTTP. These are directional numbers.",
        "",
        "| Documents | DuckDB build | DuckDB p50 | DuckDB p95 | DuckDB bytes/doc | Qdrant build | Qdrant p50 | Qdrant p95 | Qdrant bytes/point |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in payload["rows"]:
        duck = row["duckdb"]
        qdrant = row["qdrant"]
        lines.append(
            f"| {row['docs']:,} | {_seconds(duck['build_seconds'])} | "
            f"{_ms(duck['p50_ms'])} | {_ms(duck['p95_ms'])} | {_bytes(duck['bytes_per_point'])} | "
            f"{_seconds(qdrant['build_seconds'])} | {_ms(qdrant['p50_ms'])} | "
            f"{_ms(qdrant['p95_ms'])} | {_bytes(qdrant['bytes_per_point'])} |"
        )
    lines.extend(
        [
            "",
            "DuckDB scores every document for each query, so its query cost grows with the corpus. Qdrant reads an inverted index, so its query cost stays close to flat. The build cost runs the other way. Interpret the table against your own p95 budget, not as a universal winner.",
            "",
        ]
    )
    return "\n".join(lines)


def _seconds(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f} s"


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f} ms"


def _bytes(value: float | None) -> str:
    if value is None:
        return "n/a"
    units = ["B", "KB", "MB", "GB"]
    size = float(value)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


if __name__ == "__main__":
    main()
