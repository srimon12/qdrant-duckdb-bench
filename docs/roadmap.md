# Roadmap

v1 is the fixture. Each later version keeps `make test` and `make bench` green and adds one arm or one corpus. Do not start the blog until v1.2 has a table you would sign.

## v1. Fixture. Done.

DuckDB FTS and Qdrant 1.20 text BM25. nDCG cross-check. Report in `results/v1-report.md`.

## v1.1. FiQA, same two arms. Done 2026-10-23. Historical numbers; see v1.2.3 for the current run.

BEIR FiQA-2018 is converted by `data/download.py`. 57,638 documents, 6,648 queries, 1,706 qrels rows, 648 judged queries. The stable split is 172 dev and 476 test.

The aligned arms are identical. DuckDB FTS and Qdrant text BM25 both score 0.2406 nDCG@10 on test. On 4,759 shared hits the Qdrant/DuckDB score ratio is `ln(10)` with a standard deviation of 0.0005. The 50-document token diff agrees exactly on the aligned profile.

The default profiles are a different ranker. DuckDB defaults score 0.2477, Qdrant sparse defaults 0.2513, and the aligned sparse arm 0.2407. The sparse arm with the measured `avg_len` scores 0.2528. The differences are small on FiQA but measurable.

Exit met: `results/fiqa-report.md`, `results/fiqa/{rankings,metrics,arms,builds}.parquet`.

## v1.2. Dense plus fusion. Done 2026-10-23. Historical numbers; see v1.2.3 for the current run.

The dense arm is local MiniLM, 384 dimensions, HNSW `m=16`, `ef_construct=100`, search `hnsw_ef=128`. Fusion prefetches 200 candidates per leg, then RRF or DBSF.

The dev sweep picked RRF `k=5` with weights 2 : 1. On test the selected fusion scores 0.3788 against dense at 0.3618. The paired gain is `+0.0170`, 95% CI `[-0.0013, +0.0353]`. The interval crosses zero. DBSF scores 0.3815 on test but 0.3560 on dev, so the dev-selected config is the honest one to quote.

Exit met: the blog table is in `results/fiqa-report.md`. The draft `blog/draft.md` is marked SUPERSEDED and must not be quoted.

The old sparse arm was measured with three settings: server-default `avg_len=256`, measured `avg_len`, and aligned tokenization. Measured `avg_len` is the best keyword arm on FiQA at 0.2528. The 1.20 text index is simpler to operate, not a quality upgrade on this dataset.

## v1.2.1. DuckDB VSS and Qdrant 1.20.1 build paths. Done 2026-11-17. Historical: DuckDB 2.0.0 and Qdrant 1.20.2.

DuckDB now has two more arms on the same FiQA test split. `duckdb_vss` is the experimental HNSW index with cosine distance. `duckdb_hybrid_rrf` runs FTS and VSS in one SQL query and fuses them with RRF `k=2`. The same MiniLM vectors are used, so the stack comparison isolates the engine.

The quality is close. DuckDB VSS scores 0.3615 against 0.3618 for Qdrant dense. DuckDB FTS + VSS scores 0.3698 against 0.3788 for the selected Qdrant fusion. The paired difference is -0.0090 nDCG, 95% CI [-0.0173, -0.0001], 62 wins, 116 losses, and 298 ties. The interval is below zero on this split, so Qdrant is ahead. The operational difference is p95 173.42 ms against 25.26 ms, and the DuckDB VSS index is experimental and must fit in RAM.

At that checkpoint Qdrant moved to `v1.20.2` commit `23065a0bf6857c3e5da45f6c8939cc746cc0580e`. The main table then used 1.20.2 on REST 6335 and gRPC 6338. A 1.20.0 sidecar on port 6336 exists only for version deltas; the released-build probes stay on 1.20.1 and 1.20.0.

PiPNN is real. On a 100,000 x 768 graph build, one 100k-vector graph, three runs per method, the median graph build was 4.52 s with PiPNN and 57.24 s with HNSW on the same 1.20.1 image. That is 12.68x, close to the paper's 12.9x. The method comes from the DEBUG `Finish main graph ... with PiPNN` line and the telemetry flag.

Turbo8 and Turbo16 are datatypes, not quantization. At 20,000 x 1536 with no HNSW build, the probe measures the full synchronous REST upload path. The vectors are precomputed; the per-vector cost includes Python `.tolist()`, JSON serialization, HTTP, JSON parse, WAL, and segment work. The codec is a small fraction, so the upload probe neither confirms nor refutes the 2x codec claim. The top-10 overlap against float32 is 100% for turbo16 and 98% for turbo8. The byte reduction is real. A codec-level result needs a codec-level benchmark, which this repo did not run.

