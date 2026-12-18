# Qdrant 1.20 x DuckDB 2.0: what to build

> Historical brief from 2026-10-22. Current pinned versions and measured results are in `README.md` and `results/fiqa-report.md`.

Copied from the duckdb-2-skills research session on 2026-10-22. This is the brief the v1 code was cut from. The product docs in this folder (`prd.md`, `plan.md`, `roadmap.md`, `handover.md`) supersede it where they disagree.

Written 2026-10-22. Sources are the release posts, the Qdrant docs and skills registry, the Stars handbook, and the DuckDB 2.0 skills in this repo. Numbers below are theirs until a local run replaces them.

## The short version

Ship one repo, one benchmark, and one blog. DuckDB 2.0 holds the corpus, the labels, and the scores. Qdrant 1.20 does the search people actually ship: keyword rank on stored text, dense retrieval, fusion, and per-tenant statistics.

The piece people will read this week is not "here is BM25" and not "here is VARIANT". It is a table that answers the question the two releases created on the same two days: when the keyword leg can live in SQL, and when it has to move to Qdrant.

Call the repo something plain, like `hybrid-on-the-lake`. Pin `qdrant/qdrant:v1.20.0` and DuckDB `v2.0.0`. Commit the Parquet of results, or a script that rebuilds it. That package is a Large Stars submission if you promote it, and it can sit for months because hybrid tuning does not go stale when the next minor ships.

## What just shipped

DuckDB 2.0.0 LTS "Cinnamon Teal" (GitHub release name Cyanoptera) came out on 2026-10-21. Support runs to at least October 2027. The parts that matter here:

- The `fts` extension is still the BM25 engine. `match_bm25` defaults are `k = 1.2` and `b = 0.75`, the same defaults Qdrant uses. The index defaults are not the same. See the trap below.
- `vss` is still an experimental HNSW index on `FLOAT[n]` via `CREATE INDEX ... USING HNSW` and `array_distance` plus `LIMIT`.
- Async I/O reads Parquet, CSV, and DuckDB files in the background. MotherDuck measured about 2x to 3x on S3 versus 1.5, and about 1.5x on a cold local SSD. Hot cache barely moves. Quote the S3 number only if the bench actually reads object storage.
- `VARIANT` is a binary semi-structured column with shredding. Use it for Qdrant hit payloads and for run configs whose shape changes per arm. Keep `JSON` only when you need the original text or `json_set`.
- Quack serves a DuckDB file over HTTP. `CONNECT` routes a session at it. The Quack FAQ still calls the protocol beta and fine for prototyping. Do not describe it as a production search server.
- Agent mode (`duckdb -agent`) prints compact Markdown, JSON errors, a row cap, and a result hash. DuckDB's own TPC-H check cut tokens the model read by 59%. Use it so an agent can ask the results file questions. It is a property of the repo, not the topic.
- Storage version 69. A file created by 2.0 cannot be opened by 1.x.

Qdrant 1.20.0 came out on 2026-10-22. The press lead is BM25 on a full-text index. The parts that matter here:

- A payload text field with `scoring: true` ranks with BM25. Qdrant computes document count, document frequency, and average document length from the data. `k` and `b` are per query, so a sweep does not rebuild the index. A `text` query is a normal Query API query and can be a prefetch.
- Sparse `qdrant/bm25` still exists. Migration is: index the payload text, match the sparse model's text processing, replace the sparse query with a `text` query. You do not re-upload points if the text is already in the payload. Scores will differ, especially when the old `avg_len` was wrong.
- Default text processing on a full-text index is the `word` tokenizer plus lowercasing, and no stemmer and no stopwords. Default sparse `qdrant/bm25` applies English stemming and English stopwords. Those two "BM25" arms are different rankers until you configure them the same way.
- The `code` tokenizer splits identifiers on underscores and case changes, keeps the full identifier, and handles acronyms. `getUserName`, `get_user_name`, and `user name` match.
- `params.idf.corpus` (1.19, documented against text queries in the 1.20 multitenancy page) scopes BM25 statistics to a tenant filter. Without it, payload multitenancy shares shard-wide statistics. A term's rarity is then the whole shard, not the tenant.
- Per-element payload indexes (`nested: true`) answer nested filters from the index. Qdrant's own bench on 100,000 points, payloads already in RAM, was 7x to 38x. Disk payloads should be further apart. Cite that as theirs until you reproduce it.
- `turbo16` matches `float32` recall@10 within 0.001 on their 12 datasets and stores half the bytes. `turbo8` lands near `float16` at half of that again, and beat scalar quantization on recall on 10 of 11 datasets at similar latency while storing about a fifth of the bytes, because scalar quantization keeps the float32 originals. `turbo4` is the small one and can drop recall. Their HNSW settings were `m=16`, `ef_construct=100`, `hnsw_ef=128`.
- ID tracker memory tiers. Pinned is about 52 bytes per point, so 100 million points is about 5 GB. `cold` and `cached` are new in 1.20.
- Inline storage no longer duplicates vectors. After upgrade, those vectors follow `hnsw_config.memory`. Do not trip on this while benchmarking an upgraded cluster.

