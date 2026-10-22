# Handover

Date: 2026-10-22. Machine: this Mac, arm64, Docker via OrbStack. The folder is outside the duckdb-2-skills repo:

`/Users/user/Desktop/Srimon/hybrid-on-the-lake`

## What v1 is

A bench. DuckDB 2.0 FTS and Qdrant 1.20 text BM25, same fixture, same `k` and `b`, nDCG checked two ways, results on disk. The research note that chose this over a feature tour is `docs/research.md`. The contract is `docs/prd.md`.

## What was run

OrbStack was not running at the start of the session. `orbctl start` brought Docker up. The image `qdrant/qdrant:v1.20.0` was pulled. Compose now owns the container `hybrid-lake-qdrant` on port 6335. It was left running.

```bash
cd /Users/user/Desktop/Srimon/hybrid-on-the-lake
make test    # 6 tests, ok
make bench   # wrote results/v1-report.md
```

Python `duckdb` 2.0.0 is installed in `.venv` (the wheel is `cp312-abi3`, and it imported on Python 3.14.3). CLI is `v2.0.0 (Cyanoptera) d54cbbe3df`. Qdrant `GET /` returned `1.20.0`, commit `222b2e44ab1c3f17e8246396ead6558e45041df7`.

## What the fixture did

| Query | Both arms, after doc_id tie break | nDCG |
| --- | --- | --- |
| q_alpha_beta | d2 d1 d5 d3 d6 | 1.000 / 1.000 |
| q_gamma | d6 d1 d5 | 1.000 / 1.000 |
| q_delta | d4 d5 | 1.000 / 1.000 |
| q_absent | no hits | n/a |

`d4` never appears for `alpha beta`. That is the FTS regression test.

Qdrant score / DuckDB score on the 10 shared hits: min `2.302584841940731`, max `2.302585356504287`, mean `2.3025850668585757`. `ln(10)` is `2.302585092994046`. Treat that as a log-base difference, not as two unrelated rankers. It will not hold once the text gets punctuation or the IDF formula diverges.

`q_gamma` ties `d1` and `d5` on both engines (DuckDB `0.278263`, Qdrant `0.640724`). One raw Qdrant response ordered `d5` before `d1` and dropped that query's nDCG to `0.9725`, because the grades are 2 and 1. `assign_ranks` now sorts ties by `doc_id`. The tie is still listed in the report.

Wall time on the last run, whole query set: DuckDB FTS `0.0328 s`, Qdrant text `0.0036 s`. Not a latency result.

Hand nDCG, SQL and Python: `0.9304509197357168`.

## Where to start tomorrow

1. Read `results/v1-report.md` so the numbers above are the file, not this page.
2. v1.1 in `docs/roadmap.md`. BEIR FiQA into the same jsonl shape. Keep the fixture as `make bench`. Add `--corpus fiqa` only when the smoke test still passes.
3. Before trusting a FiQA gap, diff tokens. The profile turns stemming off. It does not prove the token streams match. `sql/create_fts.sql` still has DuckDB's `ignore` regex.
4. Do not search the dummy vector `[1, 0, 0, 0]`. When the dense arm arrives, give it its own named vector and turn HNSW back on after the text index exists.
5. Fusion order is fixed by the skill: legs alone, RRF `k=2`, DBSF, then sweep `k`, then weights. It is written in `docs/roadmap.md` and `docs/sources.md` so it does not get reinvented.
6. The blog brief says what is already safe to write and what is not. The post waits on FiQA.

## Files you will touch first

- `src/hybrid_lake/bench.py` to accept a second corpus directory.
- `src/hybrid_lake/qdrant_arm.py` if a FiQA upsert needs batches. v1 sends every point in one request. Six points fit. Fifty thousand will not.
- `src/hybrid_lake/profile.py` if a knob changes. Do not hardcode `k` at a call site.

## Known sharp edges

- `qdrant_arm.recreate` deletes `hybrid_lake_v1` on that server. It will not touch other collections. It will destroy that collection's points.
- A Qdrant that is not 1.20.x fails the run. That is intentional.
- `.venv` is local and gitignored. `results/*.duckdb` is gitignored. The Parquet and `v1-report.md` are not, so a checkout can show the last run without Docker. Regenerate them before you quote a fresh machine.
- Compose uses a named volume `qdrant_storage`. `make down` keeps it. Removing the volume deletes the collection data, which the bench rebuilds anyway.
- No git commit was made. The folder is not inside duckdb-2-skills, so that repo stays clean.

## Product, not a pile of posts

The value at the end is one results file that can grow arms: text BM25, sparse BM25, dense, RRF, DBSF, tenant statistics, pgvector, a catalog formula, TurboQuant under write load. v1 is the file format and the two arms that had to exist first, because 1.20's headline feature had no community measurement on the day it shipped. Everything else in the roadmap hangs off `rankings` and `qrels`.
