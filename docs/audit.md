# Audit: DuckDB 2.0.1 and Qdrant 1.20.4 benchmark refresh

Audit date: 2026-12-17. Scope: repository on `origin/main` (`0bd3796`),
including the harness, Compose runtime, scripts, SQL, tests, results, report,
docs, blog pointer, CI and the optional extension arm. No results below are
invented; every number comes from the committed artifacts written by a rerun
on this host.

## Fixed in this branch

- **Runtime pins.** `requirements.txt` moved to `duckdb==2.0.1`,
  `fastembed==0.9.0` and `qdrant-client==1.20.1` for the native baseline.
  Compose moved the main service from `qdrant/qdrant:v1.20.2` to `v1.20.4`.
  The PiPNN probe uses two `v1.20.4` sidecars with the
  `pipnn_graph_building` feature flag explicitly on and off, because that flag
  is disabled by default since 1.20.2. The `v1.20.0` sidecar remains only for
  Turbo version deltas.
- **Standalone boundary.** The core benchmark no longer references an
  extension repo, binary, sibling path, or gRPC port. `fiqa.py` lazy-imports
  `ext_arm` only when `--extension` is explicitly supplied; environment
  variables do not opt a run into the arm. The Makefile has no sibling
  defaults, and only optional `fiqa-ext`, `ext-smoke` and `extras-ext` targets
  use a user-supplied `QDRANT_EXTENSION`. `scripts/verify_results.py` never
  loads or looks for the extension binary; it checks recorded provenance
  strings and artifacts only. Standalone tests cover core imports, CLI
  defaults, lazy import, Makefile defaults, guarded verification that fails on
  any unsigned LOAD attempt, and `verify_results.py` with no extension env.
- **Qdrant behavior.** 1.20.3 brought sparse/BM25 scan and filter speedups;
  1.20.4 is one bug fix. On the same cached MiniLM vectors, Qdrant dense
  changed from 0.3618 to 0.3670 nDCG@10; the report prints the new numbers and
  does not tune or hide the delta.
- **PiPNN probe honesty.** The first 1.20.4 probe attempt ran with PiPNN off on
  both containers, which is the default. The harness reports the flags and
  makes no PiPNN speedup claim when the on-flag is false. With the flag
  explicitly enabled, the probe measured 5.21 s against 98.91 s median graph
  build (18.98x) on this host.
- **Stale sidecar leakage.** `scaling.json`, `tenants.json`,
  `qdrant-1.20.4.json`, `run.json` and the extras attach path record and check
  the same DuckDB/Qdrant version block. A matching sidecar is attached; a
  stale one is ignored. The old `qdrant-1.20.1` probe files were removed and
  replaced by `qdrant-1.20.4`.
- **Extension transport arm.** Built the release `.duckdb_extension` from the
  clean committed extension arm branch at commit `da7d88b` (DuckDB `v2.0.1`,
  Qdrant 1.20.4, FIELD4 `extension_version=da7d88b`, SHA-256
  `6932b5b04ea85a707f930ff4830839a73da13e9b9b22c137e65ea7686ece443f`). The
  report now has parity (476/476 IDs text and dense at matching `hnsw_ef=128`),
  overhead, batch and cross-engine fusion. The feature-gap table reflects the
  new surface (`hnsw_ef`, `filter_sql`, `qdrant_raw_query`, typed `qdrant_scan`)
  while setup, delete/payload update, facet/group/formula/MMR/vectors-out and
  snapshot gaps remain.
- **Native transport baselines.** Added a Python native gRPC baseline
  (`qdrant-client==1.20.1`, gRPC port 6338) beside the existing Python REST
  `urllib` baseline and the Rust gRPC extension SQL path. All single-query rows
  use the same collection, limit 10, full payload, 10 warmups and 3 repeats;
  every row is labeled `end_to_end` and no phase split is claimed. Batch adds
  Python REST `/points/query/batch` and native gRPC `QueryBatch` beside the
  extension `qdrant_batch` RPC.
- **Credible batch call counts.** Each batch mode records a server-side delta
  from Qdrant `/telemetry` request counts: REST `/points/query/batch` or gRPC
  `/qdrant.Points/QueryBatch` delta equals 1 for every path. The client-written
  `calls` field is no longer the only call-count evidence.
