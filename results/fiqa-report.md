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
| Machine | macOS-26.5-arm64-arm-64bit-Mach-O / arm64 / 8 CPUs |
| Python | 3.14.3 |
| DuckDB | 2.0.0 (CLI v2.0.0 (Cyanoptera) d54cbbe3df) |
| Qdrant | 1.20.0 (qdrant/qdrant:v1.20.0) |
| Generated | 2026-10-22T19:39:20.251385+00:00 |

The fixture pipeline is still the smoke test. `make bench` runs it. It is not a leaderboard and its nDCG is not quoted here.

## Main table, held-out test split

nDCG@10 is the primary metric. The interval is a 1,000-sample bootstrap over test queries. Latency is per query over localhost HTTP for Qdrant and in process for DuckDB. Bytes per point is the on-disk collection divided by points. It includes payload text and segment overhead.

| Arm | nDCG@10 | 95% CI | Recall@10 | MRR@10 | p50 | p95 | Build | Bytes/point |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DuckDB FTS, aligned | 0.2406 | 0.2117 to 0.2665 | 0.2956 | 0.3050 | 34.93 ms | 51.31 ms | 1.6 s | 1.8 KB |
| DuckDB FTS, defaults | 0.2477 | 0.2189 to 0.2743 | 0.2993 | 0.3112 | 16.19 ms | 18.33 ms | 3.1 s | 1.6 KB |
| Qdrant text BM25 | 0.2406 | 0.2117 to 0.2666 | 0.2956 | 0.3050 | 2.37 ms | 4.48 ms | 4.2 s | 2.4 KB |
| Qdrant sparse BM25, avg_len 256 | 0.2513 | 0.2204 to 0.2781 | 0.2999 | 0.3169 | 2.15 ms | 4.48 ms | 5.3 s | 2.5 KB |
| Qdrant sparse BM25, measured avg_len | 0.2528 | 0.2238 to 0.2812 | 0.3140 | 0.3098 | 2.15 ms | 4.72 ms | 5.5 s | 2.5 KB |
| Qdrant sparse BM25, aligned | 0.2407 | 0.2118 to 0.2666 | 0.2956 | 0.3052 | 2.22 ms | 4.23 ms | 5.2 s | 5.4 KB |
| Qdrant dense, MiniLM | 0.3665 | 0.3341 to 0.3962 | 0.4279 | 0.4477 | 3.33 ms | 5.94 ms | 16.5 s | 8.9 KB |
| Dense + text, RRF k=2 | 0.3713 | 0.3383 to 0.4011 | 0.4431 | 0.4513 | 5.33 ms | 7.44 ms | 23.0 s | 12.6 KB |
| Dense + text, DBSF | 0.3794 | 0.3470 to 0.4083 | 0.4494 | 0.4607 | 5.17 ms | 7.27 ms | 23.0 s | 12.6 KB |
| Selected fusion | 0.3777 | 0.3443 to 0.4068 | 0.4508 | 0.4526 | 5.34 ms | 8.24 ms | 23.0 s | 12.6 KB |
| Dense + sparse, RRF k=2 | 0.3747 | 0.3415 to 0.4042 | 0.4388 | 0.4472 | 5.35 ms | 7.71 ms | 23.0 s | 12.6 KB |

## Fusion selection, dev split only

The order follows the Qdrant tuning guide. Compare each leg alone, compare default RRF at k=2 with DBSF, settle k, then sweep weights at that k. The selected configuration is the only one run on test.

| RRF k | Queries | nDCG@10 | Recall@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| k=1 | 172 | 0.3603 | 0.4772 | 0.4181 |
| k=2 | 172 | 0.3590 | 0.4762 | 0.4142 |
| k=5 * | 172 | 0.3748 | 0.4878 | 0.4371 |
| k=20 | 172 | 0.3710 | 0.4771 | 0.4315 |
| k=61 | 172 | 0.3494 | 0.4351 | 0.4100 |

| Weights, dense : text | Setting | nDCG@10 | Recall@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| 1 : 1 | k=5 | 0.3748 | 0.4878 | 0.4371 |
| 1 : 2 | k=5 | 0.3602 | 0.4705 | 0.4185 |
| 2 : 1 * | k=5 | 0.3832 | 0.4868 | 0.4419 |
| 1 : 3 | k=5 | 0.3466 | 0.4269 | 0.4159 |
| 3 : 1 | k=5 | 0.3821 | 0.4913 | 0.4370 |
| 1 : 0.5 | k=5 | 0.3822 | 0.4759 | 0.4553 |
| 0.5 : 1 | k=5 | 0.3417 | 0.4342 | 0.4006 |
| DBSF | no k | 0.3606 | 0.4641 | 0.4146 |

Selected. RRF at k=5 with weights 2 : 1, chosen on dev.

On test, the selected fusion scored 0.3777 nDCG@10. The best single Qdrant leg was `qdrant_dense` at 0.3665.

The paired gain was +0.0112 nDCG, 95% CI [-0.0062, +0.0284], with 110 wins, 135 losses, and 231 ties over 476 queries.

The interval crosses zero. Treat the gain as inconclusive on this split.

## The tokenizer trap

All three engines call their ranker BM25. Their default text processing does not agree. This table keeps the comparison honest.

| Arm | Text processing | nDCG@10 |
| --- | --- | --- |
| DuckDB FTS, aligned | no stemmer, no stopwords, digits kept | 0.2406 |
| DuckDB FTS, defaults | Porter stemmer, English stopwords, digits dropped | 0.2477 |
| Qdrant text BM25 | word tokenizer, lowercase, ASCII fold, no stemmer | 0.2406 |
| Qdrant sparse BM25, avg_len 256 | English stemmer and stopwords, avg_len 256 | 0.2513 |
| Qdrant sparse BM25, measured avg_len | English stemmer and stopwords, measured avg_len | 0.2528 |
| Qdrant sparse BM25, aligned | no stemmer, no stopwords, ASCII fold, measured avg_len | 0.2407 |
| Qdrant dense, MiniLM | local MiniLM embeddings | 0.3665 |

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
| 10,000 | 0.3 s | 16.39 ms | 1.0 s | 4.97 ms |
| 25,000 | 0.8 s | 26.84 ms | 1.8 s | 4.90 ms |
| 57,638 | 1.6 s | 49.98 ms | 4.2 s | 5.20 ms |



DuckDB p95 moved from 16.39 ms at 10,000 documents to 49.98 ms at 57,638. Qdrant stayed between 4.90 ms and 5.20 ms.

The last point is 49.98 ms, within 5% of the 50 ms budget. A 50 ms budget stops being comfortable at this corpus size on this machine.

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

## What the numbers support

At 57,638 documents on this machine, DuckDB FTS scored 0.2406 nDCG@10 at a p95 of 51.31 ms. Qdrant text BM25 scored 0.2406 at a p95 of 4.48 ms.

The dense leg scored 0.3665 at a p95 of 5.94 ms.

The selected fusion scored 0.3777 at a p95 of 8.24 ms.

Fusion's best single competitor was `qdrant_dense` at 0.3665.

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
