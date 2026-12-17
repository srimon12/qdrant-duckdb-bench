"""Measure per-tenant BM25 statistics on a synthetic FiQA tenant split.

The retrieval filter is the same in both arms. The only change is
`params.idf.corpus`, which scopes IDF and average document length to the
tenant. The assignment is a keyword taxonomy, not a customer workload.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

from hybrid_lake.corpus import load
from hybrid_lake.duck_arm import ROOT
from hybrid_lake.fiqa import Judge
from hybrid_lake.meta import machine, utc_now, versions, versions_match
from hybrid_lake.profile import COLLECTIONS, TEXT_PROFILES
from hybrid_lake.qdrant_arm import QdrantStore
from hybrid_lake.report import write_report
from hybrid_lake.scoring import paired_bootstrap, percentile

RESULTS = ROOT / "results" / "fiqa"
RULES = [
    ("mortgage", re.compile(r"mortgage|refinanc|home loan|home equity", re.I)),
    ("tax", re.compile(r"\btax(es|ed|ation)?\b|\birs\b|deduction", re.I)),
    ("retirement", re.compile(r"retirement|\b401k\b|pension|\bira\b", re.I)),
    ("investing", re.compile(r"\bstock(s)?\b|invest|portfolio|equity|bond", re.I)),
    ("credit", re.compile(r"credit card|credit score|credit report|\bloan(s)?\b|\bdebt\b", re.I)),
]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qdrant", default="http://127.0.0.1:6335")
    args = parser.parse_args(argv)
    run(qdrant_url=args.qdrant)


def run(qdrant_url: str) -> dict:
    corpus = load("fiqa")
    tenant_of = {doc["doc_id"]: _tenant(doc["text"]) for doc in corpus.docs}
    counts = Counter(tenant_of.values())

    store = QdrantStore(qdrant_url)
    if not store.ready():
        raise SystemExit(f"Qdrant is not ready at {qdrant_url}. Run `make up` and retry.")
    qdrant_version = store.version()
    build = _build(store, corpus, tenant_of)
    query_by_id = {row["query_id"]: row for row in corpus.queries}

    rows = []
    for tenant in sorted(counts, key=lambda name: (counts[name], name)):
        tenant_qrels = [
            row
            for row in corpus.qrels
            if tenant_of.get(row["doc_id"]) == tenant and row["grade"] > 0
        ]
        query_ids = sorted({row["query_id"] for row in tenant_qrels if row["query_id"] in query_by_id})
        if not query_ids:
            continue
        pairs = [(query_id, query_by_id[query_id]["text"]) for query_id in query_ids]
        print(f"{tenant}: docs={counts[tenant]:,} queries={len(query_ids)}", flush=True)
        judge = Judge(tenant_qrels)
        global_rows = _run(store, tenant, pairs, idf=False, arm="global")
        tenant_rows = _run(store, tenant, pairs, idf=True, arm="tenant")
        global_summary = judge.summary(global_rows, "global", "test")
        tenant_summary = judge.summary(tenant_rows, "tenant", "test")
        delta = paired_bootstrap(
            judge.per_query(tenant_rows, "tenant", "test"),
            judge.per_query(global_rows, "global", "test"),
            samples=1000,
            seed=42,
        )
        rows.append(
            {
                "tenant": tenant,
                "docs": counts[tenant],
                "queries": len(query_ids),
                "relevant": len(tenant_qrels),
                "global": global_summary | {
                    "p50_ms": percentile(_latencies(global_rows), 0.5),
                    "p95_ms": percentile(_latencies(global_rows), 0.95),
                },
                "tenant_stats": tenant_summary | {
                    "p50_ms": percentile(_latencies(tenant_rows), 0.5),
                    "p95_ms": percentile(_latencies(tenant_rows), 0.95),
                },
                "delta": delta,
            }
        )

    payload = {
        "generated_at": utc_now(),
        "machine": machine(),
        "versions": versions(qdrant_version, store.commit()),
        "build": build,
        "rows": rows,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "tenants.json").write_text(json.dumps(payload, indent=2) + "\n")
    path = RESULTS / "tenants.md"
    path.write_text(_markdown(payload))
    _publish(payload)
    print(path)
    return payload


def _build(store: QdrantStore, corpus, tenant_of: dict[str, str]) -> dict:
    collection = COLLECTIONS["fiqa_tenants"]
    started = time.perf_counter()
    create_seconds = store.create_collection(collection, dense_dim=4, hnsw_m=0)
    index_seconds = store.create_text_index(collection, TEXT_PROFILES["aligned"]["qdrant"])
    tenant_index_seconds = store.create_keyword_index(collection, "tenant", is_tenant=True)
    points = [
        {
            "id": index,
            "vector": {"dense": [1.0, 0.0, 0.0, 0.0]},
            "payload": {
                "doc_id": doc["doc_id"],
                "text": doc["text"],
                "tenant": tenant_of[doc["doc_id"]],
            },
        }
        for index, doc in enumerate(corpus.docs, start=1)
    ]
    upsert_seconds = store.upsert(collection, points)
    green_seconds = store.wait_green(collection)
    disk = store.snapshot_bytes(collection)
    stats = store.stats(collection)
    points_count = int(stats.get("points_count") or 0)
    return {
        "collection": collection,
        "points": points_count,
        "build_seconds": time.perf_counter() - started,
        "create_seconds": create_seconds,
        "text_index_seconds": index_seconds,
        "tenant_index_seconds": tenant_index_seconds,
        "upsert_seconds": upsert_seconds,
        "green_seconds": green_seconds,
        "bytes_total": disk,
        "bytes_per_point": (disk / points_count) if disk and points_count else None,
    }


def _tenant(text: str) -> str:
    for name, pattern in RULES:
        if pattern.search(text):
            return name
    return "general"


def _run(store: QdrantStore, tenant: str, pairs, *, idf: bool, arm: str) -> list[dict]:
    tenant_filter = {"must": [{"key": "tenant", "match": {"value": tenant}}]}
    params = {"idf": {"corpus": tenant_filter}} if idf else None
    for query_id, text in pairs[:10]:
        _query(store, tenant_filter, text, params)
    rows = []
    for query_id, text in pairs:
        points, latency_ms = _query(store, tenant_filter, text, params)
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
    return rows


def _query(store: QdrantStore, tenant_filter: dict, text: str, params: dict | None):
    body = {
        "query": {
            "text": {
                "query": text,
                "scoring": {"bm25": {"k": 1.2, "b": 0.75}},
            }
        },
        "using": "text",
        "filter": tenant_filter,
        "limit": 10,
        "with_payload": True,
    }
    if params:
        body["params"] = params
    return store.query(COLLECTIONS["fiqa_tenants"], body)


def _latencies(rows: list[dict]) -> list[float]:
    found: dict[str, float] = {}
    for row in rows:
        found.setdefault(row["query_id"], row["latency_ms"])
    return list(found.values())


def _publish(tenants: dict) -> None:
    path = RESULTS / "run.json"
    if not path.exists():
        return
    payload = json.loads(path.read_text())
    if not versions_match(payload, tenants):
        return
    payload["tenants"] = tenants
    path.write_text(json.dumps(payload, indent=2) + "\n")
    write_report(payload, ROOT / "results" / "fiqa-report.md")


def _markdown(payload: dict) -> str:
    lines = [
        "# Per-tenant BM25 statistics on FiQA",
        "",
        "The retrieval filter is the tenant in both arms. The only change is `params.idf.corpus`, which scopes IDF and average document length to the tenant. The tenant assignment is a keyword taxonomy, not a customer workload.",
        "",
        "| Tenant | Docs | Queries | Scored | Relevant | nDCG global | nDCG tenant | Delta | 95% CI |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in payload["rows"]:
        delta = row["delta"] or {}
        lines.append(
            f"| {row['tenant']} | {row['docs']:,} | {row['queries']} | {row['global']['n_queries']} | {row['relevant']} | "
            f"{_num(row['global']['ndcg'])} | {_num(row['tenant_stats']['ndcg'])} | "
            f"{_signed(delta.get('mean'))} | [{_signed(delta.get('low'))}, {_signed(delta.get('high'))}] |"
        )
    lines.extend(
        [
            "",
            "The assignment uses keyword rules in priority order: mortgage, tax, retirement, investing, credit, then general. A document lands in the first matching tenant. The queries are global FiQA queries whose positive qrels fall in the tenant. The qrels are restricted to the tenant.",
            "",
            "Read a negative delta as tenant-scoped statistics scoring lower than shard-wide statistics. A positive delta means the global statistics were the distortion. An interval that crosses zero means the split did not separate the two settings.",
            "",
            f"Build: {payload['build']['points']:,} points in {payload['build']['build_seconds']:.1f} s, {_bytes(payload['build']['bytes_per_point'])} per point.",
            "",
        ]
    )
    return "\n".join(lines)


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _signed(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.4f}"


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
