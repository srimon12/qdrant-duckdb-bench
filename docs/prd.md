# PRD: Hybrid on the Lake, v1

This is the v1 fixture contract. v1.1 (FiQA) and v1.2 (dense and fusion) are delivered in `docs/roadmap.md` and `results/fiqa-report.md`.

## Problem

DuckDB 2.0 and Qdrant 1.20 shipped a day apart. DuckDB already ranks text with BM25 (`fts`) and can do experimental HNSW (`vss`). Qdrant 1.20 ranks BM25 on text stored in the payload, with no sparse embedding and no hand-set average document length. The useful artifact is a bench that puts both on the same documents, the same grades, and the same `k` and `b`, then says where they agree.

## Who it is for

First reader: a Qdrant Star who will ship a repo, a reproducible run, and later a blog. Second reader: an engineer who is about to keep keyword search inside DuckDB, or move it to Qdrant, and wants the comparison spelled out instead of asserted.

## v1 delivers

1. A fixture corpus with editorial grades, small enough to rerun in seconds and obvious enough to debug by hand.
2. A DuckDB 2.0 FTS arm. Stemmer off, stopwords off, lowercase on, `k=1.2`, `b=0.75`.
3. A Qdrant 1.20 arm. Full-text index with `scoring: bm25`, `word` tokenizer, lowercase, the same `k` and `b`, sent as a `text` query with `using` set to the payload field. One shard. HNSW `m=0`, because the dense vector is a dummy slot the collection requires and is never searched.
4. nDCG@10 in SQL (`sql/metrics.sql`) and in Python. The bench aborts if they disagree by more than `1e-9`.
5. A hand-checked nDCG example. Ranking `d1, d3, d2, d4` against grades `d1=3, d2=2, d4=1` scores `0.9304509197357168`. SQL matches it.
6. Parquet rankings, Parquet nDCG, `results/run.json`, and `results/v1-report.md`.
7. A version gate. Python `duckdb` must be 2.0.x. Qdrant must be 1.20.x. Anything else stops the run.

## v1 does not deliver

- Dense retrieval, RRF, DBSF, or a `k` sweep.
- Sparse `qdrant/bm25` and its `avg_len` knob.
- Per-tenant `idf.corpus`.
- A labeled public corpus (FiQA is next).
- A latency bake-off. The times in the report are a four-query localhost run.
- A blog post. The brief is `docs/blog-brief.md`.

## Success bar for this version

Met when `make test` passes and `make bench` writes a report against a live 1.20 server. The report must show both arms, including the empty query, and must record the score ratio instead of pretending the raw scores match.

## Grades

Fixture grades are editorial. See `data/fixture/README.md`. A document with no row in `qrels.jsonl` scores 0. A query with no positive grade has no nDCG (`q_absent`).

## Non-negotiable rules, carried from the Qdrant skills

- Do not pick a fusion method without labels. v1 has no fusion, on purpose.
- Do not linearly mix BM25 with cosine later. Scales differ. The fixture already shows BM25 scores differing by `ln(10)` across engines that otherwise agree.
- Create payload indexes before you build an HNSW you intend to filter. v1 disables HNSW. The rule still binds v1.1.
- One shard, or say so. BM25 statistics are per shard. v1 sets `shard_number: 1`.
- Quack is beta. It is not in v1. Do not describe DuckDB as a search server.

## Out of scope for the product, even later

A hosted multi-tenant SaaS, a new embedding model, and a claim that one engine replaces the other on every workload.
