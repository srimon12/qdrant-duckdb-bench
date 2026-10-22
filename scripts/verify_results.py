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
                   build_seconds, bytes_per_point, points, collection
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
        f"scale_n={scale['n']} tenants={len(tenants['rows']) if tenants else 0}"
    )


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
