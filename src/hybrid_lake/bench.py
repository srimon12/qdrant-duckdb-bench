"""Run the v1 fixture bench and write a report next to the Parquet."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from hybrid_lake.duck_arm import (
    ROOT,
    build_fts,
    connect,
    load_jsonl,
    score_ndcg,
    search_fts,
    write_rankings,
)
from hybrid_lake.meta import repo_path
from hybrid_lake.profile import COLLECTIONS, PROFILE
from hybrid_lake.qdrant_arm import (
    QdrantStore,
    fixture_points,
    fixture_profile_text,
)
from hybrid_lake.scoring import assign_ranks, ndcg_at_k, overlap, tie_groups

FIXTURE = ROOT / "data" / "fixture"
RESULTS = ROOT / "results"
COLLECTION = COLLECTIONS["fixture"]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Hybrid on the Lake v1 bench")
    parser.add_argument("--qdrant", default="http://127.0.0.1:6335")
    parser.add_argument("--corpus", choices=["fixture"], default="fixture")
    args = parser.parse_args(argv)
    report = run(qdrant_url=args.qdrant, corpus=args.corpus)
    print(report["report_path"])


def run(qdrant_url: str, corpus: str = "fixture") -> dict:
    if corpus != "fixture":
        raise SystemExit("This entry point runs the fixture. `make fiqa` runs FiQA.")

    duckdb_version = _duckdb_version()
    cli_version = _cli_version()
    docs = _read_jsonl(FIXTURE / "docs.jsonl")
    queries = _read_jsonl(FIXTURE / "queries.jsonl")
    qrels_rows = _read_jsonl(FIXTURE / "qrels.jsonl")

    (RESULTS / "v1.duckdb").unlink(missing_ok=True)
    con = connect(RESULTS / "v1.duckdb")
    load_jsonl(con, "docs", FIXTURE / "docs.jsonl", "{doc_id: 'VARCHAR', text: 'VARCHAR'}")
    load_jsonl(
        con,
        "queries",
        FIXTURE / "queries.jsonl",
        "{query_id: 'VARCHAR', text: 'VARCHAR'}",
    )
    load_jsonl(
        con,
        "qrels",
        FIXTURE / "qrels.jsonl",
        "{query_id: 'VARCHAR', doc_id: 'VARCHAR', grade: 'INTEGER'}",
    )
    build_fts(con)

    query_pairs = [(row["query_id"], row["text"]) for row in queries]
    duck_rows, duck_seconds = search_fts(con, query_pairs)

    store = QdrantStore(qdrant_url)
    if not store.ready():
        raise SystemExit(f"Qdrant is not ready at {qdrant_url}. Run `make up` and retry.")
    qdrant_version = store.version()
    store.create_collection(COLLECTION, dense_dim=4, hnsw_m=PROFILE["hnsw_m"])
    store.create_text_index(COLLECTION, fixture_profile_text())
    store.upsert(COLLECTION, fixture_points([(row["doc_id"], row["text"]) for row in docs]))
    store.wait_green(COLLECTION)

    qdrant_rows: list[dict] = []
    qdrant_seconds = 0.0
    for query_id, text in query_pairs:
        points, elapsed_ms = store.search_text(
            COLLECTION,
            "text",
            text,
            PROFILE["cutoff"],
            PROFILE["bm25_k"],
            PROFILE["bm25_b"],
        )
        qdrant_seconds += elapsed_ms / 1000
        for rank, point in enumerate(points, start=1):
            qdrant_rows.append(
                {
                    "arm": "qdrant_text",
                    "split": "test",
                    "query_id": query_id,
                    "doc_id": point["payload"]["doc_id"],
                    "rank": rank,
                    "score": float(point["score"]),
                    "latency_ms": elapsed_ms,
                }
            )

    rankings = assign_ranks(duck_rows + qdrant_rows)
    ties = tie_groups(rankings)
    write_rankings(con, rankings)
    sql_ndcg = score_ndcg(con, PROFILE["cutoff"])
    _check_sql_matches_python(sql_ndcg, rankings, qrels_rows)

    RESULTS.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY rankings TO '{RESULTS / 'rankings.parquet'}' (FORMAT parquet)")
    con.execute(
        f"COPY (SELECT arm, split, query_id, dcg, idcg, ndcg FROM metrics) "
        f"TO '{RESULTS / 'ndcg.parquet'}' (FORMAT parquet)"
    )
    con.close()

    summary = _summary(query_pairs, rankings, sql_ndcg)
    ratio = _score_ratio(rankings)
    payload = {
        "corpus": corpus,
        "profile": PROFILE,
        "duckdb_python": duckdb_version,
        "duckdb_cli": cli_version,
        "qdrant": qdrant_version,
        "duckdb_fts_seconds": duck_seconds,
        "qdrant_text_seconds": qdrant_seconds,
        "queries": summary,
        "ndcg": sql_ndcg,
        "score_ratio_qdrant_over_duckdb": ratio,
        "ties": ties,
    }
    (RESULTS / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    report_path = RESULTS / "v1-report.md"
    report_path.write_text(_markdown(payload))
    payload["report_path"] = repo_path(report_path)
    return payload


def _summary(queries, rankings, ndcg_rows) -> list[dict]:
    by_query: dict[str, dict[str, list[str]]] = {}
    for row in rankings:
        by_query.setdefault(row["query_id"], {}).setdefault(row["arm"], [])
        by_query[row["query_id"]][row["arm"]].append(row["doc_id"])
    ndcg_lookup = {(row["arm"], row["query_id"]): row["ndcg"] for row in ndcg_rows}
    out = []
    for query_id, _text in queries:
        arms = by_query.get(query_id, {})
        duck_ids = arms.get("duckdb_fts", [])
        qdrant_ids = arms.get("qdrant_text", [])
        out.append(
            {
                "query_id": query_id,
                "duckdb_fts": duck_ids,
                "qdrant_text": qdrant_ids,
                "overlap": overlap(duck_ids, qdrant_ids),
                "ndcg_duckdb_fts": ndcg_lookup.get(("duckdb_fts", query_id)),
                "ndcg_qdrant_text": ndcg_lookup.get(("qdrant_text", query_id)),
            }
        )
    return out


def _check_sql_matches_python(sql_ndcg, rankings, qrels_rows) -> None:
    grades: dict[tuple[str, str], dict[str, float]] = {}
    for row in qrels_rows:
        grades.setdefault(row["query_id"], {})[row["doc_id"]] = float(row["grade"])
    ranked: dict[tuple[str, str, str], list[str]] = {}
    for row in rankings:
        key = (row["arm"], row["split"], row["query_id"])
        ranked.setdefault(key, []).append(row["doc_id"])
    sql_lookup = {
        (row["arm"], row["split"], row["query_id"]): row["ndcg"] for row in sql_ndcg
    }
    for key, doc_ids in ranked.items():
        arm, _split, query_id = key
        python_score = ndcg_at_k(doc_ids, grades.get(query_id, {}), PROFILE["cutoff"])
        sql_score = sql_lookup.get(key)
        if python_score is None and sql_score is None:
            continue
        if python_score is None or sql_score is None:
            raise SystemExit(f"nDCG mismatch on {key}: python={python_score} sql={sql_score}")
        if abs(python_score - sql_score) > 1e-9:
            raise SystemExit(
                f"nDCG mismatch on {key}: python={python_score} sql={sql_score}"
            )


def _markdown(payload: dict) -> str:
    lines = [
        "# v1 fixture report",
        "",
        "Pipeline proof on the six-document fixture. These nDCG numbers are not a reason to pick an engine. The grades are editorial, the corpus is toy, and the two BM25 implementations are not the same formula even when `k` and `b` match.",
        "",
        f"DuckDB Python {payload['duckdb_python']}. DuckDB CLI {payload['duckdb_cli']}. Qdrant {payload['qdrant']}.",
        f"Profile `{payload['profile']['name']}`: stemmer none, stopwords none, lowercase, BM25 k={payload['profile']['bm25_k']}, b={payload['profile']['bm25_b']}, cutoff {payload['profile']['cutoff']}.",
        f"One Qdrant shard. HNSW `m` is {payload['profile']['hnsw_m']} because this arm does not search the dummy vector.",
        "",
        "Wall time for the whole query set, in process for DuckDB and over localhost HTTP for Qdrant. Do not read this as a latency bake-off.",
        "",
        f"- DuckDB FTS: {payload['duckdb_fts_seconds']:.4f} s",
        f"- Qdrant text: {payload['qdrant_text_seconds']:.4f} s",
        "",
        "## Ranks",
        "",
        "| Query | DuckDB FTS | Qdrant text | Overlap | nDCG DuckDB | nDCG Qdrant |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in payload["queries"]:
        lines.append(
            "| {query_id} | {duck} | {qdrant} | {overlap:.3f} | {nd} | {nq} |".format(
                query_id=row["query_id"],
                duck=" ".join(row["duckdb_fts"]) or "(none)",
                qdrant=" ".join(row["qdrant_text"]) or "(none)",
                overlap=row["overlap"],
                nd=_fmt(row["ndcg_duckdb_fts"]),
                nq=_fmt(row["ndcg_qdrant_text"]),
            )
        )
    ratio = payload.get("score_ratio_qdrant_over_duckdb")
    if ratio:
        lines.extend(
            [
                "",
                "## Score scale",
                "",
                (
                    f"On the {ratio['n']} documents both arms returned, Qdrant score / DuckDB score "
                    f"sits between {ratio['min']:.6f} and {ratio['max']:.6f} "
                    f"(mean {ratio['mean']:.6f}). ln(10) is 2.302585. "
                    "A constant factor does not reorder unequal scores. It is what you see when two BM25s "
                    "agree on tokens, document length, k, and b, and differ by log base. "
                    "A larger corpus, a different tokenizer, or a different IDF formula will not stay this tidy."
                ),
                "",
            ]
        )
    ties = payload.get("ties") or []
    if ties:
        lines.extend(["## Score ties", ""])
        for tie in ties:
            docs = " ".join(tie["doc_ids"])
            lines.append(
                f"- {tie['query_id']} / {tie['arm']}: {docs} share score {tie['score']:.6f}. "
                "Rank falls through to doc_id."
            )
        lines.append("")
    lines.extend(
        [
            "Scores are stored in `results/rankings.parquet`. They are not comparable across arms. nDCG is in `results/ndcg.parquet`. The machine-readable copy of this report is `results/run.json`.",
            "",
        ]
    )
    return "\n".join(lines)


def _score_ratio(rankings: list[dict]) -> dict | None:
    """Qdrant score divided by DuckDB score on docs both arms returned."""
    paired: dict[tuple[str, str], dict[str, float]] = {}
    for row in rankings:
        paired.setdefault((row["query_id"], row["doc_id"]), {})[row["arm"]] = row["score"]
    ratios = []
    for scores in paired.values():
        duck = scores.get("duckdb_fts")
        qdrant = scores.get("qdrant_text")
        if duck and qdrant:
            ratios.append(qdrant / duck)
    if not ratios:
        return None
    return {
        "n": len(ratios),
        "min": min(ratios),
        "max": max(ratios),
        "mean": sum(ratios) / len(ratios),
    }


def _fmt(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _duckdb_version() -> str:
    import duckdb

    version = duckdb.__version__
    if not version.startswith("2.0"):
        raise SystemExit(f"Python duckdb is {version}. This bench requires 2.0.x.")
    return version


def _cli_version() -> str:
    try:
        out = subprocess.check_output(
            ["duckdb", "-no-agent", "--version"],
            text=True,
            stderr=subprocess.STDOUT,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        return f"unavailable ({exc})"
    return " ".join(out.split())


if __name__ == "__main__":
    main()
