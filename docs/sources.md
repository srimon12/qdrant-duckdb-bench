# Sources

What the code follows, and what it deliberately does not copy.

## Releases

- DuckDB 2.0.0 announcement, 2026-10-21. https://duckdb.org/2026/10/21/announcing-duckdb-200.html
- DuckDB 2.0.1 bugfix release, 2026-11-20. https://github.com/duckdb/duckdb/releases/tag/v2.0.1 and https://duckdb.org/2026/11/20/announcing-duckdb-201.html
- Qdrant 1.20 post, 2026-10-22. https://qdrant.tech/blog/qdrant-1.20.x/
- Qdrant 1.20.3 release notes (sparse and BM25 scan speedups, filter improvements). https://github.com/qdrant/qdrant/releases/tag/v1.20.3
- Qdrant 1.20.4 release notes (one bug fix). https://github.com/qdrant/qdrant/releases/tag/v1.20.4
- Qdrant 1.20 press note. https://www.businesswire.com/news/home/20261022243967/en/Qdrant-1.20-Simplifies-Hybrid-Search-by-Ranking-Keywords-Directly-on-Stored-Text

The current main image is `qdrant/qdrant:v1.20.4`, digest `sha256:82ffd84c4e2fff9634e7d2ef1e48c17f397585e0f96e6d90362b95c89d8e6439`, server commit `f3b7a4fba9f7876d436d11018c106e1f2f14e926`. The historical 1.20.0 image digest was `sha256:9bfc89f9914fc14876a88c05270685921a55b8877b254a98bcc1cc2f0a424cd2`, commit `222b2e44ab1c3f17e8246396ead6558e45041df7`; it is used only for Turbo version deltas. PiPNN's `pipnn_graph_building` feature flag is disabled by default since 1.20.2; the probe enables it explicitly.

## Qdrant behavior v1 implements

- Full-text BM25, including per-query `k` and `b`, and `using` set to the payload field. https://qdrant.tech/documentation/search/text-search/full-text-search/
- Default full-text processing is the `word` tokenizer plus lowercase, no stemmer, no stopwords. Sparse `qdrant/bm25` is the opposite: English stemming and stopwords, and you still set `avg_len`. v1 uses the new index, not the sparse model.
- BM25 statistics are per shard. https://qdrant.tech/documentation/search/text-search/full-text-search/ (Corpus Statistics)
- Per-tenant statistics via `params.idf.corpus`, not built yet. https://qdrant.tech/documentation/manage-data/multitenancy/
- HNSW `m=0` disables the global graph. From the multitenancy page. Used here only so the dummy vector is not indexed.

## Qdrant skills that constrain later versions

Loaded from `skills.qdrant.tech` while choosing the project. They still describe sparse BM25, which is why a community bench of the new text query is the gap.

- Prefetch skill. Sparse `avg_len` is not computed for you. Do not choose a method without measuring it. https://skills.qdrant.tech/qdrant-search-quality/search-strategies/hybrid-search/prefetches/SKILL.md
- Fusion skill. Start at RRF `k=2`, compare DBSF, then sweep `k`, then weights. Do not mix raw BM25 with cosine. https://skills.qdrant.tech/qdrant-search-quality/search-strategies/hybrid-search/combining-searches/SKILL.md
- Memory tiers. https://skills.qdrant.tech/qdrant-performance-optimization/memory-usage-optimization/SKILL.md
- Score boosting. A formula with no prefetch fails. An unscaled decay swamps an RRF score of 1.0. https://qdrant.tech/documentation/search/search-relevance/ and https://qdrant.tech/course/beginners/module-6/ranking-and-reranking/

## DuckDB behavior v1 implements

- FTS extension. `match_bm25` defaults `k=1.2`, `b=0.75`. Index defaults are Porter and English stopwords, which v1 turns off. Local copy used while writing this: the duckdb-2-skills checkout of `research/sources/duckdb-2.0/core_extensions/full_text_search.md`. Published page: https://duckdb.org/docs/2.0/core_extensions/full_text_search.html
- CLI version gate uses `duckdb -no-agent --version`, from the `duckdb` skill in that checkout. The bench itself uses the Python package so a query is not charged process startup.
- `vss` is experimental HNSW. Not in v1. https://duckdb.org/docs/2.0/core_extensions/vss.html
- Quack is beta and not a search server. https://duckdb.org/quack/faq.html