## What the market is actually arguing

Three conversations are live, and they collide in one bench.

People are collapsing search into the SQL engine. On 2026-10-21 Mastra published `@mastra/duckdb`, an in-process HNSW store with no server. DuckDB's own `vss` and `fts` extensions are the same pitch: exact-ish neighbors and BM25 without leaving the process. A community `tantivy` extension also offers BM25 and caps indexing at 1,000,000 rows per call. Use official `fts` as the DuckDB arm. The tantivy cap would become the story.

Qdrant's own headline is that hybrid no longer needs a sparse embedding pipeline. The Business Wire post on 2026-10-22 says keyword rank runs on text already stored, and statistics update as documents change. The official hybrid doc page still shows the old shape, a dense named vector plus a sparse BM25 vector. The skill `qdrant-hybrid-search-prefetches` still says Qdrant does not compute `avg_len` and that you must calibrate it. That sentence is true for sparse BM25. It is false for a 1.20 full-text index. The skill also says payload filtering does not rank. A `text` query does. Community write-ups have not caught up, because the feature is a day old. The official code-search demo (`qdrant/demo-code-search`) still prefetches `model: "Qdrant/bm25"` into a sparse vector.

Enterprise questions on the Stars list have not moved. Multitenancy is the one they mark High, because it shows up on sales calls: payload partition versus collection-per-tenant, `is_tenant=true`, tiered tenants, per-tenant statistics. Migration from another vector store or from pgvector is the other High. Score boosting, faceted navigation, hybrid in production, and a TurboQuant bench with write load are Medium, and the list says score boosting still has almost no community write-ups.

Official labs already covered the nearby ground this month. Do not redo these as the lead:

- `qdrant-labs/multitenancy-qdrant-guide` (2026-10-19)
- `qdrant-labs/chunking-guide-methods` and the UltraBERT "RIP chunking?" post (2026-10-19)
- `qdrant-labs/miracl-static-embeddings` (2026-10-22)
- `qdrant-labs/reachy-edge-memory` and the Reachy blog (mid-October)
- A community score-boosting shop demo exists (`gururaser/qdrant-score-boosting-ecommerce`, image `v1.17.0`) but it does not measure a labeled metric

A Star guide that restates the multitenancy article loses to the labs repo from three days ago. A measurement of how badly global BM25 statistics hurt a small tenant does not.

## Rules the skills impose on the bench

These are easy to violate and they make the blog wrong.

