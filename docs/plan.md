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
    -> sql/metrics.sql
    -> compare to Python nDCG
    -> parquet + v1-report.md
```

DuckDB is the judge. Qdrant is one ranker. Adding an arm means returning rows of `{arm, query_id, doc_id, rank, score}` and nothing else. `assign_ranks` then sorts by score descending and `doc_id` ascending, so a tie cannot depend on server order.

## Modules

| Module | Job |
| --- | --- |
| `profile.py` | The only place `k`, `b`, cutoff, tokenizer, and shard count live |
| `duck_arm.py` | Load jsonl, build FTS, search, run `metrics.sql` |
| `qdrant_arm.py` | REST against 1.20. No `qdrant-client` dependency |
| `ext_arm.py` | Optional extension arm, lazy-imported only for explicit `--extension` runs |
| `native.py` | Python gRPC/REST baselines, batch, concurrency and write load |
| `filtered.py` | Filtered dense+text hybrid arm on FiQA |
| `extras.py` | Attach optional extension, filtered and transport probes to existing results |
| `exact.py` | Exact cosine top-k baseline for the dense arms |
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

## FiQA bench

`hybrid_lake.fiqa` is the v1.1 and v1.2 run. It keeps the fixture path untouched and uses the same ranking-row contract.

```text
BEIR FiQA-2018
    -> data/download.py -> data/fiqa/{docs,queries,qrels}.jsonl
    -> split_queries: 30% dev, 70% test, stable by sha256(query_id)
    -> DuckDB aligned FTS + DuckDB default FTS
    -> FastEmbed MiniLM -> one dense vector per document and query
    -> Qdrant text, sparse default, sparse measured-avg_len, sparse aligned, dense, hybrid
    -> rankings.parquet + metrics.parquet
    -> dev-only fusion sweep
    -> selected fusion on test
    -> arms.parquet + builds.parquet + fiqa-report.md
```

`fiqa.py` owns the orchestration. `qdrant_arm.py` owns the REST shapes. `corpus.py` owns the split. `dense.py` owns the cache. `token_diff.py` owns the tokenizer audit. `report.py` renders Markdown from `results/fiqa/run.json`, so the prose is generated from the same numbers as the Parquet.

The arm registry is data, not an if/else chain. A single arm names its kind, collection, and sparse options. A fusion arm names its prefetch mode and fusion query. The selected arm is the only fusion configuration promoted from dev to test.

## Fusion order

The order is the Qdrant tuning guide, not a preference:

1. Each leg alone on dev.
2. Default RRF at `k=2` and DBSF.
3. RRF `k` sweep over 1, 2, 5, 20, 61.
4. Weight sweep at the winning `k`.
5. The selected configuration on test, with a paired bootstrap interval.

`k` and weights are selected on dev only. A weight pair is only valid for the `k` it was measured with.

## DuckDB VSS and Qdrant 1.20.4 probes

`duckdb_vss.py` adds two arms. `duckdb_vss` builds a DuckDB HNSW index on the MiniLM vector and queries with `array_cosine_distance` and a literal `LIMIT`. `duckdb_hybrid_rrf` runs the aligned FTS leg and the VSS leg in one SQL query, fuses them with RRF `k=2` (`1/(2 + rank)`), and returns ranking rows. The same 476 test queries and qrels judge both.

The optional extension arm is separate from this standalone benchmark. `ext_arm.py` is lazy-imported only when `fiqa` receives an explicit `--extension` argument; core imports, tests, and verify never load it or look for an extension repo, binary, or gRPC port. When explicitly enabled, it loads the built `qdrant.duckdb_extension` and replays the same test queries through `qdrant_text` and `qdrant_query`. Parity requires exact IDs, f32 scores within 1e-6 relative, and nDCG equality to 1e-9. The one new ranker is `duckdb_fts_qdrant_rrf`: one DuckDB FTS leg, one Qdrant text leg through the extension, 200 candidates per leg, RRF `k=2`, top 10. Overhead is measured per query for Python REST and Rust gRPC via SQL with 10 warmups and 3 repeats. One `qdrant_batch` call per mode is measured separately and must return the same rows as the single-query path.

`exact.py` computes exact cosine top-10 over the same MiniLM vectors for a sample of test queries and reports the dense arms' recall against it. That number bounds graph approximation; it is not a relevance result.

`qdrant_bench.py` answers release claims, not FiQA quality. `--only pipnn` uses 100k x 768 synthetic vectors, one 100k-vector graph build, a high indexing threshold during upload, then a low threshold to force a fresh graph. PiPNN is disabled by default in Qdrant 1.20.4, so the probe compares a 1.20.4 on-sidecar with the flag explicitly true on 6339 against a 1.20.4 off-sidecar on 6337. `--only turbo` uses 20k x 1536 with no HNSW build and compares `turbo16`/`turbo8` on 1.20.4 and 1.20.0. `--only shared` was stopped; the 30k x 6-vector, 1000-result shape is too expensive for this laptop demo.

`make compare-up` starts the 1.20.0 sidecar, the 1.20.4 PiPNN-on sidecar and the 1.20.4 PiPNN-off sidecar. `make qdrant-probes` runs the PiPNN and Turbo probes separately (`--only pipnn`, then `--only turbo`) and writes `results/fiqa/qdrant-1.20.4.json`, which the main report loads. Scaling, tenants and probes record the same version block as the main run and are attached only when those versions match.

## Tenant probe

`tenants.py` is separate from the main FiQA run. It assigns every FiQA document to the first matching keyword tenant (mortgage, tax, retirement, investing, credit, general), builds `hybrid_lake_fiqa_tenants` with the aligned text index and a `tenant` keyword index with `is_tenant=true`, and runs the same query twice. The retrieval filter is the tenant in both. The second query adds `params.idf.corpus` with the tenant filter.

The qrels are restricted to the tenant. That matters. A query whose relevant documents span tenants cannot be judged against a tenant-filtered corpus without dropping the other tenants' positives.

The probe writes `results/fiqa/tenants.json` and `tenants.md`, then adds the section to `run.json` and the main report. It is a mechanism measurement, not a customer workload.

## What the next corpus must look like

Same three jsonl files as `data/fixture/`: `docs.jsonl` (`doc_id`, `text`), `queries.jsonl` (`query_id`, `text`), `qrels.jsonl` (`query_id`, `doc_id`, `grade`). `data/download.py` already knows FiQA and SciFact. `fiqa.py` currently writes under `results/fiqa/` and uses the FiQA collection names; a second corpus needs its own output directory and collection prefix before its numbers can sit beside FiQA. Keep the fixture run as the smoke test.
