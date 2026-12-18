"""Verify the FiQA report against its Parquet and run.json.

Run after `make fiqa`. A mismatch means a table in the report or the Parquet
drifted from the run that produced it.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "fiqa"


def main() -> None:
    payload = json.loads((RESULTS / "run.json").read_text())
    con = duckdb.connect()
    arms = {
        (row[0], row[1]): row
        for row in con.execute(
            """
            SELECT arm, split, n_queries, ndcg, recall, mrr,
                   build_seconds, bytes_per_point, points, collection,
                   p50_ms, p95_ms
            FROM read_parquet(?)
            """,
            [str(RESULTS / "arms.parquet")],
        ).fetchall()
    }
    builds = {
        row[0]: row
        for row in con.execute(
            """
            SELECT collection, points, build_seconds, bytes_per_point
            FROM read_parquet(?)
            """,
            [str(RESULTS / "builds.parquet")],
        ).fetchall()
    }
    metrics = {
        (row[0], row[1]): row
        for row in con.execute(
            """
            SELECT arm, split, count(*), avg(ndcg), avg(recall), avg(mrr)
            FROM read_parquet(?)
            GROUP BY arm, split
            """,
            [str(RESULTS / "metrics.parquet")],
        ).fetchall()
    }

    for row in payload["arms"]:
        key = (row["arm"], row["split"])
        found = arms.get(key)
        assert found is not None, f"missing arms row {key}"
        assert found[2] == row["n_queries"], f"n_queries mismatch {key}"
        for index, name in ((3, "ndcg"), (4, "recall"), (5, "mrr")):
            assert abs(found[index] - row[name]) < 1e-9, f"{name} mismatch {key}"
        aggregate = metrics.get(key)
        assert aggregate is not None, f"missing metrics row {key}"
        assert aggregate[2] == row["n_queries"], f"metrics count mismatch {key}"
        for index, name in ((3, "ndcg"), (4, "recall"), (5, "mrr")):
            assert abs(aggregate[index] - row[name]) < 1e-9, f"aggregate {name} mismatch {key}"
        build = builds.get(row["collection"])
        assert build is not None, f"missing build {row['collection']}"
        if row["build_seconds"] is not None:
            assert abs(build[2] - row["build_seconds"]) < 1e-9, f"build time mismatch {key}"
        if row["bytes_per_point"] is not None:
            assert abs(build[3] - row["bytes_per_point"]) < 1e-9, f"bytes mismatch {key}"

    scale = _score_scale(con)
    expected = payload["score_scale"]["duckdb_fts_aligned_vs_qdrant_text"]
    assert scale["n"] == expected["n"], "score scale count mismatch"
    assert abs(scale["median"] - expected["median"]) < 1e-12, "score scale median mismatch"
    assert abs(scale["stdev"] - expected["stdev"]) < 1e-12, "score scale stdev mismatch"
    assert (
        abs(scale["within_1pct_of_median"] - expected["within_1pct_of_median"]) < 1e-12
    ), "score scale share mismatch"

    report = (ROOT / "results" / "fiqa-report.md").read_text()
    assert "## Main table, held-out test split" in report, "report missing main table"
    assert "Selected. RRF at k=" in report, "report missing selection"
    assert "## Scale probe" in report, "report missing scale probe"

    _verify_fusion(payload, report)
    _verify_scaling(payload, report)
    _verify_probes(payload, report)
    _verify_exact(payload, report)
    extension = payload.get("extension") or {}
    if extension.get("status") == "ok":
        _verify_extension(extension, report, arms, metrics)
    _verify_filtered(payload, report, arms, metrics)
    _verify_transport(payload, report)

    tenants = payload.get("tenants")
    if tenants:
        on_disk = json.loads((RESULTS / "tenants.json").read_text())
        assert tenants["rows"] == on_disk["rows"], "tenant rows drifted from tenants.json"
        for row in tenants["rows"]:
            delta = row["delta"]
            assert delta["low"] <= delta["mean"] <= delta["high"], (
                f"tenant CI does not contain the mean: {row['tenant']}"
            )
        assert "## Per-tenant statistics" in report, "report missing tenant section"

    print(
        f"OK arms={len(payload['arms'])} metrics={sum(row[2] for row in metrics.values())} "
        f"scale_n={scale['n']} tenants={len(tenants['rows']) if tenants else 0} "
        f"extension={extension.get('status', 'absent')}"
    )


def _verify_fusion(payload: dict, report: str) -> None:
    fusion = payload.get("fusion") or {}
    sweep = fusion.get("k_sweep") or []
    assert sweep, "fusion k sweep missing"
    for row in sweep:
        assert f"k={row['k']}" in report, f"report missing RRF k={row['k']}"
        assert f"{row['ndcg']:.4f}" in report, f"report missing k={row['k']} nDCG"
    selected = fusion.get("selected") or {}
    assert selected.get("k") in [row["k"] for row in sweep], "selected k not in the sweep"
    weights = fusion.get("weight_sweep") or []
    assert weights, "fusion weight sweep missing"
    marker = next(
        (
            row
            for row in weights
            if row["k"] == selected.get("k") and row["weights"] == selected.get("weights")
        ),
        None,
    )
    assert marker is not None, "selected weights are not in the weight sweep"
    assert f"{marker['ndcg']:.4f}" in report, "report missing selected weight nDCG"


def _verify_scaling(payload: dict, report: str) -> None:
    scaling = payload.get("scaling")
    if not scaling:
        return
    on_disk = json.loads((RESULTS / "scaling.json").read_text())
    assert scaling["rows"] == on_disk["rows"], "scaling rows drifted from scaling.json"
    for row in scaling["rows"]:
        assert f"{row['docs']:,}" in report, f"report missing {row['docs']} documents"
        assert f"{row['duckdb']['p95_ms']:.2f} ms" in report, "report missing DuckDB p95"
        assert f"{row['qdrant']['p95_ms']:.2f} ms" in report, "report missing Qdrant p95"


def _verify_probes(payload: dict, report: str) -> None:
    probes = payload.get("qdrant_probes")
    if not probes:
        return
    on_disk = json.loads((RESULTS / "qdrant-1.20.4.json").read_text())
    assert probes == on_disk, "probe payload drifted from qdrant-1.20.4.json"
    results = probes.get("results") or {}
    pipnn = results.get("pipnn") or {}
    if pipnn.get("rows"):
        assert "### PiPNN" in report, "report missing PiPNN section"
        on = [row["graph_seconds"] for row in pipnn["rows"] if row["arm"] == "pipnn_on"]
        off = [row["graph_seconds"] for row in pipnn["rows"] if row["arm"] == "pipnn_off"]
        if on and off and (pipnn.get("flags") or {}).get("pipnn_on"):
            ratio = statistics.median(off) / statistics.median(on)
            assert f"{ratio:.2f}x faster with PiPNN" in report, "report missing PiPNN ratio"
    if results.get("turbo"):
        assert "### Turbo8 and Turbo16" in report, "report missing Turbo section"


def _verify_exact(payload: dict, report: str) -> None:
    exact_recall = payload.get("exact_recall")
    if not exact_recall:
        return
    assert "## Dense recall against exact kNN" in report, "report missing exact kNN section"
    for arm, found in (exact_recall.get("arms") or {}).items():
        value = found.get("recall_at_k")
        assert value is not None and 0.0 <= value <= 1.0, f"bad exact recall for {arm}"
        assert f"{value * 100:.1f}%" in report, f"report missing exact recall for {arm}"


def _verify_extension(
    extension: dict,
    report: str,
    arms: dict,
    metrics: dict,
) -> None:
    assert "## Extension transport" in report, "report missing extension section"
    versions = extension.get("versions") or {}
    build_commit = versions.get("build_commit")
    repo_head = versions.get("repo_head")
    assert build_commit, "extension build_commit missing"
    assert repo_head, "extension repo_head missing"
    assert f"`{build_commit}`" in report, "report missing extension build_commit"
    assert f"`{repo_head}`" in report, "report missing extension repo_head"
    parity = extension.get("parity") or {}
    for name, found in parity.items():
        assert found["ids_exact"], f"{name} parity ids not exact"
        assert found["scores_within_tolerance"], f"{name} parity scores out of tolerance"
        assert (
            abs(found["ndcg_rest"] - found["ndcg_extension"]) <= 1e-9
        ), f"{name} parity nDCG differs"
    dense = parity.get("dense") or {}
    assert dense.get("rest_params") == "hnsw_ef=128", "dense parity query shape changed"
    default = dense.get("vs_default") or {}
    assert default.get("queries") == 476, "dense vs_default query count changed"
    assert default.get("n_id_mismatches") == 12, "dense vs_default mismatch count changed"
    assert "12 of 476" in report, "report missing dense vs_default comparison"
    overhead = extension.get("overhead") or {}
    assert overhead.get("single_query"), "extension overhead rows missing"
    for row in overhead["single_query"]:
        assert row["samples"] == row["queries"] * overhead["repeats"], (
            "extension sample count does not match queries x repeats"
        )
        assert row["min_ms"] <= row["p50_ms"] <= row["p95_ms"] <= row["max_ms"], (
            "extension latency spread is inconsistent"
        )
        assert f"{row['p50_ms']:.2f} ms" in report, "report missing overhead p50"
        assert f"{row['p95_ms']:.2f} ms" in report, "report missing overhead p95"
    batch = extension.get("batch") or {}
    if batch.get("status") == "ok":
        limit = int(overhead.get("limit") or 10)
        for mode in ("text", "dense"):
            found = batch[mode]
            assert found["matches_single"], f"batch {mode} rows differ from single-query"
            assert found["rows"] == found["queries"] * limit, (
                f"batch {mode} row count is not queries x limit"
            )
            assert found["calls"] == 1, f"batch {mode} artifact records more than one call"
            evidence = found.get("server_evidence") or {}
            assert evidence.get("delta") == 1, (
                f"batch {mode} server evidence does not show one call: {evidence}"
            )
            assert f"{found['total_ms']:.2f} ms" in report, "report missing batch total"
            assert f"{found['per_query_ms']:.2f} ms" in report, "report missing batch per query"
    fusion = extension.get("fusion") or {}
    summary = fusion.get("test") or {}
    aggregate = metrics.get(("duckdb_fts_qdrant_rrf", "test"))
    assert aggregate is not None, "fusion arm missing from metrics"
    assert aggregate[2] == summary["n_queries"], "fusion query count mismatch"
    assert abs(aggregate[3] - summary["ndcg"]) < 1e-9, "fusion nDCG mismatch"
    assert ("duckdb_fts_qdrant_rrf", "test") in arms, "fusion arm missing from arms.parquet"


def _verify_filtered(payload: dict, report: str, arms: dict, metrics: dict) -> None:
    filtered = payload.get("filtered")
    if not filtered:
        return
    assert "## Filtered hybrid arm" in report, "report missing filtered hybrid section"
    info = filtered.get("filter") or {}
    assert f"{int(info['documents']):,}" in report, "report missing filtered document count"
    assert "collection indexes all" in report, "report missing indexed-collection clarification"
    for key, total_key, coverage_key in (
        ("positive_qrels_test", "positive_qrels_total_test", "positive_qrel_coverage_test"),
        ("positive_qrels_all", "positive_qrels_total_all", "positive_qrel_coverage_all"),
    ):
        assert f"{int(info[key]):,}" in report, f"report missing filtered {key}"
        assert f"{int(info[total_key]):,}" in report, f"report missing filtered {total_key}"
        assert f"{info[coverage_key] * 100:.1f}%" in report, (
            f"report missing filtered {coverage_key}"
        )
    assert info["positive_qrels_test"] == 293, "filtered test qrel coverage changed"
    assert info["positive_qrels_total_test"] == 1279, "filtered test qrel total changed"
    assert abs(info["positive_qrel_coverage_test"] - 293 / 1279) < 1e-12
    assert filtered.get("collection_points") == 57638, "filtered collection point count changed"
    for arm_name in (
        "qdrant_filtered_dense",
        "qdrant_filtered_text",
        "qdrant_filtered_hybrid",
    ):
        row = arms.get((arm_name, "test"))
        assert row is not None, f"missing filtered arm {arm_name}"
        aggregate = metrics.get((arm_name, "test"))
        assert aggregate is not None, f"missing filtered metrics {arm_name}"
        assert aggregate[2] == row[2], f"filtered count mismatch {arm_name}"
        for index, name in ((3, "ndcg"), (4, "recall"), (5, "mrr")):
            assert abs(aggregate[index] - row[index]) < 1e-9, f"filtered {name} mismatch {arm_name}"
        assert f"{row[3]:.4f}" in report, f"report missing filtered nDCG {arm_name}"
        assert f"{row[10]:.2f} ms" in report, f"report missing filtered p50 {arm_name}"
        assert f"{row[11]:.2f} ms" in report, f"report missing filtered p95 {arm_name}"


def _verify_transport(payload: dict, report: str) -> None:
    transport = payload.get("transport")
    if not transport:
        return
    assert "## Transport baselines, batch, concurrency, and write load" in report
    assert "### Single-query transport" in report
    assert "### Batch transport" in report
    assert "### Concurrency" in report
    assert "### Write-load maintenance" in report
    client = transport.get("python_client") or {}
    assert f"{client.get('package')}=={client.get('version')}" in report, "report missing python client version"
    repeats = transport.get("repeats")
    assert repeats and repeats >= 3, "transport repeats must be at least 3"
    single = transport.get("single_query") or []
    assert {row["path"] for row in single} >= {"python_rest", "python_grpc", "rust_grpc_sql"}
    assert {row["arm"] for row in single} >= {"text", "dense"}
    for row in single:
        assert row["samples"] == row["queries"] * repeats, "single-query sample count mismatch"
        assert row["min_ms"] <= row["p50_ms"] <= row["p95_ms"] <= row["max_ms"], (
            "single-query latency spread is inconsistent"
        )
        assert row.get("measurement") == "end_to_end"
        for key in ("p50_ms", "p95_ms", "min_ms", "max_ms"):
            assert f"{row[key]:.2f} ms" in report, f"report missing transport {key}"
    batch = transport.get("batch") or {}
    expected_batch = {
        "python_rest": ("rest", "/points/query/batch"),
        "python_grpc": ("grpc", "/qdrant.Points/QueryBatch"),
        "rust_grpc_sql": ("grpc", "/qdrant.Points/QueryBatch"),
    }
    for mode in ("text", "dense"):
        for path, (protocol, match) in expected_batch.items():
            found = (batch.get(mode) or {}).get(path)
            assert found is not None, f"missing batch row {mode}/{path}"
            assert found["rows"] == found["queries"] * batch["limit"], f"batch row count {mode}/{path}"
            assert found["matches_single"], f"batch rows differ from single {mode}/{path}"
            assert found["calls"] == 1, f"batch calls not one {mode}/{path}"
            evidence = found.get("server_evidence") or {}
            assert evidence.get("protocol") == protocol, f"batch protocol {mode}/{path}: {evidence}"
            assert evidence.get("match") == match, f"batch match {mode}/{path}: {evidence}"
            assert evidence.get("delta") == 1, f"batch server evidence {mode}/{path}: {evidence}"
            assert f"{found['total_ms']:.2f} ms" in report, f"report missing batch total {mode}/{path}"
            assert f"{found['per_query_ms']:.2f} ms" in report, f"report missing batch per query {mode}/{path}"
    concurrency = transport.get("concurrency") or {}
    rows = concurrency.get("rows") or []
    assert [row["clients"] for row in rows] == [1, 4, 16], "concurrency clients mismatch"
    for row in rows:
        assert row["requests"] == row["clients"] * row["requests_per_client"], (
            "concurrency request count mismatch"
        )
        assert row["errors"] == 0, f"concurrency errors for {row['clients']} clients"
        assert row["qps"] and row["qps"] > 0
        assert row["p50_ms"] <= row["p95_ms"] <= row["p99_ms"], "concurrency spread inconsistent"
        assert f"{row['elapsed_seconds']:.2f} s" in report
        assert f"{row['qps']:.2f}" in report
        for key in ("p50_ms", "p95_ms", "p99_ms"):
            assert f"{row[key]:.2f} ms" in report, f"report missing concurrency {key}"
    writes = transport.get("write_load") or {}
    baseline = writes.get("memory_resident_baseline_bytes")
    assert baseline is not None and baseline > 0, "write-load memory baseline missing"
    assert writes.get("memory_resident_initial_delta_bytes") is not None
    assert writes.get("memory_resident_delta_bytes") is not None
    assert "shared Qdrant server process RSS" in report, "report missing shared-process memory caveat"
    assert _bytes(baseline) in report, "report missing write-load memory baseline"
    assert _signed_bytes(writes["memory_resident_initial_delta_bytes"]) in report
    assert _signed_bytes(writes["memory_resident_delta_bytes"]) in report
    phases = writes.get("phases") or []
    assert [phase["phase"] for phase in phases] == [
        "initial_upsert",
        "update_existing",
        "delete",
        "reinsert_new_ids",
    ], "write-load phases mismatch"
    for phase in phases:
        delta = phase.get("memory_resident_delta_bytes")
        assert delta is not None, f"write-load phase missing RSS delta: {phase.get('phase')}"
        assert f"{phase['seconds']:.2f} s" in report
        assert f"{phase['green_seconds']:.2f} s" in report
        assert f"{phase['indexed_seconds']:.2f} s" in report
        assert _signed_bytes(delta) in report
        assert _bytes(phase.get("bytes_total")) in report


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


def _signed_bytes(value: float | None) -> str:
    if value is None:
        return "n/a"
    sign = "+" if value >= 0 else "-"
    return f"{sign}{_bytes(abs(value))}"


def _score_scale(con) -> dict:
    rows = con.execute(
        """
        SELECT query_id, doc_id,
               max(CASE WHEN arm = 'duckdb_fts_aligned' THEN score END) AS duckdb,
               max(CASE WHEN arm = 'qdrant_text' THEN score END) AS qdrant
        FROM read_parquet(?)
        WHERE split = 'test'
        GROUP BY query_id, doc_id
        """,
        [str(RESULTS / "rankings.parquet")],
    ).fetchall()
    ratios = [qdrant / duckdb for _query, _doc, duckdb, qdrant in rows if duckdb and qdrant]
    median = statistics.median(ratios)
    return {
        "n": len(ratios),
        "median": median,
        "stdev": statistics.pstdev(ratios),
        "within_1pct_of_median": sum(
            1 for ratio in ratios if abs(ratio - median) / median <= 0.01
        )
        / len(ratios),
    }


if __name__ == "__main__":
    main()
