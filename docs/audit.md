# Audit: DuckDB 2.0.1 and Qdrant 1.20.4 benchmark refresh

Audit date: 2026-12-17. Scope: repository on `origin/main` (`0bd3796`),
including the harness, Compose runtime, scripts, SQL, tests, results, report,
docs and blog pointer. No results below are invented; every number comes from
the committed artifacts written by a rerun on this host.

## Fixed in this branch

- **Runtime pins.** `requirements.txt` moved from `duckdb==2.0.0` to
  `duckdb==2.0.1`. Compose moved the main service from `qdrant/qdrant:v1.20.2`
  to `v1.20.4`; the PiPNN probe now uses two `v1.20.4` sidecars with the
  `pipnn_graph_building` feature flag explicitly on and off, because that flag
  is disabled by default since 1.20.2. The `v1.20.0` sidecar remains only for
  Turbo version deltas.
- **Qdrant behavior.** 1.20.3 brought sparse/BM25 scan and filter speedups;
  1.20.4 is one bug fix. On the same cached MiniLM vectors, Qdrant dense
  changed from 0.3618 to 0.3670 nDCG@10 and dense p95 changed; the report now
  prints the new numbers and does not tune or hide the delta.
- **PiPNN probe honesty.** The first 1.20.4 probe attempt ran with PiPNN off on
  both containers, which is the default. The harness now reports the flags and
  makes no PiPNN speedup claim when the on-flag is false. With the flag
  explicitly enabled, the probe measured 5.21 s against 98.91 s median graph
  build (18.98x) on this host.
- **Stale sidecar leakage.** `scaling.json`, `tenants.json` and
  `qdrant-1.20.4.json` now record the same `versions` block as the main FiQA
  run. FiQA and each `_publish` path attach a sidecar only when those versions
  match, so an old-version section cannot silently enter a new report. The old
  `qdrant-1.20.1` probe files were removed and replaced by `qdrant-1.20.4`.
- **Extension provenance.** The 2026-12-17 result intentionally skips the
  extension arm. The extension binary must match the exact DuckDB version;
  a binary built for 2.0.0 fails to load in 2.0.1. No binary from an uncommitted or in-progress checkout was used for the
  published run.
- **Verifier robustness.** `verify_results.py` now checks the PiPNN ratio
  against the recorded flags and the 1.20.4 probe file, and skips only the
  binary `extension_version` read when the recorded artifact is missing or
  cannot load in the current DuckDB instead of crashing a fresh-clone check.
- **Report provenance.** The report records the Qdrant image digest and commit
  from the live container (the digest was previously null). The setup note no
  longer claims a macOS comparison that belonged to an older run; it names the
  host, DuckDB and Qdrant versions for this run.
- **Run target.** `make qdrant-probes` now runs `--only pipnn` and `--only
  turbo` explicitly, matching the published probe files; it no longer starts
  the stopped shared-filter probe by default.
- **Docs and fixture.** Fixture report and `results/run.json` were regenerated
  on DuckDB 2.0.1 / Qdrant 1.20.4. README, reproduce, decisions, roadmap, plan,
  handover, sources and the superseded blog pointer were updated to the current
  versions and results.

## Remaining drawbacks and measurement gaps

- **Extension transport arm is blocked on an artifact dependency.** It needs a
  `.duckdb_extension` whose DuckDB target is `v2.0.1` and whose source targets
  Qdrant 1.20.4, or the updated signed repository artifact for that target.
  Until then there are no current parity, overhead, batch or cross-engine
  fusion rows. The historical 2.0.0/1.20.2 rows are not citable as current.
- **Extension transport cost is still conflated.** Even when the arm runs, it
  compares Python REST (`urllib`) with Rust gRPC through SQL. There is no
  Python gRPC baseline, so protocol, client, bind/plan and row-materialization
  costs are not separated. Batch is one `qdrant_batch` call per mode with no
  REST batch baseline and no concurrency/throughput measurement; `batch.calls`
  is a client-written artifact value, not independently provable.
- **No concurrency or write-load measurement.** The main table is one shard,
  one laptop, one sequential run, localhost HTTP. There is no throughput,
  p99, mixed read/write, update/delete, optimizer memory or snapshot-restore
  benchmark.
- **Hybrid/fusion coverage is narrow.** Quality is measured on FiQA only with
  one dense model (`all-MiniLM-L6-v2`) and one lexical profile. There is no
  filtered hybrid search at scale, no payload-filter sensitivity, no
  multi-vector or quantized fusion, and no statistical separation for most
  individual arm pairs. The cross-engine fusion is one DuckDB FTS leg plus
  one Qdrant text leg, not Qdrant server-side RRF/DBSF.
- **Evaluation joins stay the product.** The strongest reproducible claim is
  the single DuckDB judge: corpus, qrels, ranking rows from every engine, and
  metric SQL in one file, cross-checked in Python. Keep that as the primary
  artifact and add engines as ranking rows, not as separate metric scripts.
- **Probe scope.** PiPNN and Turbo probes use synthetic vectors. Turbo measures
  the full synchronous REST upload path, not the codec; share-filter batch,
  cold storage and shard transfer remain skipped for this laptop. The Turbo
  per-row table and tokenizer approximation are not verified tables.
- **Environment drift.** The 2026-12-17 run is on the same kind of Windows 11
  / AMD64 / 12-CPU host as 2026-11-18, but absolute latency and some storage
  bytes moved; treat cross-run comparisons as version- and load-sensitive.
  The DuckDB CLI is not on PATH on this host, so `run.json` records it as
  unavailable while pinning the Python package.
- **No qdrant-client dependency.** REST bodies are sent with `urllib`, which
  keeps the install small and reproducible; a future client-side batch or
  gRPC baseline should be added deliberately, not as a silent dependency swap.

## Next measurements that would be useful to real users

1. Rerun the extension transport arm after the DuckDB 2.0.1 / Qdrant 1.20.4
   binary or signed repository artifact is available; verify parity, then add a
   Python gRPC baseline and a REST `/points/query/batch` baseline beside the
   extension batch row.
2. Add a filtered hybrid arm on FiQA (payload filter + dense/text prefetch)
   with the same judge and a latency/recall split, since filtered search is the
   common production path.
3. Measure concurrency and write load: fixed query mixes at 1/4/16 clients,
   plus upsert/delete maintenance cost and memory footprint on a dataset that
   fits the host. Report p50/p95/p99 and throughput separately.
4. Keep version refresh mechanical: update pins, rerun the four completed
   scripts, and let the verifier prove every printed table against the new
   artifacts before quoting any number.
