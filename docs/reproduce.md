# Reproduce the published numbers

This file is for a reader who arrived from a post and wants to check a claim
without reading the source first. It has three paths: verify a printed table,
rerun the FiQA benchmark, rerun the extension transport arm.

Every number in `results/fiqa-report.md` is generated from
`results/fiqa/run.json` and the Parquet files beside it, apart from the
tokenizer sample and the Turbo per-row table. `scripts/verify_results.py`
asserts the printed values for arms, metrics, builds, the fusion sweep,
scaling, the PiPNN ratio, exact recall, tenants, score scale, and extension
parity, overhead, batch and fusion when the extension arm is present, so a
covered table that drifted from its data fails the check.

## 1. Verify the tables without rerunning anything (about 1 minute)

You need Python 3.12 and DuckDB. Qdrant does not need to be running.

```bash
python -m venv .venv
.venv/bin/pip install duckdb            # .venv\Scripts\ on Windows
.venv/bin/python scripts/verify_results.py
```

Expected output:

```text
OK arms=35 metrics=9972 scale_n=4759 tenants=6 extension=skipped
```

The published run skipped the extension transport arm because it had no
binary built for DuckDB 2.0.1. If `run.json` records extension status `ok`, the
verifier also checks parity tolerances, overhead spread, batch row counts and
fusion. It reads the binary's `extension_version` only when the recorded
`qdrant.duckdb_extension` exists and loads in the current DuckDB; otherwise it
skips that single binary check with a note.

This works from a fresh clone. It does not need the corpus, the embeddings, or
Docker.

## 2. Rerun the FiQA benchmark (about 14 minutes, first run longer)

Prerequisites: Docker, Python 3.12, and about 2 GB of disk for the corpus and
embeddings. The published 2026-12-17 run took 804.2 s after the corpus and
embeddings were cached. The first run also downloads and embeds FiQA.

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

## 3. Rerun the extension transport arm

The published 2026-12-17 run skipped this arm. It needs a built
`.duckdb_extension` from
[`duckdb-qdrant-extension`](https://github.com/srimon12/duckdb-qdrant-extension)
whose DuckDB target is `v2.0.1` (`TARGET_DUCKDB_VERSION=v2.0.1` in the build)
and whose source supports Qdrant 1.20.4, plus a gRPC endpoint. A binary built
for DuckDB 2.0.0 fails to load in 2.0.1 with:
`The file was built specifically for DuckDB version 'v2.0.0' and can only be
loaded with that version of DuckDB`. The historical 2026-11-19 extension rows
used DuckDB 2.0.0, Qdrant 1.20.2 and binary build `ae173be`; they are not part
of the current report.

```bash
# in the extension repo, after its DuckDB 2.0.1 update is available
make configure
make debug
```

Then, in this repo, after the updated binary or signed repository artifact is
available:

```bash
docker compose up -d
PYTHONPATH=src .venv/Scripts/python.exe -m hybrid_lake.fiqa \
  --qdrant http://127.0.0.1:6335 \
  --extension ../duckdb-qdrant-extension/build/debug/extension/qdrant/qdrant.duckdb_extension \
  --ext-grpc-url http://127.0.0.1:6338 \
  --extension-repo ../duckdb-qdrant-extension
PYTHONPATH=src .venv/Scripts/python.exe scripts/verify_results.py
```

`make fiqa-ext` and `make ext-smoke` do the same thing. `ext-smoke` runs
`--max-docs 1000 --max-queries 50` and is the fast check that the binary loads.

The extension is loaded with `allow_unsigned_extensions`. A version mismatch
between the binary and DuckDB is the most common failure; `make debug` against
DuckDB 2.0.1 or install the signed repository artifact for `v2.0.1`.

## 4. Where each published claim lives

| Claim | Table | Checked by |
| --- | --- | --- |
| Main quality table | `arms`, `metrics`, `builds` | recomputes every aggregate and compares to 1e-9 |
| RRF k sweep and selection | `fusion` | asserts every swept `k` and its nDCG appears in the report |
| Score scale | `score_scale` | recomputes the shared-hit ratio diagnostics |
| Scale probe | `scaling` | asserts the rows and printed p95 values match `scaling.json` |
| Tenants | `tenants` | asserts rows match `tenants.json` and the CI contains the mean |
| PiPNN ratio | `qdrant_probes.results.pipnn` | asserts the ratio string when the flag is on |
| Exact kNN recall | `exact_recall` | asserts the percentage strings appear in the report |
| Extension parity, 476/476 IDs | `extension.parity.*` | `_verify_extension` asserts IDs, score tolerance and nDCG equality |
| Overhead p50/p95/min/max | `extension.overhead.single_query` | asserts sample counts, ordering and printed values |
| Batch: one call, row equality | `extension.batch` | asserts row counts, row equality, calls and printed totals |
| Cross-engine fusion nDCG | `extension.fusion.test` | asserts the arm exists and nDCG matches to 1e-9 |

The extension claims apply only when `extension.status` is `ok`. The current
report has `status: skipped`, so those rows are absent rather than stale.

One limit is honest and documented: `batch.calls` is a value the client writes.
The verifier can check the row count, the totals and row-set equality, but it
cannot prove from artifacts that the client did not loop internally.

## 5. What you cannot reproduce from this repo

- **Current extension transport results.** Blocked on a binary rebuilt for
  DuckDB 2.0.1 and Qdrant 1.20.4. The report marks the arm skipped.
- **Python gRPC overhead arm.** Not run. When the extension arm runs, the split
  between SQL, client and protocol cost is unknown.
- **Throughput.** No concurrency was measured.
- **Qdrant release probes that were skipped.** Cold storage, shard transfer and
  the codec microbenchmark need hardware this laptop does not have. The
  shared-filter shape was too expensive for this laptop demo. The report labels
  each as not measured rather than estimating.
- **Cross-version or cross-machine comparison.** Compare only runs on the same
  host and versions. The 2026-12-17 refresh changed some Qdrant dense and
  latency numbers relative to the 2026-11-18 1.20.2 run; the report states the
  machine and versions for each run.
- **DuckDB CLI version.** The CLI was not on PATH on the published Windows
  host, so `run.json` records it as unavailable. The Python package is pinned.
