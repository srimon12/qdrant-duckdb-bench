"""DuckDB 2.0 full-text arm and the judge.

The in-process package runs the FTS index and every metric. The SQL files
under sql/ are what actually runs.
"""

from __future__ import annotations

import time
from pathlib import Path

import duckdb

from hybrid_lake.profile import PROFILE

ROOT = Path(__file__).resolve().parents[2]
CREATE_FTS = (ROOT / "sql" / "create_fts.sql").read_text()
CREATE_FTS_DEFAULT = (ROOT / "sql" / "create_fts_default.sql").read_text()
METRICS_SQL = (ROOT / "sql" / "metrics.sql").read_text()


def connect(
    db_path: Path | None = None,
    config: dict | None = None,
) -> duckdb.DuckDBPyConnection:
    if db_path is None:
        return duckdb.connect(config=config or {})
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path), config=config or {})


def load_jsonl(con: duckdb.DuckDBPyConnection, table: str, path: Path, columns: str) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {table} AS
        SELECT * FROM read_json(
            ?,
            format = 'newline_delimited',
            columns = {columns}
        )
        """,
        [str(path)],
    )


def build_fts(con: duckdb.DuckDBPyConnection, script: str = CREATE_FTS) -> float:
    started = time.perf_counter()
    for statement in _statements(script):
        con.execute(statement)
    return time.perf_counter() - started


def search_fts(
    con: duckdb.DuckDBPyConnection,
    queries: list[tuple[str, str]],
    *,
    depth: int = 10,
) -> tuple[list[dict], float]:
    """Return ranking rows with per-query latency, and the wall time."""
    k = PROFILE["bm25_k"]
    b = PROFILE["bm25_b"]
    started = time.perf_counter()
    rows: list[dict] = []
    for query_id, text in queries:
        query_started = time.perf_counter()
        found = con.execute(
            """
            SELECT doc_id, score
            FROM (
                SELECT
                    doc_id,
                    fts_main_docs.match_bm25(doc_id, ?, k := ?, b := ?) AS score
                FROM docs
            ) AS scored
            WHERE score IS NOT NULL
            ORDER BY score DESC, doc_id
            LIMIT ?
            """,
            [text, k, b, depth],
        ).fetchall()
        latency_ms = (time.perf_counter() - query_started) * 1000
        for rank, (doc_id, score) in enumerate(found, start=1):
            rows.append(
                {
                    "arm": "duckdb_fts",
                    "query_id": query_id,
                    "doc_id": doc_id,
                    "rank": rank,
                    "score": float(score),
                    "latency_ms": latency_ms,
                }
            )
    elapsed = time.perf_counter() - started
    return rows, elapsed


def write_rankings(con: duckdb.DuckDBPyConnection, rows: list[dict]) -> None:
    con.execute(
        """
        CREATE OR REPLACE TABLE rankings (
            arm VARCHAR,
            split VARCHAR,
            query_id VARCHAR,
            doc_id VARCHAR,
            rank INTEGER,
            score DOUBLE,
            latency_ms DOUBLE
        )
        """
    )
    if not rows:
        return
    con.executemany(
        "INSERT INTO rankings VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (
                row["arm"],
                row.get("split", "test"),
                row["query_id"],
                row["doc_id"],
                row["rank"],
                row["score"],
                row.get("latency_ms", 0.0),
            )
            for row in rows
        ],
    )


def score_metrics(con: duckdb.DuckDBPyConnection, k: int) -> list[dict]:
    con.execute("CREATE OR REPLACE TABLE settings (k INTEGER)")
    con.execute("INSERT INTO settings VALUES (?)", [k])
    for statement in _statements(METRICS_SQL):
        con.execute(statement)
    found = con.execute(
        """
        SELECT arm, split, query_id, dcg, idcg, ndcg, recall, mrr
        FROM metrics
        ORDER BY split, query_id, arm
        """
    ).fetchall()
    return [
        {
            "arm": arm,
            "split": split,
            "query_id": query_id,
            "dcg": float(dcg),
            "idcg": float(idcg),
            "ndcg": float(ndcg),
            "recall": float(recall),
            "mrr": float(mrr),
        }
        for arm, split, query_id, dcg, idcg, ndcg, recall, mrr in found
    ]


def score_ndcg(con: duckdb.DuckDBPyConnection, k: int) -> list[dict]:
    con.execute("CREATE OR REPLACE TABLE settings (k INTEGER)")
    con.execute("INSERT INTO settings VALUES (?)", [k])
    for statement in _statements(METRICS_SQL):
        con.execute(statement)
    found = con.execute(
        """
        SELECT arm, split, query_id, dcg, idcg, ndcg
        FROM metrics
        ORDER BY split, query_id, arm
        """
    ).fetchall()
    return [
        {
            "arm": arm,
            "split": split,
            "query_id": query_id,
            "dcg": float(dcg),
            "idcg": float(idcg),
            "ndcg": float(ndcg),
        }
        for arm, split, query_id, dcg, idcg, ndcg in found
    ]


def avgdl(con: duckdb.DuckDBPyConnection, schema: str = "fts_main_docs") -> float:
    row = con.execute(f"SELECT avgdl FROM {schema}.stats").fetchone()
    if row is None:
        raise RuntimeError(f"No avgdl in {schema}.stats")
    return float(row[0])


def tokenize(con: duckdb.DuckDBPyConnection, text: str, schema: str = "fts_main_docs") -> list[str]:
    found = con.execute(f"SELECT unnest({schema}.tokenize(?))", [text]).fetchall()
    return [row[0] for row in found if row[0]]


def db_bytes(path: Path) -> int | None:
    if not path.exists():
        return None
    return path.stat().st_size


def _statements(script: str) -> list[str]:
    """Split a SQL file on semicolons outside of quotes. Good enough for our files."""
    parts: list[str] = []
    buf: list[str] = []
    in_quote = False
    i = 0
    while i < len(script):
        ch = script[i]
        if ch == "-" and not in_quote and script[i : i + 2] == "--":
            end = script.find("\n", i)
            if end == -1:
                break
            i = end + 1
            continue
        if ch == "'":
            in_quote = not in_quote
            buf.append(ch)
            i += 1
            continue
        if ch == ";" and not in_quote:
            statement = "".join(buf).strip()
            if statement:
                parts.append(statement)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts
