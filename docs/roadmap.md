# Roadmap

v1 is the fixture. Each later version keeps `make test` and `make bench` green and adds one arm or one corpus. Do not start the blog until v1.2 has a table you would sign.

## v1. Fixture. Done.

DuckDB FTS and Qdrant 1.20 text BM25. nDCG cross-check. Report in `results/v1-report.md`.

## v1.1. FiQA, same two arms. Done 2026-10-23.

BEIR FiQA-2018 is converted by `data/download.py`. 57,638 documents, 6,648 queries, 1,706 qrels rows, 648 judged queries. The stable split is 172 dev and 476 test.

The aligned arms are identical. DuckDB FTS and Qdrant text BM25 both score 0.2406 nDCG@10 on test. On 4,759 shared hits the Qdrant/DuckDB score ratio is `ln(10)` with a standard deviation of 0.0005. The 50-document token diff agrees exactly on the aligned profile.

The default profiles are a different ranker. DuckDB defaults score 0.2477, Qdrant sparse defaults 0.2513, and the aligned sparse arm 0.2407. The sparse arm with the measured `avg_len` scores 0.2528. The differences are small on FiQA but measurable.

Exit met: `results/fiqa-report.md`, `results/fiqa/{rankings,metrics,arms,builds}.parquet`.

## v1.2. Dense plus fusion. Done 2026-10-23.

The dense arm is local MiniLM, 384 dimensions, HNSW `m=16`, `ef_construct=100`, search `hnsw_ef=128`. Fusion prefetches 200 candidates per leg, then RRF or DBSF.

The dev sweep picked RRF `k=5` with weights 2 : 1. On test the selected fusion scores 0.3777 against dense at 0.3665. The paired gain is `+0.0112`, 95% CI `[-0.0062, +0.0284]`. The interval crosses zero. DBSF scores 0.3794 on test but 0.3606 on dev, so the dev-selected config is the honest one to quote.

Exit met: the blog table is in `results/fiqa-report.md`; the draft is `blog/draft.md`.

The old sparse arm was measured with three settings: server-default `avg_len=256`, measured `avg_len`, and aligned tokenization. Measured `avg_len` is the best keyword arm on FiQA at 0.2528. The 1.20 text index is simpler to operate, not a quality upgrade on this dataset.

## v1.3. Tenants. Next.

The tenant experiment is still the High-priority open topic. The current run has one tenant and does not measure `params.idf.corpus`. Build the skewed tenant mix on top of FiQA or a second labeled set, then compare nDCG for a small tenant with and without `idf.corpus`. The blog should not claim a tenant result until that run exists.

## v1.3. Tenants.

Skewed synthetic tenants on top of FiQA passages, or a second labeled set you control: many small tenants, a few large ones, disjoint vocabularies plus a shared one. Same queries with and without `params.idf.corpus`. Report nDCG for a small tenant. If the drop is tiny, write that. The labs multitenancy guide already explains the switch. This version only measures it.

`is_tenant=true` on the tenant key, created before any HNSW build.

## v1.4. pgvector, one chapter.

DuckDB 2.0 `CONNECT 'postgres:dbname=... host=...'` reads a pgvector table, `COPY` to Parquet, load Qdrant, put recall and latency in the same results file. That is the migration post. Snapshot cutover stays a short appendix after the numbers exist.

## v1.5. Catalog ranker.

A catalog with price, stock, `published_at`, a geo point, and an array of offers. Per-element indexes (`nested: true`) on the offer fields. Facet counts checked against a DuckDB `GROUP BY` on the same payload. Then a formula on top of the fused prefetch: recency decay, geo decay, stock multiplier. Sweep the decay coefficient in DuckDB. Print fused scores first. An unscaled decay on an RRF score of 1.0 is the bug the beginners course warns about.

Reproduce Qdrant's nested-index latency claim on this catalog before quoting their 7x to 38x.

## v1.6. TurboQuant under write load.

Do not redraw the 1.20 recall chart. Measure load time, optimizer RSS, disk per vector, and search p50 while a writer appends, for `float32`, `float16`, `turbo16`, `turbo8`, `turbo4`, and scalar quantization with rescoring. One dataset they already published, plus one 1536-d or 3072-d embedding set. Exact neighbors from DuckDB on a sample are the recall denominator. Publish the set where `turbo4` drops.

## v2. A report people open without reading Python.

A small static page, or `duckdb -ui`, over the Parquet. Quack can serve the results file on localhost for an agent (`CONNECT`), labeled beta. The page shows the latest run's table, the profile, and the machine. It does not add a ranker.

## Explicitly not scheduled

- A multitenancy explainer, a chunking guide, an Edge demo, a Cloud Inference tutorial.
- MMR, unless FiQA's top 10 is redundant and a run shows nDCG moving.
- "Why not self-host." No incident log, no article.
