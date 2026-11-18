> **SUPERSEDED 2026-11-19.** This handover describes the 2026-11-17 macOS arm64
> run. The current numbers are the 2026-11-19 full FiQA run on Windows / 12 CPUs
> / Qdrant 1.20.2 in `results/fiqa-report.md`. Do not quote this page.

# Handover

Date: 2026-11-17. Machine: this Mac, arm64, Docker via OrbStack. The folder is outside the duckdb-2-skills repo:

`/Users/user/Desktop/Srimon/hybrid-on-the-lake`

## What ran

```bash
make test
make bench
make fiqa
make scaling
make tenants
make compare-up
make qdrant-probes
```

The main FiQA table now uses Qdrant `v1.20.1`, one segment for the dense and hybrid collections, and `wait_indexed` so the HNSW graph is complete before the search. `duckdb_vss` and `duckdb_hybrid_rrf` are in the same table. The report loads `scaling.json`, `tenants.json`, and `qdrant-1.20.1.json` at the end of `fiqa.py`, so one run owns the whole report.

PiPNN reproduced. On 100,000 x 768, three runs per method, the median graph build was 4.52 s with PiPNN and 57.24 s with HNSW on the same 1.20.1 image, 12.68x. The method is in the DEBUG log and the telemetry flag. The probe is synthetic and build-only.

Turbo8/16 measure the full synchronous REST upload path, not the codec. The vectors are precomputed; the per-vector cost includes Python `.tolist()`, JSON serialization, HTTP, JSON parse, WAL, and segment work. The codec is a small fraction. The upload probe neither confirms nor refutes the 2x codec claim; a codec-level benchmark was not run. The top-10 overlap against float32 is 100% for turbo16 and 98% for turbo8.

The shared-filter probe was stopped. The 30k x 6-vector, 1000-result shape parses 6,000 hits per batch and is too expensive for this laptop demo. No shared-filter claim. Cold storage and shard transfer are skipped with reasons in `results/fiqa/qdrant-1.20.1.md`.

`make test` ran 27 unit tests. `make bench` wrote the fixture report. `make fiqa` wrote the FiQA report and Parquet. `make scaling` wrote `results/fiqa/scaling.md`. `make tenants` wrote `results/fiqa/tenants.md`. `make qdrant-probes` wrote `results/fiqa/qdrant-1.20.1.md`.

Versions: DuckDB Python 2.0.0, DuckDB CLI v2.0.0 (Cyanoptera) `d54cbbe3df`, Qdrant `qdrant/qdrant:v1.20.1` commit `95d89e51427f4217bf7b496e039ef0a069ebe342`, FastEmbed 0.9.0, `sentence-transformers/all-MiniLM-L6-v2` (384d). The 1.20.0 sidecar is commit `222b2e44ab1c3f17e8246396ead6558e45041df7`.

## The FiQA result

57,638 documents, 648 judged queries, 172 dev, 476 test.

| Arm | nDCG@10 | p95 | Build | Bytes/point |
| --- | --- | --- | --- | --- |
| DuckDB FTS aligned | 0.2406 | 43.0 ms | 1.5 s | 1.8 KB |
| DuckDB FTS defaults | 0.2477 | 17.2 ms | 3.1 s | 1.6 KB |
| DuckDB VSS HNSW | 0.3617 | 6.3 ms | 33.6 s | 4.0 KB |
| DuckDB FTS + VSS RRF | 0.3726 | 53.5 ms | 33.6 s | 4.0 KB |
| Qdrant text BM25 | 0.2406 | 1.7 ms | 3.5 s | 2.4 KB |
| Qdrant sparse, `avg_len=256` | 0.2513 | 1.1 ms | 4.6 s | 2.0 KB |
| Qdrant sparse, measured `avg_len` | 0.2528 | 1.1 ms | 4.7 s | 2.0 KB |
| Qdrant sparse aligned | 0.2407 | 1.3 ms | 4.6 s | 3.1 KB |
| Qdrant dense MiniLM | 0.3639 | 2.7 ms | 16.7 s | 3.3 KB |
| Dense + text RRF `k=2` | 0.3733 | 5.0 ms | 32.3 s | 4.4 KB |
| Dense + text DBSF | 0.3806 | 5.3 ms | 32.3 s | 4.4 KB |
| Selected RRF `k=5`, 2:1 | 0.3788 | 5.0 ms | 32.3 s | 4.4 KB |

The aligned DuckDB and Qdrant text arms are the same ranker. The score ratio on 4,759 shared hits is `ln(10)`, median 2.3026, standard deviation 0.0005. The 50-document token diff is an exact match for the aligned profile.

The selected fusion beats dense by `+0.0149` nDCG, 95% CI `[-0.0030, +0.0331]`, with 112 wins, 135 losses, and 229 ties. The interval crosses zero. DBSF scored 0.3806 on test, 0.0018 above the selected RRF, but it scored lower on dev. Quote the dev-selected config, not the test-best config.

The whole DuckDB stack is within noise of the Qdrant stack. DuckDB VSS 0.3617 against Qdrant dense 0.3639. DuckDB FTS + VSS RRF 0.3726 against selected Qdrant 0.3788. The paired difference is `-0.0062`, 95% CI `[-0.0153, +0.0033]`, 72 wins, 120 losses, 284 ties. Quality is tied. The operational difference is p95 53.5 ms against 5.0 ms, and DuckDB VSS is experimental and in RAM.

The scale probe: DuckDB p95 16.1 ms at 10k, 25.7 ms at 25k, 44.0 ms at 57,638. Qdrant p95 1.2, 1.5, 2.1 ms. DuckDB builds 0.3, 0.8, 1.5 s. Qdrant builds 0.6, 1.4, 3.5 s. DuckDB has not crossed 50 ms at this corpus size on this machine.

