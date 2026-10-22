# Blog brief

Status 2026-10-23: the FiQA table, the scale probe, and the tenant chart exist. The draft is `blog/draft.md`. The tenant result is small and no interval excludes zero. Publish it as a negative result, not as proof that `idf.corpus` is required.

Do not draft the post from the fixture alone. Publish after the FiQA chapter in `docs/roadmap.md` has a table. Until then this file is the reference: title, claims, and the order of the piece.

## Working title

Keyword rank, two engines, one lake. DuckDB 2.0 FTS against Qdrant 1.20 text BM25.

A second title if the fusion chapter lands in the same post: When hybrid search should leave SQL.

## What v1 already lets you say

Say it as a pipeline note, not as a bake-off.

- Both engines ran the profile `aligned-v1`: no stemmer, no stopwords, lowercase, BM25 `k=1.2`, `b=0.75`, one Qdrant shard.
- On six hand-written documents and three judged queries, the rank order matched after ties were broken by `doc_id`.
- Raw scores did not match. Qdrant / DuckDB was `ln(10)` on all 10 shared hits (min `2.30258484`, max `2.30258536`). A constant factor does not reorder unequal scores. It is the signature of the same BM25 with a different log base.
- `q_gamma` ties `d1` and `d5`. Qdrant's raw order is not stable enough to trust inside a tie. The bench sorts by `doc_id`.
- `q_absent` (`zzzz`) returns nothing on both sides. nDCG is undefined when nothing is relevant.
- nDCG SQL matches a hand example: ranking `d1 d3 d2 d4`, grades 3, 2, 1, score `0.9304509197357168`.

## What you must not say yet

- That Qdrant is faster. The report's 0.0036 s versus 0.0328 s is four queries on six documents, one of them in-process and one of them HTTP on localhost.
- That nDCG of 1.0 means the engines are equal in production. The grades were written so a human can see the right documents.
- That tokenization matches. It was not diffed. The fixture has no punctuation, no code identifiers, and no stopwords.
- That you should delete a sparse BM25 pipeline tomorrow. The old path is a later arm, with `avg_len` left at the default on purpose so the cost of a wrong average shows up.
- Anything about RRF `k`. Qdrant's default is 2. The paper used 60. Neither has been run.

## Outline, once FiQA exists

1. The table. DuckDB FTS, Qdrant text BM25, then dense plus text with RRF at `k=2`, DBSF, and a `k` sweep. Columns: nDCG@10, recall@10, bytes per point, index time. Two datasets if they disagree. Do not average them into one number.
2. The tokenizer trap. Same engines on their defaults (DuckDB Porter plus English stopwords, Qdrant text index with neither, sparse BM25 with English stemming) against the aligned profile. This is the chart that keeps the post honest.
3. The log-base note from the fixture, as a sidebar, so readers see why raw scores must not be mixed.
4. The tenant chart, only if `idf.corpus` changes nDCG for a small tenant by an amount you would ship a fix for. If it does not, say that.
5. The decision, with the row count where DuckDB FTS stopped meeting the latency budget on the machine in the report. Name the machine.
6. What 1.20 removed (a sparse inference pass, a hand-maintained `avg_len`) and what it did not (dense embeddings, fusion tuning, per-tenant statistics).

## Figures to build from the Parquet

- Rank table, already in `results/v1-report.md`. Keep it as the "reproducible core" figure, not the hero.
- Score scatter, Qdrant versus DuckDB, with the line `y = ln(10) * x`. Fixture only, one small chart.
- Later: nDCG by arm on FiQA, and nDCG by RRF `k`.

## Distribution

Stars Medium needs the post actually shared. Large needs this repo public with the script and the Parquet. Publish the repo first, the post second, and send the link through the Stars submission form with the engagement numbers filled in after, not before.