The shared-filter batch probe was stopped. The release shape is 30k points, six named vectors, and 1,000 results per vector; every batch parses 6,000 hits. It was too expensive for this laptop demo. No shared-filter claim is made. Cold storage and shard transfer are also skipped with reasons in the historical 1.20.1 probe file; the current 1.20.4 probe file is `results/fiqa/qdrant-1.20.4.md`.

## v1.2.2. Extension transport and cross-engine fusion. Done 2026-11-19. Historical: DuckDB 2.0.0, Qdrant 1.20.2, binary `ae173be`.

The DuckDB Qdrant extension (`feat/1.20.2-batch-hybrid-demo`) runs the same 476 test queries through `qdrant_text` and `qdrant_query`. The binary's FIELD4 build version is `ae173be`; the extension repo HEAD at run time was `c4d24e5` (CI-only commit after the build), so the report prints both and records the binary SHA-256. Text parity is exact: 476/476 top-10 IDs after the score/doc_id tie-break, 4 queries differ only in server order on tied scores, maximum relative score delta 5.77e-08, nDCG 0.2406 on both sides. Dense parity is exact at the server-default `hnsw_ef`: 476/476, maximum relative score delta 2.98e-08. The extension exposes no `hnsw_ef`, so against `qdrant_dense` at `hnsw_ef=128`, 9/476 queries return a different top-10. That is a query-surface gap, not a transport mismatch.

`duckdb_fts_qdrant_rrf` fuses one DuckDB FTS leg and one extension Qdrant text leg in one SQL statement, 200 candidates per leg, RRF `k=2`, top 10. It scores 0.2406, the same as both legs on this aligned profile. The both-empty leg case returns 0 rows. No natural one-empty-leg query was found because the aligned tokenizers agree; the SQL is unit-tested for both one-empty-leg directions.

Overhead on this host: single-query extension p50 46.62 ms for text and 46.63 ms for dense against 3.59 ms and 4.13 ms for Python REST. One `qdrant_batch` call for 476 text queries took 242.41 ms; dense took 266.15 ms. The batch rows match the single-query rows after the tie-break. Batch is not a throughput claim, and the serial single-query totals are not a latency comparison.

Exact cosine top-10 over the same MiniLM vectors gives qdrant_dense 99.7% and DuckDB VSS 99.5% recall on a 100-query sample in that historical run. These extension numbers are historical; v1.2.4 replaces them with the da7d88b run.

## v1.2.3. DuckDB 2.0.1 and Qdrant 1.20.4 refresh. Done 2026-12-17.

The runtime moved to DuckDB Python 2.0.1 and `qdrant/qdrant:v1.20.4` (digest `sha256:82ffd84c4e2fff9634e7d2ef1e48c17f397585e0f96e6d90362b95c89d8e6439`, commit `f3b7a4fba9f7876d436d11018c106e1f2f14e926`). The FiQA run took 804.2 s on Windows 11 / AMD64 / 12 CPUs with the cached embeddings. Keyword quality is unchanged: aligned DuckDB FTS and Qdrant text BM25 both score 0.2406 nDCG@10, with 4,759 shared hits and score ratio `ln(10)`.

Qdrant dense moved from 0.3618 to 0.3670 nDCG@10 on the same cached MiniLM vectors; DuckDB VSS stayed at 0.3615 and the DuckDB FTS + VSS hybrid scored 0.3718. The dev-selected fusion is still RRF k=5 with weights 2 : 1 (dev nDCG 0.3832). On test it scores 0.3790 against 0.3670 for dense alone: paired gain `+0.0120`, 95% CI `[-0.0049, +0.0291]`, which crosses zero. DBSF scores 0.3815 on test. The best-stack paired difference is `-0.0072` nDCG, 95% CI `[-0.0157, +0.0018]`, which now crosses zero, with 64 wins, 115 losses and 297 ties. Treat the stack quality difference as unresolved on this split.

Latency: DuckDB FTS aligned p95 is 183.05 ms at 57,638 documents; Qdrant text BM25 p95 is 18.26 ms. The scale probe moved DuckDB p95 from 46.72 ms at 10k to 141.96 ms at 57,638; Qdrant stayed between 16.80 ms and 16.87 ms. Exact-kNN recall is 99.4% for Qdrant dense and 99.2% for DuckDB VSS. The tenant probe is unchanged: every 95% interval crosses zero.