## Stars bar this repo is aimed at

Handbook: https://qdrant.github.io/qdrant-stars-handbook/

A Large submission needs reproducible code, not a feature tour, and it has to be shared. v1 is the reproducible core. It becomes that submission when a labeled corpus and the fusion chapter exist, and when the post is actually published. See `docs/roadmap.md`.

## FiQA run

- BEIR FiQA-2018 dataset, downloaded from `https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/fiqa.zip`, SHA256 `32c7df99ed21252fdfb2cf3f5673502a8d245ee0c44c4a133570d92ce2b3ad02`. 57,638 documents, 6,648 queries, 1,706 test qrels.
- Qdrant full-text BM25, per-query `k` and `b`, `ascii_folding`, and the sparse migration note. https://qdrant.tech/documentation/search/text-search/full-text-search/
- Qdrant hybrid queries, RRF, weighted RRF, and DBSF. https://qdrant.tech/documentation/search/hybrid-queries/
- Qdrant hybrid tuning order, held-out validation, and the RRF `k` values used here. https://qdrant.tech/documentation/search-tuning/how-to-tune-hybrid-search/
- Sparse BM25 options, including `avg_len`, `stemmer`, `stopwords`, and `ascii_folding`. https://qdrant.tech/documentation/search/text-search/sparse-vector-search/
- FastEmbed text embeddings and the default `BAAI/bge-small-en-v1.5`. The run uses `sentence-transformers/all-MiniLM-L6-v2` for CPU speed. https://qdrant.tech/documentation/fastembed/fastembed-quickstart/
- Per-tenant scoring statistics, the `params.idf.corpus` shape, the empty-corpus fallback, and the `is_tenant` index. https://qdrant.tech/documentation/manage-data/multitenancy/#per-tenant-scoring-statistics
- The tenant probe assigns tenants with a keyword taxonomy. It is not a customer workload. The queries are global FiQA queries whose positive qrels fall in the tenant; the qrels are restricted to the tenant.
- Qdrant 1.20.1 release notes, including PiPNN, cold payload filters, shared batch filters, shard transfer pipelining, and Turbo8/16 encoding. https://github.com/qdrant/qdrant/releases/tag/v1.20.1
- Qdrant feature flags source for 1.20.4 (`pipnn_graph_building` default false): https://github.com/qdrant/qdrant/blob/v1.20.4/lib/common/common/src/flags.rs
- PiPNN paper. https://arxiv.org/abs/2602.21247
- TurboQuant datatypes, not quantization: `float32`, `float16`, `turbo16`, `turbo8`, `turbo4`. https://qdrant.tech/documentation/manage-data/vectors/#turboquant-datatypes
- Memory tiers and cold storage. https://qdrant.tech/documentation/ops-configuration/memory-tiers/
- DuckDB 2.0 VSS: HNSW on `FLOAT[N]`, `array_cosine_distance`, literal vector and literal `LIMIT` for top-k pushdown, experimental persistence. https://duckdb.org/docs/2.0/core_extensions/vss.html
- DuckDB 2.0 skills checkout used for the VSS, FTS, VARIANT, async I/O, Quack, and agent notes: https://github.com/srimon12/duckdb-2-skills
- DuckDB FTS `match_bm25` defaults and the index knobs. https://duckdb.org/docs/2.0/core_extensions/full_text_search.html

The `word` tokenizer is approximated in Python for the diff. Qdrant does not expose its indexed terms. The aligned 50-document sample is an exact match on FiQA; that is evidence, not a proof for other languages or scripts.

## Market context, not implemented

- `@mastra/duckdb` 1.15.0, published 2026-10-21, is an in-process HNSW store. https://www.npmjs.com/package/@mastra/duckdb
- Official code search demo still prefetches sparse `Qdrant/bm25`. https://github.com/qdrant/demo-code-search
- `qdrant-labs/multitenancy-qdrant-guide` shipped 2026-10-19. Do not rewrite it. Measure `idf.corpus` instead.

The longer argument is `docs/research.md`.
