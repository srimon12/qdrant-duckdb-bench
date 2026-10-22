"""DuckDB 2.0 full-text arm.

Uses the in-process `duckdb` package so a query is not charged CLI startup.
The SQL files under sql/ are what actually runs.
"""

from __future__ import annotations

import time
from pathlib import Path

import duckdb

from hybrid_lake.profile import PROFILE

ROOT = Path(__file__).resolve().parents[2]
CREATE_FTS = (ROOT / "sql" / "create_fts.sql").read_text()
NDCG_SQL = (ROOT / "sql" / "ndcg.sql").read_text()


def connect(db_path: Path | None = None) -> duckdb.DuckDBPyConnection:
    if db_path is None:
        return duckdb.connect()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path))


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


def build_fts(con: duckdb.DuckDBPyConnection) -> None:
    # execute() runs one statement. The file is a short script.
    for statement in _statements(CREATE_FTS):
        con.execute(statement)


def search_fts(con: duckdb.DuckDBPyConnection, queries: list[tuple[str, str]]) -> tuple[list[dict], float]:
    """Return ranking rows and the wall time for the whole query set."""
    k = PROFILE["bm25_k"]
    b = PROFILE["bm25_b"]
    cutoff = PROFILE["cutoff"]
    started = time.perf_counter()
    rows: list[dict] = []
    for query_id, text in queries:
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
            [text, k, b, cutoff],
        ).fetchall()
        for rank, (doc_id, score) in enumerate(found, start=1):
            rows.append(
                {
                    "arm": "duckdb_fts",
                    "query_id": query_id,
                    "doc_id": doc_id,
                    "rank": rank,
                    "score": float(score),
                }
            )
    elapsed = time.perf_counter() - started
    return rows, elapsed


def write_rankings(con: duckdb.DuckDBPyConnection, rows: list[dict]) -> None:
    con.execute(
        """
        CREATE OR REPLACE TABLE rankings (
            arm VARCHAR,
            query_id VARCHAR,
            doc_id VARCHAR,
            rank INTEGER,
            score DOUBLE
        )
        """
    )
    if not rows:
        return
    con.executemany(
        "INSERT INTO rankings VALUES (?, ?, ?, ?, ?)",
        [(r["arm"], r["query_id"], r["doc_id"], r["rank"], r["score"]) for r in rows],
    )


def score_ndcg(con: duckdb.DuckDBPyConnection, k: int) -> list[dict]:
    con.execute("CREATE OR REPLACE TABLE settings (k INTEGER)")
    con.execute("INSERT INTO settings VALUES (?)", [k])
    for statement in _statements(NDCG_SQL):
        con.execute(statement)
    found = con.execute(
        """
        SELECT arm, query_id, dcg, idcg, ndcg
        FROM ndcg
        ORDER BY query_id, arm
        """
    ).fetchall()
    return [
        {
            "arm": arm,
            "query_id": query_id,
            "dcg": float(dcg),
            "idcg": float(idcg),
            "ndcg": float(ndcg),
        }
        for arm, query_id, dcg, idcg, ndcg in found
    ]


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