Qdrant 1.20.4 keeps PiPNN disabled by default (the flag has been off by default since 1.20.2). The probe now uses two 1.20.4 sidecars with `QDRANT__FEATURE_FLAGS__PIPNN_GRAPH_BUILDING` explicitly true (6339) or false (6337). With the flag on, the median 100k-vector graph build was 5.21 s against 98.91 s with HNSW, 18.98x faster. Turbo 1.20.4 vs 1.20.0 upload medians were 1236.0 / 1250.9 / 1303.3 us per vector for float32 / turbo16 / turbo8 against 1273.0 / 1257.7 / 1282.3 us on 1.20.0; byte per point was 9.1 / 6.1 / 4.6 KB on both. These are full upload-path timings, not codec timings, and absolute latency is higher than the 2026-11-19 run, so do not compare across runs.

At that checkpoint the optional extension transport arm was not rerun (completed in v1.2.4): it needs a binary rebuilt for DuckDB 2.0.1 and Qdrant 1.20.4 and is never required by the standalone core benchmark. That checkpoint marked it `skipped`; the 2026-11-19 extension rows above are historical and not citable as current. Audit findings and next measurements are in `docs/audit.md`.

## v1.2.4. Extension arm, native baselines, filtered hybrid, concurrency and write load. Done 2026-12-17.

The optional extension arm ran with the committed release binary from extension PR #4 commit `da7d88b` (FIELD4 `da7d88b`, SHA-256 `6932b5b04ea85a707f930ff4830839a73da13e9b9b22c137e65ea7686ece443f`, DuckDB 2.0.1, Qdrant 1.20.4). Text and dense parity are exact: 476/476 IDs, text max relative score delta 5.84e-08 (3 server-order tie diffs), dense max relative delta 2.98e-08 at matching `hnsw_ef=128`. Against the server default `hnsw_ef`, 12 of 476 dense queries differ in top-10. The cross-engine fusion stays at 0.2406 nDCG@10, the same as both aligned legs.

Transport single-query p50 (476 queries, 10 warmups, 3 repeats, end-to-end): Python REST 5.07 ms text / 4.42 ms dense, Python native gRPC 2.34 ms text / 2.82 ms dense, Rust gRPC through SQL 44.07 ms text / 47.24 ms dense. Batch (476 queries, one call per mode): text REST 190.28 ms, native gRPC 593.36 ms, extension 203.78 ms; dense REST 333.22 ms, native gRPC 499.10 ms, extension 182.85 ms. Every batch path has server telemetry delta 1 for its batch endpoint. Concurrency on a fixed text/dense/hybrid mix: 49.47 QPS at 1 client, 311.45 at 4, 338.19 at 16, with 0 errors. The 10k-point write-load probe measured 4.45 s initial upsert, 0.63 s update of 1,000 existing points, 0.02 s delete of 1,000 and 0.63 s reinsert of 1,000; RSS baseline was 838.5 MB in the shared Qdrant process hosting all FiQA collections; initial index delta was +23.0 MB and end delta was -35.2 MB, so these are shared-process deltas, not isolated write-load memory.

The filtered `category=general` arm keeps 31,360 documents (54.4%) from a collection indexing all 57,638 points with query-time filtering. Positive qrel coverage is test 293/1,279 (22.9%) and all qrels 402/1,706 (23.6%). Filtered dense 0.1064, filtered text 0.0693, filtered RRF hybrid 0.1036 nDCG@10 against the unfiltered selected fusion 0.3790; filtered-out positives count as misses by construction. This is a mechanism measurement, not a customer workload. Snapshot/restore and shared-filter probes remain skipped with reasons in `docs/audit.md`.

## v1.3. Tenants. Done 2026-10-23.

Synthetic keyword tenants on FiQA: mortgage, tax, retirement, investing, credit, and general. Sizes run from 1,547 to 31,360 documents. The retrieval filter is the tenant in both arms. The only change is `params.idf.corpus`. A tenant keyword index with `is_tenant=true` is created before the points.

The effect is small. The largest absolute change is mortgage at -0.0183 nDCG. The smallest tenant, retirement at 1,547 documents, gains +0.0100. Every 95% interval crosses zero. The direction flips by tenant, so global statistics helped one tenant and hurt another.

Exit met: `results/fiqa/tenants.md` and `results/fiqa/tenants.json`. The blog includes the table with the negative result. The assignment is synthetic; do not describe it as a customer workload.

## v1.4. pgvector, one chapter. Next.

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
