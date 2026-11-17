# Text-index scaling on FiQA

One machine, one Qdrant shard, 100 fixed test queries, localhost HTTP. DuckDB runs in process. Qdrant runs over HTTP. These are directional numbers.

| Documents | DuckDB build | DuckDB p50 | DuckDB p95 | DuckDB bytes/doc | Qdrant build | Qdrant p50 | Qdrant p95 | Qdrant bytes/point |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 0.3 s | 13.97 ms | 16.13 ms | 1.0 KB | 0.6 s | 1.04 ms | 1.23 ms | 2.4 KB |
| 25,000 | 0.8 s | 20.24 ms | 25.68 ms | 881.3 B | 1.4 s | 1.14 ms | 1.46 ms | 2.4 KB |
| 57,638 | 1.5 s | 31.01 ms | 44.00 ms | 1.8 KB | 3.5 s | 1.45 ms | 2.07 ms | 2.4 KB |

DuckDB scores every document for each query, so its query cost grows with the corpus. Qdrant reads an inverted index, so its query cost stays close to flat. The build cost runs the other way. Interpret the table against your own p95 budget, not as a universal winner.
