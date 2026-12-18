# Reproduce the published numbers

This file is for a reader who arrived from a post and wants to check a claim
without reading the source first. The core benchmark is standalone: this repo,
DuckDB, and the Qdrant REST container. It has two core paths (verify a printed
table, rerun the FiQA benchmark) and one optional path (rerun the extension
transport comparison arm and extra probes separately).

Every number in `results/fiqa-report.md` is generated from
`results/fiqa/run.json` and the Parquet files beside it, apart from the
tokenizer sample and the Turbo per-row table. `scripts/verify_results.py`
asserts the printed values for arms, metrics, builds, the fusion sweep,
scaling, the PiPNN ratio, exact recall, tenants, score scale, extension
parity, overhead, batch and fusion, filtered arms, transport baselines,
concurrency, write-load and batch server-call evidence, so a covered table
that drifted from its data fails the check.

## 1. Verify the tables without rerunning anything (about 1 minute)

You need Python 3.12 and DuckDB. Qdrant does not need to be running.

```bash
python -m venv .venv
.venv/bin/pip install duckdb            # .venv\Scripts\ on Windows
.venv/bin/python scripts/verify_results.py
```

Expected output:

```text
OK arms=41 metrics=12828 scale_n=4759 tenants=6 extension=ok
```

The verifier never loads or looks for the extension binary, even when
`results/fiqa/run.json` records a path. It checks the recorded provenance
strings and the result artifacts only. This works from a fresh clone. It does
not need the corpus, the embeddings, Docker, or an extension checkout.

## 2. Rerun the standalone FiQA benchmark (about 14 minutes, first run longer)

