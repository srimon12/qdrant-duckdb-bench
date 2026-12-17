# FiQA-2018 keyword rank: DuckDB 2.0 FTS against Qdrant 1.20 text BM25

One pipeline, one corpus, one judge. DuckDB holds the documents, the qrels, and the metric SQL. Qdrant holds the same text and ranks it four ways. Fusion is selected on a dev split and reported on the held-out test split.

## Setup

| Item | Value |
| --- | --- |
| Corpus | BEIR FiQA-2018 |
| Documents | 57,638 |
| Queries in corpus | 6,648 |
| Judged queries | 648 |
| Dev / test queries | 172 / 476 |
| Qrels rows | 1,706 |
| BM25 | k=1.2, b=0.75 |
| DuckDB avgdl | aligned 138.63, default 54.79 |
| Dense model | sentence-transformers/all-MiniLM-L6-v2 (384d) |
| Fusion prefetch | 200 candidates per leg |
| Machine | Windows-11-10.0.26300-SP0 / AMD64 / 12 CPUs |
| Python | 3.12.14 |
| DuckDB | 2.0.1 (CLI unavailable ([WinError 2] The system cannot find the file specified)) |
| Qdrant | 1.20.4 (qdrant/qdrant:v1.20.4, sha256:82ffd84c4e2f) |
| Generated | 2026-12-17T10:05:37.140148+00:00 |

This run was regenerated on Windows-11-10.0.26300-SP0 / AMD64 / 12 CPUs with DuckDB 2.0.1 and Qdrant 1.20.4. Compare only with runs on the same machine and versions.

The fixture pipeline is still the smoke test. `make bench` runs it. It is not a leaderboard and its nDCG is not quoted here.

## Main table, held-out test split

nDCG@10 is the primary metric. The interval is a 1,000-sample bootstrap over test queries. Latency is per query over localhost HTTP for Qdrant and in process for DuckDB. Bytes per point is the Qdrant snapshot or the DuckDB file divided by points. Qdrant build includes collection creation, index creation, upsert, and snapshot export; the DuckDB build is the file build and has no snapshot.

| Arm | nDCG@10 | 95% CI | Recall@10 | MRR@10 | p50 | p95 | Build | Bytes/point |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DuckDB FTS, aligned | 0.2406 | 0.2117 to 0.2665 | 0.2956 | 0.3050 | 111.44 ms | 183.05 ms | 4.9 s | 1.8 KB |
| DuckDB FTS, defaults | 0.2477 | 0.2189 to 0.2743 | 0.2993 | 0.3112 | 74.10 ms | 92.37 ms | 6.9 s | 1.6 KB |
| DuckDB VSS, HNSW | 0.3615 | 0.3291 to 0.3909 | 0.4237 | 0.4426 | 7.37 ms | 9.12 ms | 174.3 s | 4.0 KB |
| DuckDB FTS + VSS, RRF | 0.3718 | 0.3387 to 0.4009 | 0.4429 | 0.4498 | 144.74 ms | 222.77 ms | 174.3 s | 4.0 KB |
| Qdrant text BM25 | 0.2406 | 0.2117 to 0.2666 | 0.2956 | 0.3050 | 3.53 ms | 18.26 ms | 9.4 s | 2.4 KB |
| Qdrant sparse BM25, avg_len 256 | 0.2513 | 0.2204 to 0.2781 | 0.2999 | 0.3169 | 6.41 ms | 19.38 ms | 10.2 s | 2.5 KB |
| Qdrant sparse BM25, measured avg_len | 0.2528 | 0.2238 to 0.2812 | 0.3140 | 0.3098 | 4.11 ms | 21.78 ms | 9.9 s | 2.5 KB |
| Qdrant sparse BM25, aligned | 0.2407 | 0.2118 to 0.2666 | 0.2956 | 0.3052 | 5.65 ms | 24.77 ms | 9.4 s | 3.6 KB |
| Qdrant dense, MiniLM | 0.3670 | 0.3346 to 0.3966 | 0.4300 | 0.4478 | 6.02 ms | 25.07 ms | 32.2 s | 3.3 KB |
| Dense + text, RRF k=2 | 0.3733 | 0.3398 to 0.4022 | 0.4452 | 0.4532 | 15.94 ms | 30.03 ms | 65.5 s | 4.4 KB |
| Dense + text, DBSF | 0.3815 | 0.3493 to 0.4102 | 0.4519 | 0.4628 | 15.57 ms | 27.29 ms | 65.5 s | 4.4 KB |
| Selected fusion | 0.3790 | 0.3470 to 0.4076 | 0.4533 | 0.4535 | 8.19 ms | 26.80 ms | 65.5 s | 4.4 KB |
| Dense + sparse, RRF k=2 | 0.3766 | 0.3430 to 0.4066 | 0.4409 | 0.4491 | 15.86 ms | 31.15 ms | 65.5 s | 4.4 KB |

