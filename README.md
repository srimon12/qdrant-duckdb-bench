# Hybrid on the Lake

DuckDB 2.0 holds the corpus, the qrels, and the metrics. Qdrant 1.20 ranks the same text with BM25 on a full-text index, with the older sparse BM25 path, with dense embeddings, and with RRF or DBSF fusion.

Two runs share one bench:

- `make bench` is the six-document fixture. It proves the pipeline and the SQL scorer. Its nDCG is not a leaderboard.
- `make fiqa` is BEIR FiQA-2018. It builds the citable table on a dev/test split, selects fusion on dev, and reports on test.

The fixture stays green when the FiQA code changes. The FiQA run is the one the blog quotes.

The core benchmark is standalone: this repo, `requirements.txt`, DuckDB, and the Qdrant REST container. `make test`, `bench`, `fiqa`, `fiqa-smoke`, `scaling`, `tenants`, `qdrant-probes`, and `verify` never look for an extension repo, a `.duckdb_extension`, a sibling checkout, or a gRPC port. Setting `QDRANT_EXTENSION`, `QDRANT_EXTENSION_REPO`, or `QDRANT_GRPC_URL` in the environment does not opt a run into the extension arm; only an explicit `--extension` argument or the optional `fiqa-ext`, `ext-smoke` or `extras-ext` targets do.

## What the repo proves

DuckDB 2.0.1 holds the FiQA-2018 corpus, its qrels and the ranking metrics in one file, while Qdrant 1.20.4 scores the same text from outside, so one SQL judge ranks both engines on one table. At aligned tokenizer defaults the keyword arms agree: 0 ID mismatches over the 476 held-out test queries, and nDCG@10 is 0.2406 for both. Fusion is a real gain but not a proven one: dense plus text RRF at `k=2` reaches 0.3733 against 0.3670 for dense alone, and the selected fusion scores 0.3790 with a paired gain of `+0.0120`, 95% CI `[-0.0049, +0.0291]`, which crosses zero.

The optional extension transport arm is measured with the committed release binary built from extension PR #4 commit `da7d88b` for DuckDB 2.0.1 and Qdrant 1.20.4. Text and dense parity are exact (476/476 IDs; maximum relative score delta 5.84e-08 text and 2.98e-08 dense at matching `hnsw_ef=128`). The report also includes Python native gRPC and REST baselines, batch with server-side request-count evidence, a fixed-mix concurrency probe, 10k-point write-load maintenance, and a filtered dense+text hybrid arm on the same judge.

Every printed number that the verifier covers is asserted against the artifact that produced it: arms, metrics, builds, the fusion sweep, scaling, the PiPNN ratio, exact recall, tenants, score scale, extension parity, overhead, batch and fusion, filtered arms, transport baselines, concurrency, write-load and batch server-call evidence. The verifier never loads an extension binary; it checks recorded provenance strings and artifacts. The tokenizer sample and the Turbo per-row table are not checked. A covered table that drifted from its data fails the check.

## Check it in one command

```bash
python -m venv .venv && .venv/bin/pip install duckdb && .venv/bin/python scripts/verify_results.py
```

Expected output:

```text
OK arms=41 metrics=12828 scale_n=4759 tenants=6 extension=ok
```

That needs no corpus, no embeddings, no Docker and no Qdrant. On Windows the same three steps use `.venv\Scripts\pip.exe` and `.venv\Scripts\python.exe`. `docs/reproduce.md` is the full path: the rerun, the optional extension arm, and the claim-to-file map.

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

`make bench` and `make fiqa` expect Qdrant 1.20.4 at `http://127.0.0.1:6335`. The compose file publishes that port so it does not collide with a Qdrant already on 6333, and publishes gRPC on 6338 because the demo Qdrant owns 6334. `make scaling`, `make tenants` and `make qdrant-probes` add their sections to `results/fiqa/run.json` and regenerate the report; a section is attached only when its recorded DuckDB and Qdrant versions match the main run.

