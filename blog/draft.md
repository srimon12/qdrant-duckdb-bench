# Keyword rank, two engines, one lake

DuckDB 2.0 FTS against Qdrant 1.20 text BM25 on FiQA-2018.

## The short version

Two releases landed a day apart. DuckDB 2.0 kept BM25 inside the SQL engine. Qdrant 1.20 put BM25 on a full-text payload index, so keyword ranking no longer needs a sparse embedding pass or a hand-set `avg_len`.

I put both engines on the same 57,638 FiQA documents, the same 648 judged queries, and the same BM25 `k=1.2`, `b=0.75`. Then I aligned the text processing and measured what happened.

The aligned keyword arms returned the same ranking. On 476 held-out queries, both scored 0.2406 nDCG@10. On 4,759 shared hits, the Qdrant score divided by the DuckDB score had a median of 2.3026 and a standard deviation of 0.0005. That is `ln(10)`. The two engines are the same BM25 with a different log base once the token streams match.

The operational numbers are not the same. At 57,638 documents, DuckDB FTS had a p95 of 51 ms in the full test run. Qdrant text BM25 had a p95 of 4.5 ms. DuckDB built its index in 1.6 s. Qdrant took 4.2 s.

The quality story belongs to dense retrieval, not to the keyword engine. MiniLM dense scored 0.3665. The dev-selected fusion configuration scored 0.3777, a gain of 0.0112 with a 95% interval of [-0.0062, +0.0284]. The interval crosses zero. Fusion did not separate itself from dense on this split.

That is the honest result. The keyword engine choice is about where the index lives and what it costs to keep there. It is not about a quality gap between two BM25 implementations that agree.

## The setup

Corpus: BEIR FiQA-2018, 57,638 documents, 6,648 queries, 1,706 qrels rows, 648 judged queries.

Split: 172 dev queries for tuning, 476 test queries for the table. The split is a stable hash of the query id, not a random draw at report time.

Text profile, aligned:

- DuckDB: no stemmer, no stopwords, lowercase, accents stripped, digits kept.
- Qdrant text index: `word` tokenizer, lowercase, ASCII folding, no stemmer, no stopwords.
- BM25: `k=1.2`, `b=0.75` on both.
- One Qdrant shard.