## The whole stack in SQL

The same MiniLM vectors and the same aligned keyword profile, with the retrieval engine as the only variable.



| Stack | nDCG@10 | p95 | Build | Bytes/point |
| --- | --- | --- | --- | --- |
| DuckDB VSS, HNSW | 0.3615 | 9.12 ms | 174.3 s | 4.0 KB |
| DuckDB FTS + VSS, RRF | 0.3718 | 222.77 ms | 174.3 s | 4.0 KB |
| Qdrant dense, MiniLM | 0.3670 | 25.07 ms | 32.2 s | 3.3 KB |
| Selected fusion | 0.3790 | 26.80 ms | 65.5 s | 4.4 KB |

The paired difference between the best DuckDB stack and the best Qdrant stack is -0.0072 nDCG, 95% CI [-0.0157, +0.0018], with 64 wins, 115 losses, and 297 ties over 476 queries.

The interval crosses zero. The quality difference is not separated on this split. The choice is operational.

DuckDB VSS is experimental, must fit its index in RAM, and persists the index behind `hnsw_enable_experimental_persistence`. The bytes column is the DuckDB file against the Qdrant snapshot. They are not the same object.

## Fusion selection, dev split only

The order follows the Qdrant tuning guide. Compare each leg alone, compare default RRF at k=2 with DBSF, settle k, then sweep weights at that k. The selected configuration is the only one run on test.

| RRF k | Queries | nDCG@10 | Recall@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| k=1 | 172 | 0.3603 | 0.4772 | 0.4181 |
| k=2 | 172 | 0.3590 | 0.4762 | 0.4142 |
| k=5 * | 172 | 0.3748 | 0.4878 | 0.4371 |
| k=20 | 172 | 0.3674 | 0.4654 | 0.4299 |
| k=61 | 172 | 0.3471 | 0.4293 | 0.4086 |

| Weights, dense : text | Setting | nDCG@10 | Recall@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| 1 : 1 | k=5 | 0.3748 | 0.4878 | 0.4371 |
| 1 : 2 | k=5 | 0.3602 | 0.4705 | 0.4185 |
| 2 : 1 * | k=5 | 0.3832 | 0.4868 | 0.4419 |
| 1 : 3 | k=5 | 0.3466 | 0.4269 | 0.4159 |
| 3 : 1 | k=5 | 0.3800 | 0.4913 | 0.4341 |
| 1 : 0.5 | k=5 | 0.3830 | 0.4779 | 0.4553 |
| 0.5 : 1 | k=5 | 0.3417 | 0.4342 | 0.4006 |
| DBSF | no k | 0.3565 | 0.4583 | 0.4108 |

Selected. RRF at k=5 with weights 2 : 1, chosen on dev.

On test, the selected fusion scored 0.3790 nDCG@10. The best single Qdrant leg was `qdrant_dense` at 0.3670.

The paired gain was +0.0120 nDCG, 95% CI [-0.0049, +0.0291], with 111 wins, 135 losses, and 230 ties over 476 queries.

The interval crosses zero. Treat the gain as inconclusive on this split.

## The tokenizer trap

All three engines call their ranker BM25. Their default text processing does not agree. This table keeps the comparison honest.

| Arm | Text processing | nDCG@10 |
| --- | --- | --- |
| DuckDB FTS, aligned | no stemmer, no stopwords, digits kept | 0.2406 |
| DuckDB FTS, defaults | Porter stemmer, English stopwords, digits dropped | 0.2477 |
| DuckDB VSS, HNSW | MiniLM embeddings, cosine HNSW | 0.3615 |
| DuckDB FTS + VSS, RRF | aligned FTS + MiniLM HNSW, RRF k=2 | 0.3718 |
| Qdrant text BM25 | word tokenizer, lowercase, ASCII fold, no stemmer | 0.2406 |
| Qdrant sparse BM25, avg_len 256 | English stemmer and stopwords, avg_len 256 | 0.2513 |
| Qdrant sparse BM25, measured avg_len | English stemmer and stopwords, measured avg_len | 0.2528 |
| Qdrant sparse BM25, aligned | no stemmer, no stopwords, ASCII fold, measured avg_len | 0.2407 |
| Qdrant dense, MiniLM | local MiniLM embeddings | 0.3670 |

A 50-document sample (seed 42) compared DuckDB's indexed terms with a Python approximation of Qdrant's `word` tokenizer.

