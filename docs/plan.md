# Plan

## Shape

```text
fixture jsonl
    -> DuckDB tables docs, queries, qrels
    -> fts index (sql/create_fts.sql)
    -> duckdb_fts rankings
fixture jsonl
    -> Qdrant collection hybrid_lake_v1
    -> text index, scoring bm25
    -> qdrant_text rankings
rankings + qrels
    -> sql/ndcg.sql
    -> compare to Python nDCG
    -> parquet + v1-report.md
```

DuckDB is the judge. Qdrant is one ranker. Adding an arm means returning rows of `{arm, query_id, doc_id, rank, score}` and nothing else. `assign_ranks` then sorts by score descending and `doc_id` ascending, so a tie cannot depend on server order.

## Modules

| Module | Job |
| --- | --- |
| `profile.py` | The only place `k`, `b`, cutoff, tokenizer, and shard count live |
| `duck_arm.py` | Load jsonl, build FTS, search, run `ndcg.sql` |
| `qdrant_arm.py` | REST against 1.20. No `qdrant-client` dependency |
| `scoring.py` | nDCG, overlap, tie break |
| `bench.py` | Wire the two arms, refuse a version mismatch, write results |

SQL files are executed, not copied into Python strings, except the per-query `match_bm25` call. That call takes bound parameters because the query text comes from jsonl.

## Qdrant request the bench sends

Collection:

```json
{
  "vectors": {"size": 4, "distance": "Cosine"},
  "shard_number": 1,
  "hnsw_config": {"m": 0}
}
```

Index, then points, both with `wait=true`:

```json
{
  "field_name": "text",
  "field_schema": {
    "type": "text",
    "tokenizer": "word",
    "lowercase": true,
    "scoring": {"type": "bm25"}
  }
}
```

Query:

```json
{
  "query": {"text": {"query": "<text>", "scoring": {"bm25": {"k": 1.2, "b": 0.75}}}},
  "using": "text",
  "limit": 10,
  "with_payload": true
}
```

Every point carries `vector: [1, 0, 0, 0]` and `payload.doc_id`. The vector is identical on every point. Searching it would be nonsense. `m=0` skips the graph.

Probed on 2026-10-22 against `qdrant/qdrant:v1.20.0` before this shape was frozen. A 404 on delete-collection is ignored so the first run works.

## DuckDB index

`sql/create_fts.sql` sets `stemmer='none'`, `stopwords='none'`, `lower=1`, `strip_accents=1`, `ignore='(\.|[^a-z0-9])+'`. That ignore regex is DuckDB-only. Qdrant uses the `word` tokenizer. v1 does not diff the token streams. The fixture uses space-separated letters so the gap stays hidden. FiQA will not be that kind.

`match_bm25` is wrapped in a subquery. DuckDB rejects a `WHERE` on the score alias because the expression has side effects.

## nDCG

Discount is `grade / log2(rank + 1)`. Ideal ranking uses positive grades only, ties broken by `doc_id`. The hand example lives in `tests/test_scoring.py` and `tests/test_ndcg_sql.py`. If you change the discount, both tests must move together.

## How to add the next arm

1. Add a name to the profile, or a new profile, if the arm needs different knobs. Do not bury `k` in the call site.
2. Return ranking rows. Do not compute nDCG in the arm.
3. Let `assign_ranks` overwrite `rank`.
4. Extend the report table.
5. Add one behavior test that fails if the arm regresses. The FTS test checks that `alpha beta` ranks `d2` before `d1` and drops `d4`.

## What the next corpus must look like

Same three jsonl files as `data/fixture/`: `docs.jsonl` (`doc_id`, `text`), `queries.jsonl` (`query_id`, `text`), `qrels.jsonl` (`query_id`, `doc_id`, `grade`). `bench.py` currently accepts only `--corpus fixture`. Point it at a directory once FiQA is in that shape. Keep the fixture run as the smoke test.
