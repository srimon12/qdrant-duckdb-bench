# Handover

Date: 2026-10-23. Machine: this Mac, arm64, Docker via OrbStack. The folder is outside the duckdb-2-skills repo:

`/Users/user/Desktop/Srimon/hybrid-on-the-lake`

## What ran

```bash
make test
make bench
make fiqa
make scaling
make tenants
```

`make test` ran 25 unit tests. `make bench` wrote the fixture report. `make fiqa` wrote the FiQA report and Parquet. The scaling probe wrote `results/fiqa/scaling.md` and updated the main report with the scale section.

Versions: DuckDB Python 2.0.0, DuckDB CLI v2.0.0 (Cyanoptera) `d54cbbe3df`, Qdrant `qdrant/qdrant:v1.20.0` commit `222b2e44ab1c3f17e8246396ead6558e45041df7`, FastEmbed 0.9.0, `sentence-transformers/all-MiniLM-L6-v2` (384d).

## The FiQA result

57,638 documents, 648 judged queries, 172 dev, 476 test.

| Arm | nDCG@10 | p95 | Build | Bytes/point |
| --- | --- | --- | --- | --- |
| DuckDB FTS aligned | 0.2406 | 51.3 ms | 1.6 s | 1.8 KB |
| DuckDB FTS defaults | 0.2477 | 18.3 ms | 3.1 s | 1.6 KB |
| Qdrant text BM25 | 0.2406 | 4.5 ms | 4.2 s | 2.4 KB |
| Qdrant sparse, `avg_len=256` | 0.2513 | 4.5 ms | 5.3 s | 2.5 KB |
| Qdrant sparse, measured `avg_len` | 0.2528 | 4.7 ms | 5.5 s | 2.5 KB |
| Qdrant sparse aligned | 0.2407 | 4.2 ms | 5.2 s | 5.4 KB |
| Qdrant dense MiniLM | 0.3665 | 5.9 ms | 16.5 s | 8.9 KB |
| Dense + text RRF `k=2` | 0.3713 | 7.4 ms | 23.0 s | 12.6 KB |
| Dense + text DBSF | 0.3794 | 7.3 ms | 23.0 s | 12.6 KB |
| Selected RRF `k=5`, 2:1 | 0.3777 | 8.2 ms | 23.0 s | 12.6 KB |

The aligned DuckDB and Qdrant text arms are the same ranker. The score ratio on 4,759 shared hits is `ln(10)`, median 2.3026, standard deviation 0.0005. The 50-document token diff is an exact match for the aligned profile.

The selected fusion beats dense by `+0.0112` nDCG, 95% CI `[-0.0062, +0.0284]`, with 110 wins, 135 losses, and 231 ties. The interval crosses zero. DBSF scored 0.3794 on test, 0.0017 above the selected RRF, but it scored lower on dev. Quote the dev-selected config, not the test-best config.

The scale probe: DuckDB p95 16.4 ms at 10k, 26.8 ms at 25k, 50.0 ms at 57,638. Qdrant p95 5.0, 4.9, 5.2 ms. DuckDB builds 0.3, 0.8, 1.6 s. Qdrant builds 1.0, 1.8, 4.2 s.

## The tenant result

Synthetic keyword tenants on FiQA: mortgage, tax, retirement, investing, credit, general. 1,547 to 31,360 documents. The retrieval filter is the tenant in both arms; the only change is `params.idf.corpus`.

| Tenant | Docs | Queries | nDCG global | nDCG tenant | Delta | 95% CI |
| --- | --- | --- | --- | --- | --- | --- |
| retirement | 1,547 | 56 | 0.3680 | 0.3780 | +0.0100 | [-0.0212, +0.0370] |
| mortgage | 2,744 | 92 | 0.2821 | 0.2639 | -0.0183 | [-0.0394, +0.0059] |
| credit | 3,783 | 79 | 0.2401 | 0.2440 | +0.0039 | [-0.0108, +0.0210] |
| tax | 7,869 | 202 | 0.3149 | 0.3281 | +0.0131 | [-0.0020, +0.0282] |
| investing | 10,335 | 326 | 0.2875 | 0.2792 | -0.0082 | [-0.0185, +0.0011] |
| general | 31,360 | 244 | 0.2475 | 0.2523 | +0.0048 | [-0.0057, +0.0155] |