| Comparison | Exact match | Mean Jaccard | Mean length delta |
| --- | --- | --- | --- |
| DuckDB aligned vs Qdrant word | 100.0% | 1.0000 | +0.00 |
| DuckDB defaults vs Qdrant word | 54.0% | 0.9868 | -1.88 |
| DuckDB defaults vs DuckDB aligned | 54.0% | 0.9868 | -1.88 |

## Score scale

| Pair | Shared hits | Min | Max | Median | Stdev | Within 1% of median |
| --- | --- | --- | --- | --- | --- | --- |
| duckdb_fts_aligned_vs_qdrant_text | 4,759 | 2.2940 | 2.3175 | 2.3026 | 0.0005 | 100.0% |
| duckdb_fts_default_vs_qdrant_sparse_default_256 | 2,513 | 2.1798 | 8.0610 | 3.0140 | 0.4305 | 6.9% |

The fixture showed the tidy case. On six documents with no punctuation, Qdrant divided by DuckDB sat at ln(10) on every shared hit. The FiQA aligned pair also sits at ln(10), which is what happens when the token streams match and only the log base differs. The default-sparse pair does not stay constant, because its stemmer, stopword list, and `avg_len` change the terms and the statistics.

## Scale probe

One fixed set of 100 test queries, same machine, text arms only.



| Documents | DuckDB build | DuckDB p95 | Qdrant build | Qdrant p95 |
| --- | --- | --- | --- | --- |
| 10,000 | 0.6 s | 46.72 ms | 1.7 s | 16.44 ms |
| 25,000 | 1.5 s | 72.13 ms | 3.2 s | 16.87 ms |
| 57,638 | 4.9 s | 141.96 ms | 9.4 s | 16.80 ms |



DuckDB p95 moved from 46.72 ms at 10,000 documents to 141.96 ms at 57,638. Qdrant stayed between 16.44 ms and 16.87 ms.

The decision row is 57,638 documents at 141.96 ms. Do not quote a crossover that this table does not show.

## Per-tenant statistics

The retrieval filter is the tenant in both arms. The only change is `params.idf.corpus`, which scopes IDF and average document length to the tenant. The assignment is a keyword taxonomy, not a customer workload.



| Tenant | Docs | Queries | nDCG global | nDCG tenant | Delta | 95% CI |
| --- | --- | --- | --- | --- | --- | --- |
| retirement | 1,547 | 56 | 0.3680 | 0.3780 | +0.0100 | [-0.0212, +0.0370] |
| mortgage | 2,744 | 92 | 0.2821 | 0.2639 | -0.0183 | [-0.0394, +0.0059] |
| credit | 3,783 | 79 | 0.2401 | 0.2440 | +0.0039 | [-0.0108, +0.0210] |
| tax | 7,869 | 202 | 0.3149 | 0.3281 | +0.0131 | [-0.0020, +0.0282] |
| investing | 10,335 | 326 | 0.2875 | 0.2792 | -0.0082 | [-0.0185, +0.0011] |
| general | 31,360 | 244 | 0.2475 | 0.2523 | +0.0048 | [-0.0057, +0.0155] |



The largest absolute change is `mortgage` at -0.0183 nDCG.

No tenant interval excludes zero. On this split, the statistics switch changed the ranking, but the data cannot separate the two settings.

The direction flips by tenant. Global IDF helped the mortgage tenant and hurt the retirement tenant. That is the reason to measure a shared collection rather than assume the switch is a win or a loss.

## Qdrant build-path probes

### PiPNN



100,000 x 768, a 100k-vector graph build, 3 runs per method. Runtime flags: {'pipnn_on': True, 'pipnn_off': False}.



| Build | Median graph build | Method | Recall@10 | Bytes/point |
| --- | --- | --- | --- | --- |
| PiPNN on | 5.2 s | PiPNN | 21.2% | 7.0 KB |
| PiPNN off | 98.9 s | HNSW | 21.4% | 7.0 KB |

The graph build was 18.98x faster with PiPNN. The log names the method, and the flag is visible in telemetry. Recall is low in absolute terms because the vectors are random Gaussian; treat it as a relative graph-quality check.

### Turbo8 and Turbo16



20,000 x 1536. No HNSW build. This is the full synchronous REST upsert path, not an isolated codec benchmark. The vectors are precomputed; the codec is a small fraction of the per-vector cost. The float32 row is the control and the exact top-10 reference.



