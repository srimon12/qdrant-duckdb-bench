# v1 fixture report

Pipeline proof on the six-document fixture. These nDCG numbers are not a reason to pick an engine. The grades are editorial, the corpus is toy, and the two BM25 implementations are not the same formula even when `k` and `b` match.

DuckDB Python 2.0.0. DuckDB CLI unavailable ([WinError 2] The system cannot find the file specified). Qdrant 1.20.2.
Profile `aligned-v1`: stemmer none, stopwords none, lowercase, BM25 k=1.2, b=0.75, cutoff 10.
One Qdrant shard. HNSW `m` is 0 because this arm does not search the dummy vector.

Wall time for the whole query set, in process for DuckDB and over localhost HTTP for Qdrant. Do not read this as a latency bake-off.

- DuckDB FTS: 0.0915 s
- Qdrant text: 0.0364 s

## Ranks

| Query | DuckDB FTS | Qdrant text | Overlap | nDCG DuckDB | nDCG Qdrant |
| --- | --- | --- | --- | --- | --- |
| q_alpha_beta | d2 d1 d5 d3 d6 | d2 d1 d5 d3 d6 | 1.000 | 1.000 | 1.000 |
| q_gamma | d6 d1 d5 | d6 d1 d5 | 1.000 | 1.000 | 1.000 |
| q_delta | d4 d5 | d4 d5 | 1.000 | 1.000 | 1.000 |
| q_absent | (none) | (none) | 1.000 | n/a | n/a |

## Score scale

On the 10 documents both arms returned, Qdrant score / DuckDB score sits between 2.302585 and 2.302585 (mean 2.302585). ln(10) is 2.302585. A constant factor does not reorder unequal scores. It is what you see when two BM25s agree on tokens, document length, k, and b, and differ by log base. A larger corpus, a different tokenizer, or a different IDF formula will not stay this tidy.

## Score ties

- q_gamma / duckdb_fts: d1 d5 share score 0.278263. Rank falls through to doc_id.
- q_gamma / qdrant_text: d1 d5 share score 0.640724. Rank falls through to doc_id.

Scores are stored in `results/rankings.parquet`. They are not comparable across arms. nDCG is in `results/ndcg.parquet`. The machine-readable copy of this report is `results/run.json`.