1. Do not pick BM25, RRF, or DBSF without labels. `qdrant-hybrid-search-prefetches` and `qdrant-hybrid-search-combining` both say this outright.
2. Tune fusion in their order. Confirm fusion beats each leg. Compare default RRF with DBSF before you touch parameters. Then sweep `k`. Then sweep weights. A weight pair is only valid for the `k` it was tuned with.
3. Qdrant's RRF default is `k=2` with equal weights. The Cormack, Clarke, and Buettcher paper used 60. A blog that "tunes k" from 60 and never tries 2 is tuning a different algorithm than the one Qdrant runs by default.
4. Do not linearly mix raw BM25 with cosine. The scales are not comparable. RRF or DBSF first. A formula query only after you have a reason (recency, stock, distance) and after each `$score[i]` is normalized. Set `defaults` for every `$score[i]`. Reordering the `prefetch` list silently retargets the weights.
5. A formula with no prefetch fails: `cannot apply Formula without prefetches`. On a hybrid query the top RRF score when both legs agree is 1.0. An unscaled decay added on top swamps the fusion. The beginners course says to print the fused scores and scale the decay to them.
6. Align tokenization before you compare rankers. DuckDB `fts` defaults to the Porter stemmer, 571 English stopwords, lowercase, accent stripping, and `ignore = '(\\.|[^a-z])+'` (non-letters dropped). A Qdrant full-text index defaults to no stemmer and no stopwords. Sparse `qdrant/bm25` defaults to English stemming and stopwords. Pick one processing profile, set all three engines to it, and put that profile in the results table. The interesting second chart is the same engines on their defaults, so readers see how much of the gap was configuration.
7. BM25 statistics are per shard. One node, one shard, or say so. After deletes, statistics can be stale until the optimizer rebuilds the segment. Deleted points do not come back, but scores can drift.
8. `idf.corpus` is not the retrieval filter. The docs' example retrieves `group_id = user_1 AND year = 2024` and computes statistics on `group_id = user_1` only. An empty corpus does not fall back to shard stats. Every term gets the same weight, length normalization turns off, and the ranker becomes raw term frequency. On user-defined sharding the corpus filter does not cross shards.
9. Create payload indexes, including `is_tenant=true` on the tenant key, before you build HNSW, or you do not get filterable edges. Cloud strict mode rejects filters on unindexed fields.
10. Quack is beta. `vss` is experimental. Say both in the post.

## The flagship

**Hybrid on the lake.** One corpus, five retrieval arms, scores joined in DuckDB, one decision at the end.

Arms:

| Arm | Where it runs | What it proves |
| --- | --- | --- |
| DuckDB `fts` `match_bm25` | In process | Keyword rank with no server |
| DuckDB `vss` HNSW | In process | The "just use DuckDB" dense arm Mastra is selling |
| Qdrant sparse `qdrant/bm25` | Server, old path | Inference cost, stored sparse vectors, manual `avg_len` |
| Qdrant `text` query on a full-text index | Server, 1.20 | Keyword rank with no sparse pipeline |
| Dense prefetch plus the 1.20 text prefetch, fused | Server | RRF at `k=2`, a `k` sweep, DBSF, then weights |

DuckDB's job, using the skills in this repo:

- `duckdb-files` reads the corpus Parquet. If you put it on S3, async I/O is the 2.0 feature worth a line in the post. If you read a local hot file, do not claim the S3 speedup.
- `duckdb-variant` stores each hit list and each run config. Shred the fields you filter on (`arm`, `k`, `ndcg_at_10`, `p50_ms`). Leave the raw response as the unshredded remainder.
- `duckdb` agent mode is how you query `results.parquet` from a coding agent. `duckdb -json` is how the runner writes rows.
- `duckdb-quack` can serve the results file so a second process `CONNECT`s and asks "which k won on FiQA". Keep it on localhost. It is a demo of the results browser, not of search.
- Optional `duckdb-sql` trigger: an audit row when a judgment file is replaced, so a rerun is traceable.

Qdrant's job:

- One collection. Dense named vector from a local model (FastEmbed, so the cost table does not depend on a paid API). Payload holds the raw text.
- Full-text index with `scoring: true` and the aligned stemmer and stopwords.
- A second collection, or a sparse named vector on the same points, for the old BM25 path. Report bytes per point and index time next to quality. That is the Cloud Inference topic, answered with a bill of materials instead of a tutorial: you still embed the dense leg, and you stop embedding the keyword leg.
- For the tenant chapter, `is_tenant=true` on `group_id`, and the same queries with and without `params.idf.corpus`.

Corpus, keep it small enough to rerun on a laptop and standard enough that a retrieval person trusts it:

- BEIR FiQA-2018. Short financial text. Keyword and paraphrase both matter. Hybrid papers already use it.
- One longer set beside it, SciFact or NFCorpus. If the two sets disagree, that is the result. Do not average them into one number and hide it.
- Skip full MS MARCO for v1. It changes the post into an engineering diary about ingest.

Metrics, computed in SQL, not in a notebook you cannot rerun: nDCG@10, recall@10, MRR@10, p50 and p95 latency, index build time, bytes per point. Store the qrels in DuckDB and join. Publish the query set.