`make compare-up` starts three sidecars for the probes: Qdrant 1.20.0 on 6336 for the Turbo version delta, Qdrant 1.20.4 with the PiPNN feature flag on at 6339, and Qdrant 1.20.4 with the flag off at 6337. PiPNN is disabled by default since Qdrant 1.20.2, so the on-sidecar sets `QDRANT__FEATURE_FLAGS__PIPNN_GRAPH_BUILDING=true` explicitly. `make qdrant-probes` runs the PiPNN and Turbo probes; the shared-filter probe stays skipped because its release shape is too expensive for a laptop demo.

## Standalone core and optional extension arm

The core commands above are standalone and do not use the extension. The optional extension transport comparison arm is enabled only by an explicit path and endpoint. The 2026-12-17 report includes it from the committed release binary `da7d88b` (SHA-256 `6932b5b04ea85a707f930ff4830839a73da13e9b9b22c137e65ea7686ece443f`):

```bash
QDRANT_EXTENSION=/path/to/qdrant.duckdb_extension \
QDRANT_GRPC_URL=http://127.0.0.1:6338 \
make extras-ext
```

`make fiqa-ext` runs the full FiQA benchmark with the extension arm; `make ext-smoke` runs `--max-docs 1000 --max-queries 50`. Those targets stop with an error when `QDRANT_EXTENSION` is unset. `make extras-ext` reuses the existing FiQA collections, cached embeddings and rankings and attaches the extension parity/overhead/batch/fusion arm plus the filtered hybrid, native transport baselines, concurrency and write-load probes without rerunning the core quality arms. There is no sibling-repo default and no extension path is assumed. The extension binary must match the exact DuckDB version and is loaded with `allow_unsigned_extensions`.

`make fiqa` downloads FiQA-2018 on the first run, converts it to the three jsonl files, and embeds the corpus with a local FastEmbed model. The embeddings are cached under `data/fiqa/`; the first run pays the model download and the CPU embedding time.

A first run needs network and no GPU. The FiQA-2018 archive is 17.9 MB from the BEIR mirror and `data/download.py` checks its SHA-256 before extracting. The MiniLM model arrives through FastEmbed. On the 12-CPU host behind the published run, embedding the 57,638 documents took 2,091 s when the cache was first built, and the 2026-12-17 benchmark took 804.2 s once that cache existed. Budget an hour for the first `make fiqa` and about 2 GB for `data/fiqa/` plus the Qdrant volume. Values come from `results/fiqa/run.json` (`meta.dense.documents.seconds`, `timing.total_seconds`).

Read `results/v1-report.md` for the fixture and `results/fiqa-report.md` for FiQA. Rows live in Parquet next to each report. The row-count probe is `results/fiqa/scaling.md`. The tenant probe is `results/fiqa/tenants.md`. The Qdrant release probes are `results/fiqa/qdrant-1.20.4.md`. The blog draft is `blog/draft.md`.

`docs/reproduce.md` is the reader's path: verify the checked tables in a minute without rerunning, then rerun the standalone FiQA benchmark; the optional extension arm is documented separately and is not needed for core results. `docs/audit.md` lists the audit findings and the remaining measurement gaps.

## Layout