| Version | Datatype | Upload us/vector | Bytes/point | Top-10 vs float32 |
| --- | --- | --- | --- | --- |
| 1.20.4 | float32 | 1236.0 | 9.1 KB | 100.0% |
| 1.20.4 | turbo16 | 1250.9 | 6.1 KB | 100.0% |
| 1.20.4 | turbo8 | 1303.3 | 4.6 KB | 98.0% |
| 1.20.0 | float32 | 1273.0 | 9.1 KB | 100.0% |
| 1.20.0 | turbo16 | 1257.7 | 6.1 KB | 100.0% |
| 1.20.0 | turbo8 | 1282.3 | 4.6 KB | 98.0% |

This probe measures the full synchronous REST upsert path, not the codec. The vectors were precomputed, so no embedding happens during upload. Each batch still pays Python `.tolist()`, JSON serialization, HTTP, Qdrant's JSON parse, WAL, and segment work. The codec is a small fraction of the per-vector cost, so this table can neither confirm nor refute the 2x codec claim. The PR's 2x is a single-vector AVX2 microbenchmark. Quote the byte reduction and the top-10 overlap from this probe; do not quote the upload wall clock as a codec result.

### Shared filter batch

Not measured. The release's 30k x 6-vector, 1000-result shape was too expensive for this laptop demo and was stopped. No shared-filter claim.

### Skipped

- **Cold storage**: Not measured. Local disk latency is microseconds. The 2 ms storage latency behind the release claim cannot be reproduced honestly on this machine, so a local cold-cache speedup would mislead.
- **Shard transfer**: Not measured. A single node has no peer. The published 1.6x to 3.8x is at 0.2 ms to 5 ms RTT, and a loopback replicate does not enter that regime.
- **Turbo codec**: Not measured. The upload probe measures the full synchronous request path, not the codec. The 2x SIMD claim is a single-vector microbenchmark; this repo did not run a Rust codec bench, so it neither confirms nor refutes it.

## Dense recall against exact kNN

Exact cosine top-10 over the same MiniLM vectors for 100 test queries (k=10). This is graph recall against exact neighbours, not relevance. It says how much of the dense top-10 is approximation.

| Dense arm | Queries | Recall vs exact@10 |
| --- | --- | --- |
| qdrant_dense | 100 | 99.4% |
| duckdb_vss | 100 | 99.2% |

## Extension transport

Status: `skipped`.

No --extension or QDRANT_EXTENSION. Transport parity was not measured.

No parity, overhead, or fusion claim is made.

## What the numbers support

At 57,638 documents on this machine, DuckDB FTS scored 0.2406 nDCG@10 at a p95 of 183.05 ms. Qdrant text BM25 scored 0.2406 at a p95 of 18.26 ms.

DuckDB VSS scored 0.3615 at a p95 of 9.12 ms.

The DuckDB-only FTS + VSS hybrid scored 0.3718 at a p95 of 222.77 ms.

The Qdrant dense leg scored 0.3670 at a p95 of 25.07 ms.

The selected Qdrant fusion scored 0.3790 at a p95 of 26.80 ms.

Fusion's best single competitor was `qdrant_dense` at 0.3670.

One tenant, ordinary SQL filters, and a p95 budget above the DuckDB number do not justify a second process on this evidence. Dense fusion, payload filters at scale, per-tenant statistics, or an index that has to stay up while the lake reloads do justify reading the Qdrant rows.

The bytes-per-point column is the cost of the collection that arm queried. The text-only and dense-only collections are minimal. The hybrid collection carries both indexes and the payload. Do not compare the DuckDB file size to a Qdrant vector size as if they were the same object.

The tenant probe found no tenant whose 95% interval excluded zero. The switch changed rankings, but the synthetic split cannot separate the two settings. Measure your own tenants before making `idf.corpus` a default.

## Caveats

- One machine, one Qdrant shard, one run, localhost HTTP. Latency is directional, not a service-level result.
- Dense vectors come from a local CPU model. A different embedding model changes the dense and fusion rows.
- The Qdrant `word` tokenizer is approximated in Python for the diff. Qdrant does not expose its index terms.
- Fusion parameters were selected on the dev split and reported on the test split. Single arms were not tuned.
- No concurrency, no quantization, and no pgvector arm in this run. The tenant probe uses a synthetic keyword assignment, not a customer workload.

## Files

- `results/fiqa/rankings.parquet`: one row per arm, split, query, document.
- `results/fiqa/metrics.parquet`: per-query nDCG, recall, and MRR.
- `results/fiqa/arms.parquet`: the aggregate table above.
- `results/fiqa/builds.parquet`: build time, bytes, and collection config.
- `results/fiqa/run.json`: machine-readable copy of this report.
- `results/fiqa-report.md`: this file.