The tenant chapter is the High-priority topic, inside this repo rather than as a second explainer. Build a skewed mix: many small tenants, a few large ones, disjoint vocabularies plus a shared vocabulary. Report nDCG for a small tenant under shard-wide statistics and under `idf.corpus`. The skill's claim is that global IDF distorts tenants whose vocabulary differs. Measure the distortion. If it is tiny on this data, say so. That is more useful than repeating the docs.

The decision the post is allowed to make, after the table exists:

- One tenant, corpus small enough that `fts` and `vss` hit your latency budget, filters that are ordinary SQL: stay in DuckDB. Name the row count where that stopped being true in your run.
- Keyword plus meaning, payload filters, more than one tenant, quantization, or the index has to stay up while the lake reloads: Qdrant. On 1.20 the keyword leg is a text index.
- Any shared collection with BM25: set `idf.corpus` or put the tenant on its own shard. Publishing the nDCG drop is the reason a buyer forwards the post.

Migration is a chapter, not a second project. DuckDB 2.0 `CONNECT 'postgres:dbname=... host=...'` reads a pgvector table. `COPY` to Parquet, load Qdrant, and put pgvector's recall and latency in the same results file. That is the High-priority migration topic with a number. Snapshot restore and a dual-write cutover can be a short appendix once the numbers exist. A cutover guide with no before-and-after is a Small submission.

## Two follow-ons, only after the table exists

**Business ranker.** Stars list this as Medium and almost uncovered, and it is the commercially useful one. The gap is a labeled before-and-after, not another formula screenshot.

Use a catalog DuckDB already knows how to aggregate: price, stock, published_at, a geo point, an array of offers. 1.20 per-element indexes are the new piece. A nested filter ("one offer from this shop under this price") used to read payloads. Build the facet counts Qdrant returns for a sidebar, and check them against a DuckDB `GROUP BY` on the same payload export. They should match. If they do not, that is the post.

Then rescore with a formula: fused retrieval, then `exp_decay` on recency, `gauss_decay` on geo, a stock multiplier. Sweep the decay coefficient in DuckDB. The academy warning about decay drowning an RRF score of 1.0 is the section most readers have not seen. Report nDCG and a business metric you define in advance (in-stock rate in the top 10, or distance). Do not invent a Learning-to-Rank comparison unless you train one.

Reproduce the nested-index latency claim on your catalog before quoting 7x to 38x as your result. Hardware, point count, and whether payloads were in RAM go in the table.

**TurboQuant under write load.** The 1.20 blog already published recall, reconstruction error, and search latency for `turbo16`, `turbo8`, and `turbo4`. Do not redraw that chart. The Stars line asks for large vectors and high write load, which the blog does not center.

Arms: `float32`, `float16`, `turbo16`, `turbo8`, `turbo4`, and scalar quantization with rescoring. Use one dataset they named (so a reader can check you) and one high-dimension embedding set at 1536 or 3072. Measure load time, optimizer RSS, disk per vector, search p50 while a writer is appending, and recall@10 against an exact DuckDB `vss` or brute-force scan on a sample. Honest means publishing the dataset where `turbo4` falls over, because they already said it can.

ID tracker tier belongs in the same run. At tens of millions of points the 52 bytes is a line item. At laptop scale it is noise. Say which scale you ran.

## Leave these alone as standalone posts

- A multitenancy explainer. Labs shipped the guide on 2026-10-19. The measurement belongs in the flagship.
- Chunking, UltraBERT, static embeddings, Qdrant Edge. Covered this month, and the Stars list marks Edge as Low.
- Filterable HNSW as its own tour. Low on the list. One paragraph in the tenant chapter is enough: index first, then load, and ACORN is the fallback for AND filters and high-cardinality values. A bench of that is a different paper.
- MMR as its own post. Medium on the list, and generic RAG blogs already own "diversify the chunks". Only add it if the hybrid top 10 on your corpus is visibly redundant and you can show nDCG moving.
- Cloud Inference as a how-to. The flagship cost table answers it. A second tutorial on FastEmbed competes with the docs.
- "Why not self-host." It reads as a sales post unless you have your own hours, failed upgrades, and backup scripts. Quack being beta is a useful sentence inside the migration chapter. It is not an article.

## Repo shape

