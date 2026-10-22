# Roadmap

v1 is the fixture. Each later version keeps `make test` and `make bench` green and adds one arm or one corpus. Do not start the blog until v1.2 has a table you would sign.

## v1. Fixture. Done.

DuckDB FTS and Qdrant 1.20 text BM25. nDCG cross-check. Report in `results/v1-report.md`.

## v1.1. FiQA, same two arms.

Download BEIR FiQA-2018 (`corpus.jsonl`, `queries.jsonl`, `qrels/test.tsv`) and write the three jsonl files from `docs/plan.md`. Concatenate title and text. Use the test qrels.

Run the fixture first, then FiQA. Record machine, point count, index seconds, and nDCG@10. This is the first number the blog can quote.

While you are there, diff tokens on 50 documents: DuckDB's indexed terms versus a Qdrant `word` tokenization you reproduce in Python (lowercase, split on non-letters). Publish the mismatch rate. If it is not ~0, the FiQA gap is partly a tokenizer gap and the post has to say so.

Exit: `results/fiqa-report.md` plus Parquet. Fixture report still generated.

## v1.2. Dense plus fusion. The Stars chapter.

Add a dense arm with a local FastEmbed model, named in the profile, no paid API. Collection gains a real vector. Stop using the dummy `[1,0,0,0]` for that arm. Build HNSW only after the payload index exists.

Prefetch dense and the 1.20 `text` query. Fuse in this order, from the combining-searches skill:

1. Each leg alone, on the FiQA labels.
2. RRF at Qdrant's default `k=2`.
3. DBSF, before you touch RRF.
4. Sweep `k`.
5. Weights last, and only at the `k` you just picked.

Store every run's config in the Parquet. A row without `k`, model name, and `ef` is not citable.

Add the old sparse `qdrant/bm25` arm in the same version if the index time is cheap. Leave `avg_len` at the server default for one run, then set it from the DuckDB average document length for a second run. The delta is the reason 1.20 exists.

Exit: the blog table. Then write the post from `docs/blog-brief.md`.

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
