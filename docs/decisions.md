# Decisions

## DuckDB judges, Qdrant ranks

Grades, nDCG, and the Parquet live in DuckDB. Qdrant never sees the qrels. That split is the product. A later arm (dense, sparse, `vss`, pgvector) only adds ranking rows.

## REST, not qdrant-client

The 1.20 `text` query was probed with curl against the server. The bench sends those bodies with `urllib`. A client release is not on the critical path, and Python 3.14 does not need a second native wheel.

## In-process DuckDB, CLI only as a version check

`duckdb` 2.0.0 from PyPI runs the FTS index. The CLI is still checked with `-no-agent --version` because that is the binary the DuckDB 2.0 skill tells agents to trust. Search latency is not taken from the CLI. A fresh process per query would dominate a six-document bench.

## Same knobs, not a claim of the same tokenizer

Profile `aligned-v1` turns stemming and stopwords off on both sides and sets `k=1.2`, `b=0.75`. DuckDB still has an `ignore` regex. Qdrant still has the `word` tokenizer. The fixture is spaces and letters so this gap does not show. The report says so.

## Dummy vector, HNSW off

Qdrant 1.20 still wants a vector slot to create the collection we used. Every point stores `[1, 0, 0, 0]`. `hnsw_config.m` is 0. If a later arm searches that vector, the run is wrong.

## Tie break is doc_id

On `q_gamma`, `d1` and `d5` tie. Qdrant's raw order put `d5` first on one run and would have moved nDCG from 1.0 to about 0.973, because `d1` is grade 2 and `d5` is grade 1. Both arms now sort ties by `doc_id`. The tie is still printed. It is not allowed to flap the table.

## Fixture grades are not a paper

`q_alpha_beta` gives grade 3 to any document that contains both words. Both engines find those documents. nDCG of 1.0 means "the pipeline agrees with a grade sheet written to be obvious." The blog uses FiQA, or it does not quote nDCG.

## Port 6335

Compose publishes 6335 so a Qdrant the user already runs on 6333 stays up.

## No blog in this version

The post needs a labeled set and a fusion chapter before it is worth publishing. Writing it against the fixture would overclaim. The outline is `docs/blog-brief.md`.