```text
hybrid-on-the-lake/
  README.md              # the decision, then how to rerun
  data/download.sh       # BEIR FiQA + the second set, qrels
  sql/fts.sql            # aligned stemmer/stopwords, match_bm25
  sql/score.sql          # nDCG, recall, MRR from qrels
  qdrant/collection.py   # dense + text index + optional sparse
  bench/run.py           # one row per (arm, query, k) into Parquet
  results/summary.parquet
  blog/draft.md
```

Pin versions in the README. Record the machine, the Qdrant memory tier, HNSW `m` and `ef`, the embedding model, and the text-processing profile in a `VARIANT` column on every run. A result row without that config is not citable.

Blog order:

1. The table. Five arms, two datasets, quality and latency and bytes.
2. The tokenizer trap, with the default-versus-aligned chart.
3. The tenant distortion chart.
4. The decision, with the row count where DuckDB stopped being enough on your machine.
5. What 1.20 removed from the pipeline (sparse inference, hand-maintained `avg_len`) and what it did not (dense embeddings, fusion tuning, tenant statistics).

Promote it. The Stars Medium bar requires that the work was actually shared. The Large bar requires code someone else can rerun. Both are met by this repo if the Parquet and the script are in it. A screenshot of a dashboard is neither.

## Suggested order of work

1. FiQA into DuckDB. FTS index with Qdrant-matching processing. nDCG SQL checked against a known small example you compute by hand.
2. Same points into Qdrant 1.20. Text index only, no dense yet. Compare to DuckDB FTS. This is the blog even if you stop here, and it is new.
3. Add dense and the fusion sweep, in the skill's order. This is the full flagship.
4. Add the skewed tenants and `idf.corpus`.
5. pgvector chapter via `CONNECT`, if a Postgres is easy to stand up.
6. Only then the catalog ranker, then TurboQuant write load.

Steps 1 to 3 are the thing to announce. Steps 4 to 6 are follow-up posts that reuse the same results file, which is how this stays one project instead of five unrelated repos.

## Sources

- DuckDB 2.0.0 announcement, 2026-10-21: https://duckdb.org/2026/10/21/announcing-duckdb-200.html
- DuckDB 2.0 migration and what's-new: https://duckdb.org/docs/2.0/operations_manual/migration.html and https://duckdb.org/docs/2.0/whats_new_in_the_docs.html
- DuckDB FTS (local copy in `research/sources/duckdb-2.0/core_extensions/full_text_search.md`): `match_bm25` defaults `k=1.2`, `b=0.75`; stemmer default `porter`; stopwords default `english`
- DuckDB VSS (local copy in `research/sources/duckdb-2.0/core_extensions/vss.md`): experimental HNSW
- Skills in this repo used for the DuckDB side: `skills/duckdb`, `skills/duckdb-variant`, `skills/duckdb-quack`, `skills/duckdb-files`
- Quack FAQ, beta: https://duckdb.org/quack/faq.html
- MotherDuck on async I/O speedups: https://motherduck.com/blog/why-duckdb-20-is-faster/
- Qdrant 1.20 release post: https://qdrant.tech/blog/qdrant-1.20.x/
- Business Wire, 2026-10-22: https://www.businesswire.com/news/home/20261022243967/en/Qdrant-1.20-Simplifies-Hybrid-Search-by-Ranking-Keywords-Directly-on-Stored-Text
- Full-text BM25: https://qdrant.tech/documentation/search/text-search/full-text-search/
- Multitenancy and per-tenant scoring statistics: https://qdrant.tech/documentation/manage-data/multitenancy/
- Hybrid fusion tuning skill: https://skills.qdrant.tech/qdrant-search-quality/search-strategies/hybrid-search/combining-searches/SKILL.md
- Hybrid prefetch skill (sparse `avg_len` warning): https://skills.qdrant.tech/qdrant-search-quality/search-strategies/hybrid-search/prefetches/SKILL.md
- Memory tiers skill: https://skills.qdrant.tech/qdrant-performance-optimization/memory-usage-optimization/SKILL.md
- Score boosting: https://qdrant.tech/documentation/search/search-relevance/ and https://qdrant.tech/course/beginners/module-6/ranking-and-reranking/
- Stars handbook, tier bars: https://qdrant.github.io/qdrant-stars-handbook/
- Official code-search demo still on sparse BM25: https://github.com/qdrant/demo-code-search
- Mastra DuckDB vector store, 2026-10-21: https://www.npmjs.com/package/@mastra/duckdb