## The tenant result

Synthetic keyword tenants on FiQA: mortgage, tax, retirement, investing, credit, general. 1,547 to 31,360 documents. The retrieval filter is the tenant in both arms; the only change is `params.idf.corpus`.

| Tenant | Docs | Queries | nDCG global | nDCG tenant | Delta | 95% CI |
| --- | --- | --- | --- | --- | --- | --- |
| retirement | 1,547 | 56 | 0.3680 | 0.3780 | +0.0100 | [-0.0212, +0.0370] |
| mortgage | 2,744 | 92 | 0.2821 | 0.2639 | -0.0183 | [-0.0394, +0.0059] |
| credit | 3,783 | 79 | 0.2401 | 0.2440 | +0.0039 | [-0.0108, +0.0210] |
| tax | 7,869 | 202 | 0.3149 | 0.3281 | +0.0131 | [-0.0020, +0.0282] |
| investing | 10,335 | 326 | 0.2875 | 0.2792 | -0.0082 | [-0.0185, +0.0011] |
| general | 31,360 | 244 | 0.2475 | 0.2523 | +0.0048 | [-0.0057, +0.0155] |

Every interval crosses zero. The largest absolute change is mortgage at -0.0183. The smallest tenant gains +0.0100. The direction flips by tenant. The mechanism is real; this split cannot separate the two settings. The assignment is synthetic, so do not call it a customer workload.

## Where to start next

1. Publish the post. The draft is `blog/draft.md`. It quotes the FiQA table, the scale probe, the tenant probe, and the Qdrant 1.20.1 probes. If a number changes, rerun the affected command and `python -m hybrid_lake.report results/fiqa/run.json`.
2. Optional: a second labeled corpus. `data/download.py` knows SciFact. `fiqa.py` writes to `results/fiqa/` and uses the FiQA collection names, so a second corpus needs its own output directory and collection prefix before its numbers can sit beside FiQA.
3. Optional: pgvector via DuckDB `CONNECT`, then TurboQuant under write load. Both are in `docs/roadmap.md`.

## Files you will touch first

- `src/hybrid_lake/fiqa.py` to add an arm or a corpus.
- `src/hybrid_lake/qdrant_arm.py` for a new Qdrant query shape.
- `src/hybrid_lake/report.py` for a new table. Keep the report generated from `results/fiqa/run.json`.
- `src/hybrid_lake/scaling.py` for a new row-count probe.
- `src/hybrid_lake/duckdb_vss.py` for the DuckDB HNSW and hybrid SQL arms.
- `src/hybrid_lake/qdrant_bench.py` for a release probe. Keep the baseline and the publication shape.
- `sql/metrics.sql` if a metric changes. The Python cross-check in `fiqa.py` must move with it.
- `src/hybrid_lake/profile.py` for a knob. Do not bury `k`, `b`, or the model name at a call site.

## Known sharp edges

- `make fiqa` recreates the `hybrid_lake_fiqa_text`, `hybrid_lake_fiqa_sparse_*`, `hybrid_lake_fiqa_dense`, and `hybrid_lake_fiqa_hybrid` collections. It deletes only those names. It does not touch `hybrid_lake_v1` or the Qdrant on 6333.
- `make tenants` recreates `hybrid_lake_fiqa_tenants` with 57,638 text points and a `tenant` keyword index. It does not touch the other FiQA collections.
- `make qdrant-probes` needs three servers: 6335 (1.20.1, PiPNN on), 6336 (1.20.0 sidecar), and 6337 (1.20.1, PiPNN off). `make compare-up` starts the sidecars. The 6337 container is ephemeral and runs with DEBUG logging. The PiPNN probe deletes its collections after each run.
- The dense and hybrid collections use `default_segment_number: 1` and `indexing_threshold: 100`. Do not set the threshold to 0; Qdrant treats that as no indexing, and `wait_indexed` will hang.
- Qdrant bytes per point in the report are snapshot sizes. A raw `du` during a build includes preallocated segment space and is not citable.
- The 1.20.1 dense and hybrid builds use PiPNN by default because the collections are one segment over 30,000 points. The build log names the method at DEBUG.
- The scaling probe reuses the 57k `hybrid_lake_fiqa_text` collection and the 57k aligned DuckDB file. It creates `hybrid_lake_fiqa_scale_10000` and `hybrid_lake_fiqa_scale_25000`. Those are left for inspection.
- The embedding cache is `data/fiqa/dense_docs.npy` and `dense_queries.npy`. The full doc embed took about 21 minutes on this machine. Do not delete the cache casually.
- The first `make fiqa` on a fresh machine downloads the model and embeds the corpus. It is the long step, not the indexing.
- The Qdrant version gate requires 1.20.x. The fixture and FiQA runs fail on another version by design.
- `results/fiqa/*.duckdb` and `results/fiqa/scale/` are gitignored. The Parquet, JSON, Markdown, and `scaling.json` are committed.
- The token diff approximates Qdrant's `word` tokenizer in Python. Qdrant does not expose its index terms. The aligned exact match is evidence, not a proof for every language.
- The dense model is MiniLM, not a larger BGE. A stronger model will move the dense and fusion rows. Name the model in any new row.
- The report's latency is localhost, one request at a time, one shard. It is not a service-level result.

## Product, not a pile of posts

The value is one results file that can grow arms. `rankings.parquet` and `metrics.parquet` already carry the arm, split, query, document, rank, score, latency, nDCG, recall, and MRR. The next arm (pgvector, a catalog formula, TurboQuant) adds rows to the same tables and a row to the report. Do not start a second demo repo.
