# Text-index scaling on FiQA

One machine, one Qdrant shard, 100 fixed test queries, localhost HTTP. DuckDB runs in process. Qdrant runs over HTTP. These are directional numbers.

| Documents | DuckDB build | DuckDB p50 | DuckDB p95 | DuckDB bytes/doc | Qdrant build | Qdrant p50 | Qdrant p95 | Qdrant bytes/point |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 0.3 s | 14.11 ms | 16.39 ms | 1.0 KB | 1.0 s | 2.12 ms | 4.97 ms | 2.4 KB |
| 25,000 | 0.8 s | 20.50 ms | 26.84 ms | 881.3 B | 1.8 s | 2.02 ms | 4.90 ms | 2.4 KB |
| 57,638 | 1.6 s | 34.60 ms | 49.98 ms | 1.8 KB | 4.2 s | 2.63 ms | 5.20 ms | 2.4 KB |

DuckDB scores every document for each query, so its query cost grows with the corpus. Qdrant reads an inverted index, so its query cost stays close to flat. The build cost runs the other way. Interpret the table against your own p95 budget, not as a universal winner.
