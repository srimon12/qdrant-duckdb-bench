# Hybrid on the Lake

DuckDB 2.0 holds the corpus and the grades. Qdrant 1.20 ranks text with BM25 on a full-text index. v1 runs both on a six-document fixture, checks nDCG in SQL and in Python, and writes a report.

This is the pipeline proof. It is not a leaderboard. The blog outline is in `docs/blog-brief.md`. Do not quote the fixture nDCG as a reason to pick an engine.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
docker compose up -d
make test
make bench
```

`make bench` expects Qdrant 1.20.x at `http://127.0.0.1:6335`. The compose file publishes that port so it does not collide with a Qdrant already on 6333.

Read `results/v1-report.md` after the bench. Rows live in `results/rankings.parquet` and `results/ndcg.parquet`.

## Layout

| Path | What it is |
| --- | --- |
| `docs/prd.md` | What v1 is, and what it refuses to be |
| `docs/plan.md` | How the code is cut, and how to add an arm |
| `docs/handover.md` | What ran on 2026-10-22, and where to start tomorrow |
| `docs/roadmap.md` | The path from this fixture to a Stars-sized study |
| `docs/blog-brief.md` | What the post can claim, and the outline |
| `docs/research.md` | The research note this repo was cut from |
| `docs/sources.md` | The docs and skills the code follows |
| `docs/decisions.md` | Choices already made |
| `sql/` | The FTS build and the nDCG query the bench executes |
| `data/fixture/` | Corpus, queries, editorial grades |
| `src/hybrid_lake/` | Bench |

## Versions pinned by the run

DuckDB Python 2.0.0, DuckDB CLI v2.0.0 (Cyanoptera) `d54cbbe3df`, Qdrant image `qdrant/qdrant:v1.20.0` (commit `222b2e44ab1c3f17e8246396ead6558e45041df7`).
