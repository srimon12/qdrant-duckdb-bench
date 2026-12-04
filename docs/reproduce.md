# Reproduce the published numbers

This file is for a reader who arrived from a post and wants to check a claim
without reading the source first. It has three paths: verify a printed table,
rerun the FiQA benchmark, rerun the extension transport arm.

Every number in `results/fiqa-report.md` is generated from
`results/fiqa/run.json` and the Parquet files beside it, apart from the
tokenizer sample and the Turbo per-row table. `scripts/verify_results.py`
asserts the printed values for arms, metrics, builds, the fusion sweep,
scaling, the PiPNN ratio, exact recall, extension parity, overhead, batch and
fusion, tenants, and score scale, so a covered table that drifted from its data
fails the check.

## 1. Verify the tables without rerunning anything (about 1 minute)

You need Python 3.12 and DuckDB. Qdrant does not need to be running.

```bash
python -m venv .venv
.venv/bin/pip install duckdb            # .venv\Scripts\ on Windows
.venv/bin/python scripts/verify_results.py
```

Expected output:

```text
OK arms=38 metrics=11400 scale_n=4759 tenants=6 extension=ok
```

If `qdrant.duckdb_extension` is not on the path recorded in
`results/fiqa/run.json`, the verifier still checks arms, metrics, fusion,
scaling, tenants, exact-kNN recall, parity tolerances, overhead spread and batch
row counts. It skips only the binary's `extension_version` read, which needs the
extension file.

This works from a fresh clone. It does not need the corpus, the embeddings, or
Docker.

## 2. Rerun the FiQA benchmark (about 20 minutes, first run longer)

Prerequisites: Docker, Python 3.12, and about 2 GB of disk for the corpus and
embeddings. The published run took 1077.4 s after the corpus and embeddings were
cached. The first run also downloads and embeds FiQA.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
docker compose up -d            # Qdrant v1.20.2 on REST 6335, gRPC 6338
make test
make fiqa
```

On Windows without `make`, run the same steps directly:

```powershell
$env:PYTHONPATH="src"
.venv\Scripts\python.exe -m hybrid_lake.fiqa --qdrant http://127.0.0.1:6335
.venv\Scripts\python.exe scripts\verify_results.py
```

Qdrant publishes 6335 for REST and 6338 for gRPC so it does not collide with a
Qdrant already on 6333/6334. The image is pinned to `qdrant/qdrant:v1.20.2`.

The report is written to `results/fiqa-report.md`, the aggregates to
`results/fiqa/*.parquet`, and the machine-readable copy to
`results/fiqa/run.json`.

Do not compare your run with the one in the report unless your host matches.
The report's own numbers are from a Windows 11 host with 12 CPUs, and the report
says so. Latency is directional, not a service-level result.

## 3. Rerun the extension transport arm

The transport arm needs a built `.duckdb_extension` from
[`duckdb-qdrant-extension`](https://github.com/srimon12/duckdb-qdrant-extension),
on branch `feat/1.20.2-batch-hybrid-demo` at commit
`c4d24e5b28e29fc39d1fe8dcf839f8fe4210553f` (the `repo_head` recorded in the
run), and a gRPC endpoint. That branch is 4 commits ahead of `main`; the binary
build commit is `ae173be`.

```bash
# in the extension repo, on the branch with qdrant_batch
make configure
make debug
```

Then, in this repo:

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
the DuckDB version you are running.

## 4. Where each published claim lives

| Claim | Table | Checked by |
| --- | --- | --- |
| Text ranking parity, 476/476 IDs | `extension.parity.text` | `_verify_extension` asserts `ids_exact`, score tolerance, nDCG equality |
| Max relative score delta | `extension.parity.*.max_relative_score_delta` | same block; the report prints the value |
| Overhead p50/p95/min/max | `extension.overhead.single_query` | asserts `samples == queries * repeats` and `min <= p50 <= p95 <= max`, and that each value appears in the report |
| Batch: one call, row equality | `extension.batch` | asserts `rows == queries * limit`, `matches_single`, `calls == 1`, and the printed totals |
| Cross-engine fusion nDCG | `extension.fusion.test` | asserts the arm exists in `metrics.parquet` and `arms.parquet`, and nDCG matches to 1e-9 |
| Exact kNN recall | `exact_recall` | asserts the percentage string appears in the report |
| Main quality table | `arms`, `metrics`, `builds` | recomputes every aggregate and compares to 1e-9 |
| RRF k sweep and selection | `fusion` | asserts every swept `k` and its nDCG appears in the report |

One limit is honest and documented: `batch.calls` is a value the client writes.
The verifier can check the row count, the totals and row-set equality, but it
cannot prove from artifacts that the client did not loop internally.

## 5. What you cannot reproduce from this repo

- **Python gRPC overhead arm.** Not run. The report says so; the split between
  SQL, client and protocol cost is unknown.
- **Throughput.** No concurrency was measured.
- **Qdrant release probes that were skipped.** Cold storage, shard transfer and
  the codec microbenchmark need hardware this laptop does not have. The report
  labels each as not measured rather than estimating.
- **Cross-machine comparison.** The run is not comparable with the earlier
  macOS arm64 report, and the report says that in the setup section.