Dense model: `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, run locally with FastEmbed. No paid API.

Fusion: 200 candidates per leg, then RRF or DBSF, then the top 10. The order is the Qdrant tuning guide. Each leg alone, default RRF at `k=2` against DBSF, then a `k` sweep, then weights at the winning `k`. The selected configuration is the only one promoted from dev to test.

Versions: DuckDB Python 2.0.0, DuckDB CLI v2.0.0 `d54cbbe3df`, Qdrant `qdrant/qdrant:v1.20.0` commit `222b2e44ab1c3f17e8246396ead6558e45041df7`, FastEmbed 0.9.0.

The full table, the Parquet, and the report are in the repo. This post quotes the held-out test split.

## The table

| Arm | nDCG@10 | Recall@10 | MRR@10 | p95 | Build | Bytes/point |
| --- | --- | --- | --- | --- | --- | --- |
| DuckDB FTS, aligned | 0.2406 | 0.2956 | 0.3050 | 51.3 ms | 1.6 s | 1.8 KB |
| DuckDB FTS, defaults | 0.2477 | 0.2993 | 0.3112 | 18.3 ms | 3.1 s | 1.6 KB |
| Qdrant text BM25 | 0.2406 | 0.2956 | 0.3050 | 4.5 ms | 4.2 s | 2.4 KB |
| Qdrant sparse BM25, `avg_len=256` | 0.2513 | 0.2999 | 0.3169 | 4.5 ms | 5.3 s | 2.5 KB |
| Qdrant sparse BM25, measured `avg_len` | 0.2528 | 0.3140 | 0.3098 | 4.7 ms | 5.5 s | 2.5 KB |
| Qdrant sparse BM25, aligned | 0.2407 | 0.2956 | 0.3052 | 4.2 ms | 5.2 s | 5.4 KB |
| Qdrant dense, MiniLM | 0.3665 | 0.4279 | 0.4477 | 5.9 ms | 16.5 s | 8.9 KB |
| Dense + text, RRF `k=2` | 0.3713 | 0.4431 | 0.4513 | 7.4 ms | 23.0 s | 12.6 KB |
| Dense + text, DBSF | 0.3794 | 0.4494 | 0.4607 | 7.3 ms | 23.0 s | 12.6 KB |
| Selected fusion, RRF `k=5`, weights 2:1 | 0.3777 | 0.4508 | 0.4526 | 8.2 ms | 23.0 s | 12.6 KB |
| Dense + sparse, RRF `k=2` | 0.3747 | 0.4388 | 0.4472 | 7.7 ms | 23.0 s | 12.6 KB |

Read the latency column with the machine in mind. One laptop, one shard, one request at a time, localhost HTTP for Qdrant and in process for DuckDB. It is a shape, not a service-level agreement.

The bytes column is the on-disk collection divided by points. It includes payload text and segment overhead. It is not a pure vector size.

## The tokenizer trap

The word BM25 hides three different text pipelines.

DuckDB `fts` defaults to the Porter stemmer, English stopwords, lowercase, accent stripping, and an `ignore` regex that drops digits. A Qdrant full-text index defaults to the `word` tokenizer and lowercase, with no stemmer and no stopwords. Qdrant's sparse `qdrant/bm25` model defaults to English stemming and English stopwords.

Those are three different rankers. On FiQA, the differences are small. That does not make them interchangeable.

I compared DuckDB's indexed terms with a Python approximation of the Qdrant `word` tokenizer on 50 documents.

| Comparison | Exact token match | Mean Jaccard |
| --- | --- | --- |
| DuckDB aligned vs Qdrant word | 100% | 1.000 |
| DuckDB defaults vs Qdrant word | 54% | 0.987 |

The aligned streams match exactly. The default streams differ on digits, stems, and stopwords. The 0.2477 nDCG of the DuckDB default arm and the 0.2513 of the Qdrant sparse default arm are not the aligned ranker. They are a different ranker that happened to score slightly higher on this dataset.

That is the trap. If you migrate from sparse BM25 to the 1.20 text index and leave the index defaults alone, you change the ranking function. The migration docs say to match the tokenizer, stemmer, stopword list, and ASCII folding. This is why. The change was small on FiQA. It will not be small on code, product identifiers, or text with numbers.

The aligned sparse arm is also a warning about the cost of alignment. It stores more terms than the default sparse arm, so it takes 5.4 KB per point instead of 2.5 KB. The text index stays at 2.4 KB. Alignment is cheaper on the 1.20 text index because the terms live in the payload index, not in a second vector.

## The log-base sidebar

Raw BM25 scores are not comparable across engines. The fixture showed the tidy case. Six documents, no punctuation, identical tokens. Qdrant divided by DuckDB sat at 2.302585 on every shared hit. `ln(10)` is 2.302585.

FiQA kept the same ratio for the aligned pair. 4,759 shared hits, median 2.3026, standard deviation 0.0005, 100% of the ratios within 1% of the median.

The default-sparse pair did not. Median 3.0140, standard deviation 0.4305, only 6.9% of the ratios within 1% of the median, and a range from 2.18 to 8.06.

A constant factor does not reorder unequal scores. A varying factor means the inputs changed. Do not linearly mix a BM25 score with a cosine score, and do not compare raw BM25 scores across two engines that did not align their token streams.

## Fusion

Dense retrieval is the strongest single arm on FiQA. 0.3665 nDCG@10 against 0.2406 for the aligned keyword arms. The gap is much larger than any keyword tokenizer choice.

Fusion helped a little. On dev, the `k` sweep picked `k=5` with equal weights at 0.3748. The weight sweep at `k=5` picked dense 2 : text 1 at 0.3832. DBSF scored 0.3606 on dev.

On test, the selected RRF configuration scored 0.3777. DBSF scored 0.3794. The two are 0.0017 apart. The dev selection picked RRF. The test point estimate favors DBSF. That is what a small, noisy gain looks like.

The paired comparison against dense is the number that matters. The selected fusion beat dense by 0.0112 nDCG, with a 95% interval of [-0.0062, +0.0284]. 110 wins, 135 losses, 231 ties over 476 queries. The interval crosses zero.

So the right sentence is not "hybrid search wins." It is "on FiQA, with MiniLM, fusion's point estimate is above dense and the interval is not." If you need fusion for a different reason, run this check on your own labels. If you are choosing a keyword engine, the fusion result does not decide it.

## Tenants

The docs warn that shard-wide BM25 statistics blend tenants. I built a synthetic tenant split on FiQA to measure the size of that effect.

The assignment is a keyword taxonomy. A document lands in the first matching tenant: mortgage, tax, retirement, investing, credit, then general. That gives one large general tenant and several smaller topic tenants with different vocabularies. The retrieval filter is the tenant in both arms. The only change is `params.idf.corpus`, which scopes IDF and average document length to the tenant.

| Tenant | Docs | Queries | nDCG shard stats | nDCG tenant stats | Delta | 95% CI |
| --- | --- | --- | --- | --- | --- | --- |
| retirement | 1,547 | 56 | 0.3680 | 0.3780 | +0.0100 | [-0.0212, +0.0370] |
| mortgage | 2,744 | 92 | 0.2821 | 0.2639 | -0.0183 | [-0.0394, +0.0059] |
| credit | 3,783 | 79 | 0.2401 | 0.2440 | +0.0039 | [-0.0108, +0.0210] |
| tax | 7,869 | 202 | 0.3149 | 0.3281 | +0.0131 | [-0.0020, +0.0282] |
| investing | 10,335 | 326 | 0.2875 | 0.2792 | -0.0082 | [-0.0185, +0.0011] |
| general | 31,360 | 244 | 0.2475 | 0.2523 | +0.0048 | [-0.0057, +0.0155] |

Every interval crosses zero. The largest absolute change is the mortgage tenant at -0.0183. The smallest tenant, retirement at 1,547 documents, gains +0.0100. The direction flips by tenant. Global statistics helped mortgage and hurt retirement.

That is the useful result. The mechanism is real, but it is not a guaranteed win or a guaranteed loss. On this synthetic split, the switch did not produce a difference the data can separate. If you run a shared collection with BM25 and tenants have distinct vocabularies, measure your tenants. Do not enable `idf.corpus` because a blog post said it is best practice, and do not skip it because this table is small.

The caveat is important. The tenant assignment is synthetic. The queries are global FiQA queries whose positive qrels fall in the tenant, and the qrels are restricted to the tenant. It measures the mechanism, not a customer workload.

## The scale curve and the decision

I ran the two text arms on 10,000, 25,000, and 57,638 documents with the same 100 test queries.

| Documents | DuckDB p95 | Qdrant p95 | DuckDB build | Qdrant build |
| --- | --- | --- | --- | --- |
| 10,000 | 16.4 ms | 5.0 ms | 0.3 s | 1.0 s |
| 25,000 | 26.8 ms | 4.9 ms | 0.8 s | 1.8 s |
| 57,638 | 50.0 ms | 5.2 ms | 1.6 s | 4.2 s |

DuckDB scores every document for each query. Qdrant reads an inverted index. The query curves go in opposite directions. DuckDB also builds faster at every size, though both build times are small at this scale.

At 57,638 documents, DuckDB's p95 is at the 50 ms line on this laptop. Qdrant stays near 5 ms.

That gives a decision with a named row count, not a vibe.

- One tenant, keyword-only, ordinary SQL filters, and a p95 budget above 50 ms at this size: DuckDB is enough. The quality is identical to the aligned Qdrant text arm. There is no second process to run.
- A p95 budget below 10 ms, dense fusion, payload filters before HNSW, per-tenant statistics, or an index that has to stay up while the lake reloads: Qdrant. The 1.20 text index gives you the keyword leg without a sparse embedding pass.
- Shared collection with BM25 and more than one tenant: the tenant section measures `params.idf.corpus` on this synthetic split. The effect was small and no interval excluded zero. Measure your own tenants before you make the switch a default.

The fixture is still the smoke test. The FiQA table is the citable one. The repo has both.

## What 1.20 removed and what it did not

Removed:

- The sparse inference pass for the keyword leg. The text is already in the payload. Qdrant builds the index from it.
- The hand-maintained `avg_len`. The full-text index computes the average document length from the data.
- The need to upload a second vector per point just to rank keywords. The text index is on the payload field.

Not removed:

- Dense embeddings. The dense leg still needs a model and a vector per point.
- Fusion tuning. RRF `k` and weights still need labels. The default `k=2` is not the paper's 60, and neither is automatically right.
- Per-tenant statistics. `params.idf.corpus` is a separate switch, and it does not fall back to shard statistics when the corpus is empty.
- The tokenizer choice. The index defaults are a ranker. Align them or measure the change.
- The operational cost of a server. Qdrant is faster to query here. It is still a service to run, upgrade, and monitor.

The 1.20 text index is a real simplification. It is not a free quality upgrade, and it is not a reason to delete a working sparse pipeline without measuring the migration.

## Reproduce

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
docker compose up -d
make test
make bench
make fiqa
```

`make fiqa` downloads FiQA-2018, converts it, embeds the corpus with FastEmbed, builds the DuckDB and Qdrant arms, selects fusion on dev, and writes the test table. The first run pays the model download and the CPU embedding time. The embeddings are cached after that.

The artifacts are `results/fiqa-report.md`, `results/fiqa/rankings.parquet`, `results/fiqa/metrics.parquet`, `results/fiqa/arms.parquet`, `results/fiqa/builds.parquet`, and `results/fiqa/scaling.md`. The report generator is `src/hybrid_lake/report.py`. The tables in this post come from those files.

The tenant measurement is in this post. The next chapters are the pgvector migration and TurboQuant under write load. They reuse the same rankings and qrels shape. The point of the repo is that the next arm is a row in the same file, not a new demo.
