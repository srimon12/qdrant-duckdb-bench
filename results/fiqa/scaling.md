# Text-index scaling on FiQA

One machine, one Qdrant shard, 100 fixed test queries, localhost HTTP. DuckDB runs in process. Qdrant runs over HTTP. These are directional numbers.

| Documents | DuckDB build | DuckDB p50 | DuckDB p95 | DuckDB bytes/doc | Qdrant build | Qdrant p50 | Qdrant p95 | Qdrant bytes/point |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 0.5 s | 39.85 ms | 51.02 ms | 1.1 KB | 1.7 s | 3.64 ms | 23.91 ms | 2.4 KB |
| 25,000 | 1.4 s | 54.98 ms | 71.48 ms | 923.2 B | 3.8 s | 3.65 ms | 23.46 ms | 2.4 KB |
| 57,638 | 2.7 s | 86.67 ms | 129.67 ms | 1.8 KB | 8.4 s | 3.59 ms | 21.27 ms | 2.4 KB |

DuckDB scores every document for each query, so its query cost grows with the corpus. Qdrant reads an inverted index, so its query cost stays close to flat. The build cost runs the other way. Interpret the table against your own p95 budget, not as a universal winner.