- **Concurrency and write load.** Added a fixed query mix at 1/4/16 REST
  clients (30 requests per client) reporting QPS and p50/p95/p99 separately,
  and a 10k-point FiQA-vector maintenance probe measuring initial upsert,
  existing-point update, delete, reinsert, green/index waits and snapshot
  bytes. Memory is reported as baseline plus signed RSS deltas with a
  shared-process caveat: the Qdrant process hosts all FiQA collections, so
  these are not isolated write-load memory claims.
- **Filtered hybrid arm.** Added a deterministic `category=general` payload
  filter query on a collection that indexes all 57,638 FiQA points and
  filters at query time (not a 31,360-point collection). The filter keeps
  31,360 documents (54.4% of corpus); positive qrel coverage is test split
  293/1,279 (22.9%) and all qrels 402/1,706 (23.6%). Filtered dense, filtered
  text and filtered RRF hybrid arms are judged by the same DuckDB judge.
  Quality drops are reported honestly because filtered-out positives count as
  misses.
- **Report provenance.** The report records the Qdrant image digest and commit
  from the live container and the extension footer/SHA/commit. The setup note
  no longer claims a macOS comparison that belonged to an older run.
- **Efficiency and CI.** Added `.github/workflows/ci.yml` with lightweight
  unit-test, verifier and fixture-smoke checks (no extension path required) and
  a deliberate manual `.github/workflows/benchmark-manual.yml` for heavy FiQA
  runs. `make qdrant-probes` runs only the completed PiPNN and Turbo probes.
  Latency-only extras reuse existing cached FiQA collections, embeddings and
  rankings; the full quality arms were not rerun for these probes.
- **Verifier.** `verify_results.py` never loads the extension binary. It
  checks filtered arms and test/all qrel coverage, indexed collection point
  count, transport baselines, batch server-call evidence (protocol, endpoint
  and delta 1), concurrency request counts and zero errors, write-load RSS
  baseline/deltas and shared-process caveat, dense default-ef 12/476
  differences, and all existing tables.

## Remaining drawbacks and measurement gaps

- **Snapshot/restore and recovery.** Still not benchmarked. The repo uses REST
  snapshots only to measure collection bytes; snapshot create/list/restore and
  recovery are not a scored maintenance flow. This is state explicitly rather
  than estimated.
- **Shared-filter batch probe.** Still skipped because the release shape is too
  expensive for this laptop demo.
- **Transport timing interpretation.** Single-query and batch rows are
  end-to-end and include client parsing and row materialization; no phase
  split is funded or measured. One laptop, one shard, one sequential run for
  the main table; concurrency is a fixed 30-request-per-client mix, not a
  service-level QPS guarantee.
- **Filtered hybrid coverage.** One deterministic category filter on FiQA with
  one dense model and one lexical profile. It shows the mechanism and the
  quality/latency split, not the full space of selective filters, nested
  filters or multi-tenant workloads. The tenant probe remains synthetic.
- **Write-load scope.** The 10k-point maintenance probe uses cached FiQA
  vectors with synchronous REST calls; it does not measure concurrent writers,
  compaction under heavy delete load, or isolated memory. RSS deltas are
  shared-process telemetry snapshots with all FiQA collections loaded.
- **Fusion and model coverage.** Quality is measured on FiQA only with one
  dense model (`all-MiniLM-L6-v2`). There is no quantization sweep in the main
  quality matrix and no statistical separation for most individual arm pairs.
  The cross-engine fusion is one DuckDB FTS leg plus one Qdrant text leg, not
  Qdrant server-side RRF/DBSF.
- **Probe scope.** PiPNN and Turbo probes use synthetic vectors. Turbo measures
  the full synchronous REST upload path, not the codec; cold storage and shard
  transfer remain skipped. The Turbo per-row table and tokenizer approximation
  are not verified tables.
- **Environment drift.** The 2026-12-17 run is on the same kind of Windows 11
  / AMD64 / 12-CPU host as 2026-11-18, but absolute latency and some storage
  bytes moved; treat cross-run comparisons as version- and load-sensitive.
  The DuckDB CLI is not on PATH on this host, so `run.json` records it as
  unavailable while pinning the Python package.

## Next measurements that would be useful to real users

1. Add snapshot create/list/restore and recovery as a real maintenance flow
   when a second host or storage target is available.
2. Extend the filtered hybrid arm to selective and nested payload filters and a
   second labeled corpus, with the same judge and a latency/recall split.
3. Measure mixed read/write concurrency with writer threads, compaction and
   optimizer RSS under sustained load on a dataset that still fits the host.
4. Keep version refresh mechanical: update pins, rerun only changed arms, and
   let the verifier prove every printed table against the new artifacts before
   quoting any number.