Every interval crosses zero. The largest absolute change is mortgage at -0.0183. The smallest tenant gains +0.0100. The direction flips by tenant. The mechanism is real; this split cannot separate the two settings. The assignment is synthetic, so do not call it a customer workload.

## Where to start next

1. Publish the post. The draft is `blog/draft.md`. It quotes only the FiQA artifacts, the scale probe, and the tenant probe. If a number changes, rerun the affected command and `python -m hybrid_lake.report results/fiqa/run.json`.
2. Optional: a second labeled corpus. `data/download.py` knows SciFact. `fiqa.py` writes to `results/fiqa/` and uses the FiQA collection names, so a second corpus needs its own output directory and collection prefix before its numbers can sit beside FiQA.
3. Optional: pgvector via DuckDB `CONNECT`, then TurboQuant under write load. Both are in `docs/roadmap.md`.

## Files you will touch first

- `src/hybrid_lake/fiqa.py` to add an arm or a corpus.
- `src/hybrid_lake/qdrant_arm.py` for a new Qdrant query shape.
- `src/hybrid_lake/report.py` for a new table. Keep the report generated from `results/fiqa/run.json`.
- `src/hybrid_lake/scaling.py` for a new row-count probe.
- `sql/metrics.sql` if a metric changes. The Python cross-check in `fiqa.py` must move with it.
- `src/hybrid_lake/profile.py` for a knob. Do not bury `k`, `b`, or the model name at a call site.

## Known sharp edges

- `make fiqa` recreates the `hybrid_lake_fiqa_text`, `hybrid_lake_fiqa_sparse_*`, `hybrid_lake_fiqa_dense`, and `hybrid_lake_fiqa_hybrid` collections. It deletes only those names. It does not touch `hybrid_lake_v1` or the Qdrant on 6333.
- `make tenants` recreates `hybrid_lake_fiqa_tenants` with 57,638 text points and a `tenant` keyword index. It does not touch the other FiQA collections.
- The scaling probe reuses the 57k `hybrid_lake_fiqa_text` collection and the 57k aligned DuckDB file. It creates `hybrid_lake_fiqa_scale_10000` and `hybrid_lake_fiqa_scale_25000`. Those are left for inspection.
- The embedding cache is `data/fiqa/dense_docs.npy` and `dense_queries.npy`. The full doc embed took about 21 minutes on this machine. Do not delete the cache casually.
- The first `make fiqa` on a fresh machine downloads the model and embeds the corpus. It is the long step, not the indexing.
- The Qdrant version gate requires 1.20.x. The fixture and FiQA runs fail on another version by design.
- `results/fiqa/*.duckdb` and `results/fiqa/scale/` are gitignored. The Parquet, JSON, Markdown, and `scaling.json` are committed.
- The token diff approximates Qdrant's `word` tokenizer in Python. Qdrant does not expose its index terms. The aligned exact match is evidence, not a proof for every language.
- The dense model is MiniLM, not a larger BGE. A stronger model will move the dense and fusion rows. Name the model in any new row.
- The report's latency is localhost, one request at a time, one shard. It is not a service-level result.

## Product, not a pile of posts

The value is one results file that can grow arms. `rankings.parquet` and `metrics.parquet` already carry the arm, split, query, document, rank, score, latency, nDCG, recall, and MRR. The next arm (tenant statistics, pgvector, a catalog formula, TurboQuant) adds rows to the same tables and a row to the report. Do not start a second demo repo.
