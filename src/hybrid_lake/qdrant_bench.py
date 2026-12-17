"""Qdrant 1.20 build-path and batch probes.

These probes answer release claims, not the FiQA table. Each one has a
baseline: PiPNN on against PiPNN off on the same 1.20.4 image, Turbo
encoding on 1.20.4 against 1.20.0, and a shared filter on 1.20.4 against
1.20.0.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import numpy as np

from hybrid_lake.duck_arm import ROOT
from hybrid_lake.meta import machine, utc_now, versions, versions_match
from hybrid_lake.qdrant_arm import QdrantError, QdrantStore
from hybrid_lake.report import write_report
from hybrid_lake.scoring import percentile

RESULTS = ROOT / "results" / "fiqa"

PIPNN_POINTS = 100_000
PIPNN_DIM = 768
PIPNN_QUERIES = 50
PIPNN_RUNS = 3

TURBO_POINTS = 20_000
TURBO_DIM = 1536
TURBO_QUERIES = 10
TURBO_RUNS = 2

SHARED_POINTS = 30_000
SHARED_DIM = 64
SHARED_VECTORS = 6
SHARED_RUNS = 25


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qdrant", default="http://127.0.0.1:6335")
    parser.add_argument("--qdrant-1200", default="http://127.0.0.1:6336")
    parser.add_argument("--qdrant-pipnn", default="http://127.0.0.1:6339")
    parser.add_argument("--qdrant-nopipnn", default="http://127.0.0.1:6337")
    parser.add_argument("--only", choices=["pipnn", "turbo", "shared"], default=None)
    args = parser.parse_args(argv)
    run(
        qdrant_url=args.qdrant,
        qdrant_1200=args.qdrant_1200,
        qdrant_nopipnn=args.qdrant_nopipnn,
        qdrant_pipnn=args.qdrant_pipnn,
        only=args.only,
    )


def run(
    qdrant_url: str,
    qdrant_1200: str,
    qdrant_nopipnn: str,
    qdrant_pipnn: str | None = None,
    only: str | None = None,
) -> dict:
    previous: dict = {}
    main_store = QdrantStore(qdrant_url)
    if not main_store.ready():
        raise SystemExit(f"Qdrant is not ready at {qdrant_url}")
    qdrant_version = main_store.version()
    version_facts = versions(qdrant_version, main_store.commit())
    existing = RESULTS / "qdrant-1.20.4.json"
    if only and existing.exists():
        on_disk = json.loads(existing.read_text())
        if on_disk.get("versions") == version_facts:
            previous = on_disk.get("results", {})
    payload = {
        "generated_at": utc_now(),
        "machine": machine(),
        "versions": version_facts,
        "results": previous,
        "skipped": {
            "cold_storage": (
                "Not measured. Local disk latency is microseconds. The 2 ms storage "
                "latency behind the release claim cannot be reproduced honestly on "
                "this machine, so a local cold-cache speedup would mislead."
            ),
            "shard_transfer": (
                "Not measured. A single node has no peer. The published 1.6x to 3.8x "
                "is at 0.2 ms to 5 ms RTT, and a loopback replicate does not enter "
                "that regime."
            ),
            "turbo_codec": (
                "Not measured. The upload probe measures the full synchronous request "
                "path, not the codec. The 2x SIMD claim is a single-vector microbenchmark; "
                "this repo did not run a Rust codec bench, so it neither confirms nor "
                "refutes it."
            ),
        },
    }
    if only in (None, "pipnn"):
        payload["results"]["pipnn"] = _pipnn(qdrant_pipnn or qdrant_url, qdrant_nopipnn)
    if only in (None, "turbo"):
        payload["results"]["turbo"] = _turbo(qdrant_url, qdrant_1200)
    if only in (None, "shared"):
        payload["results"]["shared"] = _shared(qdrant_url, qdrant_1200)

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "qdrant-1.20.4.json").write_text(json.dumps(payload, indent=2) + "\n")
    path = RESULTS / "qdrant-1.20.4.md"
    path.write_text(_markdown(payload))
    _publish(payload)
    print(path)
    return payload


def _pipnn(url_on: str, url_off: str) -> dict:
    rng = np.random.default_rng(42)
    vectors = _synthetic(PIPNN_POINTS, PIPNN_DIM, rng)
    queries = _synthetic(PIPNN_QUERIES, PIPNN_DIM, rng)
    docs = _docs(PIPNN_POINTS)
    exact = _exact_top(vectors, queries, 10)
    rows = []
    flags = {}
    for label, url, container in (
        ("pipnn_on", url_on, "hybrid-lake-qdrant-pipnn"),
        ("pipnn_off", url_off, "hybrid-lake-qdrant-nopipnn"),
    ):
        store = _store(url, "1.20.4")
        flags[label] = _runtime_flag(store)
        for run_index in range(1, PIPNN_RUNS + 1):
            collection = f"bench_pipnn_{label}_{run_index}"
            print(
                f"{label} run {run_index}: {PIPNN_POINTS:,} x {PIPNN_DIM}",
                flush=True,
            )
            started = time.perf_counter()
            create = store.create_collection(
                collection,
                dense_dim=PIPNN_DIM,
                hnsw_m=16,
                hnsw_ef_construct=100,
                default_segment_number=1,
                indexing_threshold=2_000_000,
            )
            upload = _upsert_dense(store, collection, vectors, docs)
            green = store.wait_green(collection)
            merge = store.wait_segments(collection, 1)
            prebuild = time.perf_counter() - started
            patch = store.patch_collection(
                collection, {"optimizers_config": {"indexing_threshold": 100}}
            )
            graph_started = time.perf_counter()
            indexed = store.wait_indexed(collection)
            graph = time.perf_counter() - graph_started
            total = time.perf_counter() - started
            log = _build_log(container)
            search_rows = _search(store, collection, queries, ef_search=256)
            disk = store.disk_bytes(collection, container)
            stats = store.stats(collection)
            rows.append(
                {
                    "arm": label,
                    "run": run_index,
                    "points": int(stats.get("points_count") or 0),
                    "segments": stats.get("segments_count"),
                    "indexed": stats.get("indexed_vectors_count"),
                    "create_seconds": create,
                    "upload_seconds": upload,
                    "green_seconds": green,
                    "merge_seconds": merge,
                    "prebuild_seconds": prebuild,
                    "patch_seconds": patch,
                    "graph_seconds": graph,
                    "indexed_seconds": indexed,
                    "total_seconds": total,
                    "recall_at_10": _recall(search_rows, exact),
                    "p50_ms": percentile(_latencies(search_rows), 0.5),
                    "p95_ms": percentile(_latencies(search_rows), 0.95),
                    "bytes_total": disk,
                    "bytes_per_point": (disk / PIPNN_POINTS) if disk else None,
                    "method": _method(log),
                    "log": log[-3:],
                }
            )
            store.delete_collection(collection)
    return {"rows": rows, "flags": flags}


def _turbo(url_1201: str, url_1200: str) -> dict:
    rng = np.random.default_rng(43)
    vectors = _synthetic(TURBO_POINTS, TURBO_DIM, rng)
    queries = _synthetic(TURBO_QUERIES, TURBO_DIM, rng)
    docs = _docs(TURBO_POINTS)
    rows = []
    references: dict[str, list[dict]] = {}
    for version, url, container in (
        ("1.20.4", url_1201, "hybrid-lake-qdrant"),
        ("1.20.0", url_1200, "hybrid-lake-qdrant-1200"),
    ):
        store = _store(url, version)
        for datatype in ("float32", "turbo16", "turbo8"):
            for run_index in range(1, TURBO_RUNS + 1):
                collection = (
                    f"bench_turbo_{datatype}_{version.replace('.', '')}_{run_index}"
                )
                print(
                    f"{version} {datatype} run {run_index}: "
                    f"{TURBO_POINTS:,} x {TURBO_DIM}",
                    flush=True,
                )
                started = time.perf_counter()
                create = store.create_collection(
                    collection,
                    dense_dim=TURBO_DIM,
                    hnsw_m=16,
                    hnsw_ef_construct=100,
                    datatype=None if datatype == "float32" else datatype,
                    default_segment_number=1,
                    indexing_threshold=2_000_000,
                )
                upload = _upsert_dense(store, collection, vectors, docs)
                green = store.wait_green(collection)
                total = time.perf_counter() - started
                disk = store.disk_bytes(collection, container)
                search_rows = _search(store, collection, queries)
                if datatype == "float32":
                    references[version] = search_rows
                overlap = _overlap(search_rows, references.get(version, []))
                rows.append(
                    {
                        "version": version,
                        "datatype": datatype,
                        "run": run_index,
                        "points": TURBO_POINTS,
                        "create_seconds": create,
                        "upload_seconds": upload,
                        "green_seconds": green,
                        "total_seconds": total,
                        "upload_us_per_vector": upload / TURBO_POINTS * 1e6,
                        "top10_overlap_float32": overlap,
                        "p50_ms": percentile(_latencies(search_rows), 0.5),
                        "p95_ms": percentile(_latencies(search_rows), 0.95),
                        "bytes_total": disk,
                        "bytes_per_point": (disk / TURBO_POINTS) if disk else None,
                    }
                )
                store.delete_collection(collection)
    return {"rows": rows}


def _shared(url_1201: str, url_1200: str) -> dict:
    rows = []
    for version, url, container in (
        ("1.20.4", url_1201, "hybrid-lake-qdrant"),
        ("1.20.0", url_1200, "hybrid-lake-qdrant-1200"),
    ):
        store = _store(url, version)
        collection = f"bench_shared_{version.replace('.', '')}"
        print(f"{version} shared filter: {SHARED_POINTS:,} x 6 vectors", flush=True)
        started = time.perf_counter()
        create = _create_shared_collection(store, collection)
        upsert = _upsert_shared(store, collection)
        green = store.wait_green(collection)
        try:
            indexed = store.wait_indexed(collection, target=SHARED_POINTS)
        except QdrantError:
            indexed = None
        build_seconds = time.perf_counter() - started
        filters = {
            name: _batch_filter(store, collection, name)
            for name in ("flat", "nested", "several")
        }
        disk = store.disk_bytes(collection, container)
        rows.append(
            {
                "version": version,
                "collection": collection,
                "points": SHARED_POINTS,
                "build_seconds": build_seconds,
                "create_seconds": create,
                "upsert_seconds": upsert,
                "green_seconds": green,
                "indexed_seconds": indexed,
                "bytes_total": disk,
                "bytes_per_point": (disk / SHARED_POINTS) if disk else None,
                "filters": filters,
            }
        )
        store.delete_collection(collection)
    return {"rows": rows}


def _store(url: str, expected: str) -> QdrantStore:
    store = QdrantStore(url)
    if not store.ready():
        raise SystemExit(f"Qdrant is not ready at {url}")
    version = store.version()
    if not version.startswith(expected):
        raise SystemExit(f"Expected {expected} at {url}, found {version}")
    return store


def _runtime_flag(store: QdrantStore) -> bool | None:
    try:
        body = store.telemetry(1)
    except QdrantError:
        return None
    return (
        body.get("result", {})
        .get("app", {})
        .get("runtime_features", {})
        .get("pipnn_graph_building")
    )


def _synthetic(points: int, dim: int, rng: np.random.Generator) -> np.ndarray:
    return rng.normal(size=(points, dim)).astype("float32")


def _docs(points: int) -> list[dict]:
    return [{"doc_id": str(index)} for index in range(points)]


def _upsert_dense(store: QdrantStore, collection: str, vectors, docs) -> float:
    total = 0.0
    for start in range(0, len(docs), 256):
        points = [
            {
                "id": index,
                "vector": {"dense": vectors[index].tolist()},
                "payload": {"doc_id": docs[index]["doc_id"]},
            }
            for index in range(start, min(start + 256, len(docs)))
        ]
        total += store.upsert(collection, points)
    return total


def _search(
    store: QdrantStore,
    collection: str,
    queries: np.ndarray,
    *,
    ef_search: int = 128,
) -> list[dict]:
    for vector in queries[:10]:
        store.search_dense(collection, "dense", vector.tolist(), 10, ef_search)
    rows = []
    for index, vector in enumerate(queries):
        points, latency_ms = store.search_dense(
            collection, "dense", vector.tolist(), 10, ef_search
        )
        for rank, point in enumerate(points, start=1):
            rows.append(
                {
                    "query_id": str(index),
                    "doc_id": point["payload"]["doc_id"],
                    "rank": rank,
                    "score": float(point["score"]),
                    "latency_ms": latency_ms,
                }
            )
    return rows


def _exact_top(vectors: np.ndarray, queries: np.ndarray, k: int) -> list[list[str]]:
    vectors_norm = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
    queries_norm = queries / np.linalg.norm(queries, axis=1, keepdims=True)
    sims = queries_norm @ vectors_norm.T
    found = np.argsort(-sims, axis=1)[:, :k]
    return [[str(int(index)) for index in row] for row in found]


def _recall(rows: list[dict], exact: list[list[str]]) -> float:
    grouped: dict[str, set[str]] = {}
    for row in rows:
        grouped.setdefault(row["query_id"], set()).add(row["doc_id"])
    values = []
    for index, expected in enumerate(exact):
        got = grouped.get(str(index), set())
        values.append(len(got & set(expected)) / len(expected))
    return sum(values) / len(values) if values else 0.0


def _overlap(rows_a: list[dict], rows_b: list[dict]) -> float | None:
    if not rows_a or not rows_b:
        return None
    a: dict[str, set[str]] = {}
    b: dict[str, set[str]] = {}
    for row in rows_a:
        a.setdefault(row["query_id"], set()).add(row["doc_id"])
    for row in rows_b:
        b.setdefault(row["query_id"], set()).add(row["doc_id"])
    common = sorted(set(a) & set(b))
    if not common:
        return None
    return sum(len(a[q] & b[q]) / 10 for q in common) / len(common)


def _latencies(rows: list[dict]) -> list[float]:
    first: dict[str, float] = {}
    for row in rows:
        first.setdefault(row["query_id"], row["latency_ms"])
    return list(first.values())


def _build_log(container: str) -> list[str]:
    try:
        out = subprocess.run(
            ["docker", "logs", container, "--since", "15m"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    text = (out.stdout or "") + (out.stderr or "")
    lines = []
    for line in text.splitlines():
        if "actix_web" in line:
            continue
        if (
            "Finish main graph" in line
            or "building HNSW for" in line
            or "PiPNN links" in line
            or "No PiPNN" in line
        ):
            lines.append(line)
    return lines


def _method(log: list[str]) -> str | None:
    for line in reversed(log):
        if "Finish main graph" in line:
            if "with PiPNN" in line:
                return "PiPNN"
            if "with healing" in line:
                return "healing"
            if "with HNSW" in line:
                return "HNSW"
    return None


def _create_shared_collection(store: QdrantStore, collection: str) -> float:
    body = {
        "vectors": {
            f"v{index}": {"size": SHARED_DIM, "distance": "Cosine"}
            for index in range(SHARED_VECTORS)
        },
        "hnsw_config": {"m": 16, "ef_construct": 100},
        "optimizers_config": {"default_segment_number": 1, "indexing_threshold": 100},
        "shard_number": 1,
    }
    started = time.perf_counter()
    store.create_collection_raw(collection, body)
    for name, schema in (
        ("lang", {"type": "keyword"}),
        ("offers[].shop", {"type": "keyword", "nested": "offers"}),
        ("offers[].price", {"type": "integer", "nested": "offers"}),
        ("offers[].stock", {"type": "bool", "nested": "offers"}),
    ):
        store.create_payload_index(collection, name, schema)
    return time.perf_counter() - started


def _upsert_shared(store: QdrantStore, collection: str) -> float:
    rng = np.random.default_rng(44)
    vectors = rng.normal(size=(SHARED_POINTS, SHARED_VECTORS, SHARED_DIM)).astype(
        "float32"
    )
    total = 0.0
    for start in range(0, SHARED_POINTS, 256):
        points = []
        for index in range(start, min(start + 256, SHARED_POINTS)):
            points.append(
                {
                    "id": index + 1,
                    "vector": {
                        f"v{vector}": vectors[index, vector].tolist()
                        for vector in range(SHARED_VECTORS)
                    },
                    "payload": {
                        "lang": "en" if index % 2 == 0 else "de",
                        "offers": [
                            {
                                "shop": f"s{(index + offer) % 5}",
                                "price": int((index * 7 + offer * 31) % 200),
                                "stock": bool((index + offer) % 2 == 0),
                            }
                            for offer in range(3)
                        ],
                    },
                }
            )
        total += store.upsert(collection, points)
    return total


def _batch_filter(store: QdrantStore, collection: str, name: str) -> dict:
    if name == "flat":
        filter_body = {"must": [{"key": "lang", "match": {"value": "en"}}]}
    elif name == "nested":
        filter_body = {
            "must": [
                {"key": "lang", "match": {"value": "en"}},
                {
                    "nested": {
                        "key": "offers",
                        "filter": {
                            "must": [{"key": "price", "range": {"gte": 100}}]
                        },
                    }
                },
            ]
        }
    else:
        filter_body = {
            "must": [
                {"key": "lang", "match": {"value": "en"}},
                {
                    "nested": {
                        "key": "offers",
                        "filter": {
                            "must": [
                                {"key": "price", "range": {"gte": 100}},
                                {"key": "shop", "match": {"value": "s1"}},
                                {"key": "stock", "match": {"value": True}},
                            ]
                        },
                    }
                },
            ]
        }
    vector = [0.1] * SHARED_DIM
    searches = [
        {
            "query": vector,
            "using": f"v{index}",
            "filter": filter_body,
            "limit": 1000,
            "with_payload": False,
        }
        for index in range(SHARED_VECTORS)
    ]
    for _ in range(5):
        store.query_batch(collection, searches)
    times = []
    for _ in range(SHARED_RUNS):
        _results, elapsed_ms = store.query_batch(collection, searches)
        times.append(elapsed_ms)
    return {
        "p50_ms": percentile(times, 0.5),
        "p95_ms": percentile(times, 0.95),
        "runs": len(times),
    }


def _markdown(payload: dict) -> str:
    lines = [
        "# Qdrant build and batch probes",
        "",
        "Same machine. Synthetic vectors. These answer release claims, not the FiQA table.",
        "",
    ]
    pipnn = payload["results"].get("pipnn")
    if pipnn:
        lines.extend(
            [
                "## PiPNN",
                "",
                f"{PIPNN_POINTS:,} x {PIPNN_DIM}, a 100k-vector graph build, "
                f"{PIPNN_RUNS} runs per method. Flag: "
                f"{pipnn['flags']}. The graph build starts after a deliberate "
                "`indexing_threshold` drop, so the graph has no old graph to heal.",
                "",
                "| Build | Run | Prebuild | Graph build | Total | Method | Recall@10 | Bytes/point |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in pipnn["rows"]:
            lines.append(
                f"| {row['arm']} | {row['run']} | "
                f"{row['prebuild_seconds']:.1f} s | {row['graph_seconds']:.2f} s | "
                f"{row['total_seconds']:.1f} s | {row['method'] or 'n/a'} | "
                f"{_pct(row['recall_at_10'])} | {_bytes(row['bytes_per_point'])} |"
            )
        on = [row for row in pipnn["rows"] if row["arm"] == "pipnn_on"]
        off = [row for row in pipnn["rows"] if row["arm"] == "pipnn_off"]
        if on and off:
            on_median = _median([row["graph_seconds"] for row in on])
            off_median = _median([row["graph_seconds"] for row in off])
            if (pipnn.get("flags") or {}).get("pipnn_on"):
                ratio_line = (
                    f"Median graph build: PiPNN {on_median:.2f} s, HNSW "
                    f"{off_median:.2f} s, ratio {off_median / on_median:.2f}x."
                )
            else:
                ratio_line = (
                    "PiPNN was not enabled on the on-server in this run, so the "
                    "graph build is HNSW for both and no PiPNN speedup is claimed."
                )
            lines.extend(
                [
                    "",
                    ratio_line,
                    "",
                    "Recall is low in absolute terms because the vectors are random Gaussian. "
                    "Use it as a relative graph-quality check, not as a retrieval-quality result.",
                    "",
                ]
            )
        for row in pipnn["rows"][:2]:
            if row["log"]:
                lines.append(f"- `{row['arm']}`: `{row['log'][-1][:220]}`")
        lines.append("")
    turbo = payload["results"].get("turbo")
    if turbo:
        lines.extend(
            [
                "## Turbo8 and Turbo16",
                "",
                f"{TURBO_POINTS:,} x {TURBO_DIM}. No HNSW build. This is the full "
                "synchronous REST upsert path, not an isolated codec benchmark. The vectors "
                "are precomputed; the codec is a small fraction of the per-vector cost. "
                "The float32 row is the control and the exact top-10 reference.",
                "",
                "| Version | Datatype | Upload us/vector | Total | Top-10 vs float32 | Bytes/point |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in turbo["rows"]:
            lines.append(
                f"| {row['version']} | {row['datatype']} | "
                f"{row['upload_us_per_vector']:.1f} | {row['upload_seconds']:.1f} s | "
                f"{_pct(row['top10_overlap_float32'])} | {_bytes(row['bytes_per_point'])} |"
            )
        lines.append("")
        for datatype in ("turbo16", "turbo8"):
            for version in _versions(turbo["rows"]):
                values = [
                    row["upload_us_per_vector"]
                    for row in turbo["rows"]
                    if row["version"] == version and row["datatype"] == datatype
                ]
                if values:
                    lines.append(
                        f"- {version} {datatype}: median {_median(values):.1f} us/vector"
                    )
        lines.extend(
            [
                "",
                "The PR's 2x codec claim is a single-vector AVX2 microbenchmark. "
                "This probe neither confirms nor refutes it. Quote the byte reduction "
                "and the top-10 overlap, not the upload wall clock as a codec result.",
                "",
            ]
        )
    shared = payload["results"].get("shared")
    if shared:
        lines.extend(
            [
                "## Shared filter batch",
                "",
                "30,000 points, 6 named vectors, 6 searches per batch, `limit=1000`, "
                "`with_payload=false`. The same filter object is repeated in every search.",
                "",
                "| Version | Filter | p50 | p95 |",
                "| --- | --- | --- | --- |",
            ]
        )
        for row in shared["rows"]:
            for name in ("flat", "nested", "several"):
                found = row["filters"][name]
                lines.append(
                    f"| {row['version']} | {name} | {_ms(found['p50_ms'])} | "
                    f"{_ms(found['p95_ms'])} |"
                )
        lines.append("")
    if "shared" not in payload["results"]:
        lines.extend(
            [
                "## Shared filter batch",
                "",
                "Not measured. The release's 30k x 6-vector, 1000-result shape was too expensive for this laptop demo and was stopped. No shared-filter claim.",
                "",
            ]
        )
    labels = {
        "cold_storage": "Cold storage",
        "shard_transfer": "Shard transfer",
        "turbo_codec": "Turbo codec",
    }
    lines.extend(["## Skipped, with reasons", ""])
    for key, value in payload["skipped"].items():
        lines.append(f"- {labels.get(key, key)}: {value}")
    lines.append("")
    return "\n".join(lines)


def _publish(probes: dict) -> None:
    path = RESULTS / "run.json"
    if not path.exists():
        return
    payload = json.loads(path.read_text())
    if not versions_match(payload, probes):
        return
    payload["qdrant_probes"] = probes
    path.write_text(json.dumps(payload, indent=2) + "\n")
    write_report(payload, ROOT / "results" / "fiqa-report.md")


def _versions(rows: list[dict]) -> list[str]:
    found: list[str] = []
    for row in rows:
        version = row.get("version")
        if version and version not in found:
            found.append(version)
    return found


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f} ms"


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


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