| Path | What it is |
| --- | --- |
| `data/download.py` | BEIR download, checksum, and conversion to the bench jsonl shape |
| `src/hybrid_lake/corpus.py` | Corpus loading and the deterministic dev/test split |
| `src/hybrid_lake/dense.py` | Local FastEmbed embeddings with a content-addressed cache |
| `src/hybrid_lake/duck_arm.py` | DuckDB FTS arm and the metric SQL |
| `src/hybrid_lake/qdrant_arm.py` | Qdrant 1.20 REST collection, ingest, and query shapes |
| `src/hybrid_lake/fiqa.py` | Standalone FiQA bench: arms, fusion tuning, Parquet, report; lazy optional extension arm |
| `src/hybrid_lake/token_diff.py` | DuckDB versus Qdrant tokenizer diff |
| `src/hybrid_lake/report.py` | Deterministic Markdown from `results/fiqa/run.json` |
| `src/hybrid_lake/scaling.py` | DuckDB versus Qdrant text latency at 10k, 25k, and 57k documents |
| `src/hybrid_lake/tenants.py` | Synthetic tenant split and `params.idf.corpus` measurement |
| `src/hybrid_lake/duckdb_vss.py` | DuckDB VSS dense and FTS + VSS hybrid arms |
| `src/hybrid_lake/qdrant_bench.py` | PiPNN, Turbo8/16, and shared-filter release probes |
| `src/hybrid_lake/ext_arm.py` | Optional extension transport arm, lazy-imported only for explicit `--extension` runs |
| `src/hybrid_lake/native.py` | Python native gRPC/REST baselines, batch, concurrency and write load |
| `src/hybrid_lake/filtered.py` | Filtered dense+text hybrid arm on FiQA |
| `src/hybrid_lake/extras.py` | Attach optional extension/filtered/transport probes to existing results |
| `src/hybrid_lake/exact.py` | Exact cosine top-k baseline for the dense arms |
| `sql/create_fts.sql` | DuckDB FTS, aligned: no stemmer, no stopwords |
| `sql/create_fts_default.sql` | DuckDB FTS defaults: Porter, English stopwords |
| `sql/metrics.sql` | nDCG, recall, and MRR per arm, split, and query |
| `docs/` | PRD, plan, roadmap, blog brief, research, decisions, handover, reproduce, audit |
| `data/fixture/` | Six-document fixture, queries, editorial grades |

## Versions pinned by the run

DuckDB Python 2.0.1 (CLI not on PATH on the published Windows host), Qdrant image `qdrant/qdrant:v1.20.4` (digest `sha256:82ffd84c4e2fff9634e7d2ef1e48c17f397585e0f96e6d90362b95c89d8e6439`, commit `f3b7a4fba9f7876d436d11018c106e1f2f14e926`), FastEmbed 0.9.0, `qdrant-client==1.20.1` (native gRPC/REST baselines), `sentence-transformers/all-MiniLM-L6-v2`. The optional extension binary is release build `da7d88b` (SHA-256 `6932b5b04ea85a707f930ff4830839a73da13e9b9b22c137e65ea7686ece443f`). The 1.20.0 sidecar uses commit `222b2e44ab1c3f17e8246396ead6558e45041df7` only for Turbo version deltas. The PiPNN and no-PiPNN probe sidecars use the same 1.20.4 image with the feature flag set on or off.

## What not to claim

The fixture nDCG is not evidence. The FiQA latency is one laptop, one shard, one run, localhost HTTP. The Qdrant `word` tokenizer is approximated in Python for the token diff. The tenant experiment is synthetic. The filtered arm uses a deterministic keyword taxonomy filter (`category=general`), so filtered-out positives count as misses; it is not a customer workload. The PiPNN probe uses synthetic vectors and measures the graph build, not FiQA quality; on 1.20.4 it requires the feature flag to be enabled explicitly. The Turbo probe measures the full synchronous upsert path, not the codec; it neither confirms nor refutes the 2x codec claim. The shared-filter batch probe was skipped because the release shape was too expensive for a laptop demo. Snapshot create/list/restore and restore recovery remain skipped; the extension has no snapshot surface and the repo does not benchmark those flows. The extension transport does not change quality: parity is a correctness check, not a new ranker. The cross-engine fusion is one DuckDB FTS leg plus one Qdrant text leg, not Qdrant server-side RRF or DBSF. Extension batch is one `query_batch` call with a per-query limit of 128 or less. Transport latency rows are end-to-end, not phase-split, and batch is one RPC per mode, not a throughput result. Concurrency is a fixed mix with 30 requests per client on this host. The write-load probe is a synthetic 10k-point maintenance run; its memory numbers are shared-process Qdrant RSS deltas against a baseline with all FiQA collections loaded, not isolated write-load memory. The pgvector chapter is not in this repo yet.
