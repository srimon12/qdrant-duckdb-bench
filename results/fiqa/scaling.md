# Text-index scaling on FiQA

One machine, one Qdrant shard, 100 fixed test queries, localhost HTTP. DuckDB runs in process. Qdrant runs over HTTP. These are directional numbers.

| Documents | DuckDB build | DuckDB p50 | DuckDB p95 | DuckDB bytes/doc | Qdrant build | Qdrant p50 | Qdrant p95 | Qdrant bytes/point |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 0.6 s | 38.09 ms | 46.72 ms | 1.1 KB | 1.7 s | 12.59 ms | 16.44 ms | 2.4 KB |
| 25,000 | 1.5 s | 54.82 ms | 72.13 ms | 923.2 B | 3.2 s | 13.20 ms | 16.87 ms | 2.4 KB |
| 57,638 | 4.9 s | 86.90 ms | 141.96 ms | 1.8 KB | 9.4 s | 15.45 ms | 16.80 ms | 2.4 KB |

DuckDB scores every document for each query, so its query cost grows with the corpus. Qdrant reads an inverted index, so its query cost stays close to flat. The build cost runs the other way. Interpret the table against your own p95 budget, not as a universal winner.