Prerequisites: Docker, Python 3.12, and about 2 GB of disk for the corpus and
embeddings. None of the core commands require an extension repo, extension
binary, sibling path, or gRPC port. The published 2026-12-17 run took 804.2 s
after the corpus and embeddings were cached. The first run also downloads and
embeds FiQA.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
docker compose up -d            # Qdrant v1.20.4 on REST 6335, gRPC 6338
make test
make fiqa
make scaling
make tenants
make compare-up
make qdrant-probes
```

On Windows without `make`, run the same FiQA step directly:

```powershell
$env:PYTHONPATH="src"
.venv\Scripts\python.exe -m hybrid_lake.fiqa --qdrant http://127.0.0.1:6335
.venv\Scripts\python.exe scripts\verify_results.py
```

Run `make scaling`, `make tenants` and `make qdrant-probes` after `make fiqa`
to add those sections. Each section records the DuckDB and Qdrant versions, and
the report attaches it only when they match the main run; a stale sidecar from
another version is ignored.

Qdrant publishes 6335 for REST and 6338 for gRPC so it does not collide with a
Qdrant already on 6333/6334. The image is pinned to `qdrant/qdrant:v1.20.4`
(digest `sha256:82ffd84c4e2fff9634e7d2ef1e48c17f397585e0f96e6d90362b95c89d8e6439`,
commit `f3b7a4fba9f7876d436d11018c106e1f2f14e926`).

The report is written to `results/fiqa-report.md`, the aggregates to
`results/fiqa/*.parquet`, and the machine-readable copy to
`results/fiqa/run.json`.

Do not compare your run with the one in the report unless your host and
versions match. The report's own numbers are from a Windows 11 host with 12
CPUs, DuckDB 2.0.1 and Qdrant 1.20.4, and the report says so. Latency is
directional, not a service-level result. Qdrant 1.20.4 has PiPNN disabled by
default; the FiQA main run leaves the server default, while the PiPNN probe
uses a sidecar with `QDRANT__FEATURE_FLAGS__PIPNN_GRAPH_BUILDING=true`.

## 3. Optional: rerun the extension arm and extra probes

This section is separate from the standalone benchmark and is not needed for
the core results. It needs a user-supplied built `.duckdb_extension` whose
DuckDB target is `v2.0.1` and whose source supports Qdrant 1.20.4, plus a gRPC
endpoint. No sibling checkout is assumed; environment variables alone do not
opt a core run in, and only an explicit `--extension` argument or the optional
targets enable the arm.

The published 2026-12-17 extension arm used extension PR #4 commit `da7d88b`
(working tree clean) with `TARGET_DUCKDB_VERSION=v2.0.1`. The release binary
was built from that committed branch:

```bash
# in the extension repository at commit da7d88b
make configure
make release
```

Its footer records FIELD4 extension_version `da7d88b`, DuckDB `v2.0.1` and
`windows_amd64`. Recorded SHA-256:
`6932b5b04ea85a707f930ff4830839a73da13e9b9b22c137e65ea7686ece443f`.

In this repo, after Qdrant 1.20.4 is running and the main FiQA results exist:

```bash
QDRANT_EXTENSION=/path/to/qdrant.duckdb_extension \
QDRANT_GRPC_URL=http://127.0.0.1:6338 \
make extras-ext
```

Or call the CLI directly:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m hybrid_lake.extras \
  --qdrant http://127.0.0.1:6335 \
  --extension /path/to/qdrant.duckdb_extension \
  --ext-grpc-url http://127.0.0.1:6338
PYTHONPATH=src .venv/Scripts/python.exe scripts/verify_results.py
```

`make extras-ext` reuses the existing FiQA collections, cached embeddings and
rankings. It attaches the extension parity/overhead/batch/fusion arm, the
filtered dense+text hybrid arm, the Python native gRPC and REST baselines, the
batch comparison, the concurrency probe and the 10k-point write-load probe. It
does not rerun the original quality arms. `--extension-repo` is an optional
provenance flag; omit it unless you want the checkout HEAD recorded. `make
fiqa-ext` and `make ext-smoke` are the full and smoke 1000-doc variants; both
stop if `QDRANT_EXTENSION` is unset. The extension is loaded with
`allow_unsigned_extensions`.

A binary built for DuckDB 2.0.0 fails to load in 2.0.1 with:
`The file was built specifically for DuckDB version 'v2.0.0' and can only be
loaded with that version of DuckDB`.

## 4. Where each published claim lives

These tables cover the standalone core benchmark. Extension and extra rows are
optional and are checked when present.

| Claim | Table | Checked by |
| --- | --- | --- |
| Main quality table | `arms`, `metrics`, `builds` | recomputes every aggregate and compares to 1e-9 |
| RRF k sweep and selection | `fusion` | asserts every swept `k` and its nDCG appears in the report |
| Score scale | `score_scale` | recomputes the shared-hit ratio diagnostics |
| Scale probe | `scaling` | asserts the rows and printed p95 values match `scaling.json` |
| Tenants | `tenants` | asserts rows match `tenants.json` and the CI contains the mean |
| PiPNN ratio | `qdrant_probes.results.pipnn` | asserts the ratio string when the flag is on |
| Exact kNN recall | `exact_recall` | asserts the percentage strings appear in the report |
| Filtered hybrid arm | `filtered` and `qdrant_filtered_*` arms | asserts filtered counts, test/all qrel coverage, indexed collection points, arms, metrics and printed latencies |
| Extension parity | `extension.parity.*` | asserts IDs, score tolerance, nDCG equality, matching `hnsw_ef=128` and 12/476 default-ef differences |
| Extension overhead and native transport | `transport.single_query` | asserts sample counts, ordering, measurement label and printed values |
| Batch: one call, row equality, server evidence | `extension.batch`, `transport.batch` | asserts row counts, row equality, calls, printed totals and telemetry delta == 1 |
| Concurrency | `transport.concurrency` | asserts clients 1/4/16, request counts, zero errors, QPS, p50/p95/p99 ordering and printed values |
| Write load | `transport.write_load` | asserts phases, printed seconds and bytes, RSS baseline/deltas and shared-process caveat |
| Cross-engine fusion nDCG | `extension.fusion.test` | asserts the arm exists and nDCG matches to 1e-9 |

One limit is honest and documented: `calls` is a client-written value, so the
verifier also checks the server-side delta in Qdrant `/telemetry` request counts
(REST `/points/query/batch` or gRPC `/qdrant.Points/QueryBatch`) and asserts it
equals 1. The artifacts still cannot prove the server did not internally fan
out, only that exactly one request reached Qdrant.

## 5. What you cannot reproduce from this repo

- **Snapshot create/list/restore and recovery.** Skipped. The extension has
  no snapshot surface and the REST snapshot path is not benchmarked as a
  maintenance flow here; only collection-size snapshots are used for bytes.
- **Shared-filter batch probe.** Skipped because the 30k x 6-vector, 1000-hit
  release shape was too expensive for this laptop demo.
- **Python gRPC phase split.** The native gRPC baseline is end-to-end; bind,
  serialization, RPC and row materialization are not separated.
- **Throughput at larger scale.** Concurrency is a fixed mix on this host, not
  a service-level QPS guarantee. Cold storage, shard transfer and the codec
  microbenchmark need hardware this laptop does not have.
- **Cross-version or cross-machine comparison.** Compare only runs on the same
  host and versions. The 2026-12-17 refresh changed some Qdrant dense and
  latency numbers relative to the 2026-11-18 1.20.2 run; the report states the
  machine and versions for each run.
- **DuckDB CLI version.** The CLI was not on PATH on the published Windows
  host, so `run.json` records it as unavailable. The Python package is pinned.
