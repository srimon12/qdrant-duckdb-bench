# Hybrid on the Lake

DuckDB 2.0 holds the corpus, the qrels, and the metrics. Qdrant 1.20 ranks the same text with BM25 on a full-text index, with the older sparse BM25 path, with dense embeddings, and with RRF or DBSF fusion.

Two runs share one bench:

- `make bench` is the six-document fixture. It proves the pipeline and the SQL scorer. Its nDCG is not a leaderboard.
- `make fiqa` is BEIR FiQA-2018. It builds the citable table on a dev/test split, selects fusion on dev, and reports on test.

The fixture stays green when the FiQA code changes. The FiQA run is the one the blog quotes.

## What the repo proves

DuckDB 2.0 holds the FiQA-2018 corpus, its qrels and the ranking metrics in one file, while Qdrant 1.20.2 scores the same text from outside, so one SQL judge ranks both engines on one table. At aligned tokenizer defaults the keyword arms agree: 0 ID mismatches over the 476 held-out test queries, and nDCG@10 is 0.2406 for both. Fusion is a real gain but not a proven one: dense plus text RRF at `k=2` reaches 0.3733 against 0.3618 for dense alone, and the 95% bootstrap intervals overlap.

Every printed number that the verifier covers is asserted against the artifact that produced it: arms, metrics, builds, the fusion sweep, scaling, the PiPNN ratio, exact recall, extension parity, overhead, batch and fusion, tenants, and score scale. The tokenizer sample and the Turbo per-row table are not checked. A covered table that drifted from its data fails the check.

## Check it in one command

```bash
python -m venv .venv && .venv/bin/pip install duckdb && .venv/bin/python scripts/verify_results.py
```

Expected output:

```text
OK arms=38 metrics=11400 scale_n=4759 tenants=6 extension=ok
```

That needs no corpus, no embeddings, no Docker and no Qdrant. On Windows the same three steps use `.venv\Scripts\pip.exe` and `.venv\Scripts\python.exe`. `docs/reproduce.md` is the full path: the rerun, the extension arm, and the claim-to-file map.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
docker compose up -d
make test
make bench
make fiqa
make scaling
make tenants
make compare-up
make qdrant-probes
```

`make bench` and `make fiqa` expect Qdrant 1.20.x at `http://127.0.0.1:6335`. The compose file publishes that port so it does not collide with a Qdrant already on 6333, and publishes gRPC on 6338 because the demo Qdrant owns 6334.

The extension transport arms need a built `.duckdb_extension` and the gRPC port:

```bash
QDRANT_EXTENSION=../duckdb-qdrant-extension/build/debug/extension/qdrant/qdrant.duckdb_extension \
QDRANT_GRPC_URL=http://127.0.0.1:6338 \
make fiqa-ext
```

`make ext-smoke` runs the same path on `--max-docs 1000 --max-queries 50`. The extension binary must match the DuckDB version and is loaded with `allow_unsigned_extensions`.

`make fiqa` downloads FiQA-2018 on the first run, converts it to the three jsonl files, and embeds the corpus with a local FastEmbed model. The embeddings are cached under `data/fiqa/`; the first run pays the model download and the CPU embedding time.

A first run needs network and no GPU. The FiQA-2018 archive is 17.9 MB from the BEIR mirror and `data/download.py` checks its SHA-256 before extracting. The MiniLM model arrives through FastEmbed. On the 12-CPU host behind the published run, embedding the 57,638 documents took 2,091 s and the benchmark took 1,077 s once that cache existed. Budget an hour for the first `make fiqa` and about 2 GB for `data/fiqa/` plus the Qdrant volume. Values come from `results/fiqa/run.json` (`meta.dense.documents.seconds`, `timing.total_seconds`).

Read `results/v1-report.md` for the fixture and `results/fiqa-report.md` for FiQA. Rows live in Parquet next to each report. The row-count probe is `results/fiqa/scaling.md`. The tenant probe is `results/fiqa/tenants.md`. The blog draft is `blog/draft.md`.

`docs/reproduce.md` is the reader's path: verify the checked tables in a minute without rerunning, then rerun FiQA and the extension arm on Windows or POSIX. It also maps each published claim to the file that holds it.

## Layout

| Path | What it is |
| --- | --- |
| `data/download.py` | BEIR download, checksum, and conversion to the bench jsonl shape |
| `src/hybrid_lake/corpus.py` | Corpus loading and the deterministic dev/test split |
| `src/hybrid_lake/dense.py` | Local FastEmbed embeddings with a content-addressed cache |
| `src/hybrid_lake/duck_arm.py` | DuckDB FTS arm and the metric SQL |
| `src/hybrid_lake/qdrant_arm.py` | Qdrant 1.20 REST collection, ingest, and query shapes |
| `src/hybrid_lake/fiqa.py` | FiQA bench: arms, fusion tuning, Parquet, report |
| `src/hybrid_lake/token_diff.py` | DuckDB versus Qdrant tokenizer diff |
| `src/hybrid_lake/report.py` | Deterministic Markdown from `results/fiqa/run.json` |
| `src/hybrid_lake/scaling.py` | DuckDB versus Qdrant text latency at 10k, 25k, and 57k documents |
| `src/hybrid_lake/tenants.py` | Synthetic tenant split and `params.idf.corpus` measurement |
| `src/hybrid_lake/duckdb_vss.py` | DuckDB VSS dense and FTS + VSS hybrid arms |
| `src/hybrid_lake/qdrant_bench.py` | PiPNN, Turbo8/16, and shared-filter release probes |
| `src/hybrid_lake/ext_arm.py` | Extension transport: parity, cross-engine fusion, overhead, gaps |
| `src/hybrid_lake/exact.py` | Exact cosine top-k baseline for the dense arms |
| `sql/create_fts.sql` | DuckDB FTS, aligned: no stemmer, no stopwords |
| `sql/create_fts_default.sql` | DuckDB FTS defaults: Porter, English stopwords |
| `sql/metrics.sql` | nDCG, recall, and MRR per arm, split, and query |
| `docs/` | PRD, plan, roadmap, blog brief, research, decisions, handover |
| `data/fixture/` | Six-document fixture, queries, editorial grades |

## Versions pinned by the run

DuckDB Python 2.0.0, DuckDB CLI v2.0.0 (Cyanoptera) `d54cbbe3df`, Qdrant image `qdrant/qdrant:v1.20.2` (commit `23065a0bf6857c3e5da45f6c8939cc746cc0580e`), FastEmbed 0.9.0, `sentence-transformers/all-MiniLM-L6-v2`. The 1.20.0 sidecar uses commit `222b2e44ab1c3f17e8246396ead6558e45041df7` only for version deltas; the released-build probes stay pinned to 1.20.1 and 1.20.0.

## What not to claim

The fixture nDCG is not evidence. The FiQA latency is one laptop, one shard, one run, localhost HTTP. The Qdrant `word` tokenizer is approximated in Python for the token diff. The tenant experiment is synthetic. The PiPNN probe uses synthetic vectors and measures the graph build, not FiQA quality. The Turbo probe measures the full synchronous upsert path, not the codec; it neither confirms nor refutes the 2x codec claim. The shared-filter batch probe was skipped because the release shape was too expensive for a laptop demo. The extension transport does not change quality: parity is a correctness check, not a new ranker. The cross-engine fusion is one DuckDB FTS leg plus one Qdrant text leg, not Qdrant server-side RRF or DBSF. Extension batch is one `query_batch` call with a per-query limit of 128 or less. The pgvector chapter is not in this repo yet.
