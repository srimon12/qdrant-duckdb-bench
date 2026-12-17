# Extension arm: plan

Status: implemented and measured in the 2026-12-17 run with the committed
release binary from extension arm commit `da7d88b` (DuckDB 2.0.1, Qdrant
1.20.4, FIELD4 `da7d88b`, SHA-256
`6932b5b04ea85a707f930ff4830839a73da13e9b9b22c137e65ea7686ece443f`). The
earlier 2026-11-19 tables on DuckDB 2.0.0/Qdrant 1.20.2/binary `ae173be` are
historical. The fixture remains the smoke test. `qdrant_batch` and
`qdrant_hybrid_text` are present, so the batch table is measured. The
single-query arms, cross-engine fusion, overhead, feature gaps, and the
exact-kNN baseline are generated from `results/fiqa/run.json`. The native
gRPC/REST baselines, filtered hybrid, concurrency and write-load probes are in
the separate `Transport` and `Filtered hybrid` report sections and are run by
`make extras-ext` when an explicit `QDRANT_EXTENSION` is supplied.

The bench stays a separate artifact. This adds an optional extension transport
arm and one new judged ranker; it does not rewrite the existing tables. The
core benchmark is standalone and never requires this arm, its binary, a sibling
checkout, or a gRPC port. `fiqa.py` lazy-imports `ext_arm` only when an explicit
`--extension` argument is supplied; environment variables alone do not enable it.

## Why

The bench currently measures two rankers with Python + REST glue. The extension
puts Qdrant retrieval inside DuckDB over gRPC. That changes three things worth
measuring:

1. **Parity** - does SQL return the same ranking rows as the REST arm?
2. **Overhead** - what does the SQL bridge cost end to end?
3. **A new ranker** - DuckDB FTS rank + Qdrant text rank fused in one SQL query.
   The bench cannot express that arm today.

Quality claims stay with the ranker. Transport does not change nDCG; any change
is a bug.

## Non-goals

- No replacement of the main FiQA quality table.
- No change to the fixture or FiQA split.
- No extension-side collection creation or index creation. Setup stays Python.
- No claim that SQL fusion is the same as server-side RRF/DBSF.
- No new latency claim without repeats, warmup, and the transport baseline.

## Fix before adding rows

These items were resolved before the 2026-11-19 extension run; the current pins are DuckDB 2.0.1 and Qdrant 1.20.4. The checklist is kept as historical context:

1. `duckdb_hybrid_rrf` uses `1/(1+rank)` (RRF k=1) but is labeled k=2. Either
   change the formula to `1/(k+rank)` with k=2 or rename the arm and config.
   Update the report. Do not leave the mismatch.
2. Fixture report pins Qdrant 1.20.0 while the rest pins 1.20.1.
3. Bytes source contradicts docs: code prefers `docker du`, docs say snapshot.
   Pick one, state it once, use it in the table.
4. Stale numbers in `roadmap.md` / `decisions.md` (0.3777, 0.3665, 0.3794,
   0.3606). Regenerate from the final report or delete.
5. `scripts/verify_results.py` skips fusion, scaling, and release probes.
   Extend it to cover the tables the report actually prints.
6. No exact-kNN recall denominator for the FiQA dense/VSS arms. Add a sampled
   exact baseline or label the gap explicitly.

## Setup

- Pin Qdrant `v1.20.4` in Compose; keep a `1.20.0` sidecar only for deltas and two `1.20.4` PiPNN on/off sidecars for the release probe.
- Publish gRPC `6334` beside REST `6335`.
- Add `QDRANT_EXTENSION` (path to the built `.duckdb_extension`) and
  `QDRANT_GRPC_URL` (`http://127.0.0.1:6334`) to the Makefile/env.
- Pass a user-supplied binary path via `--extension` or `QDRANT_EXTENSION=... make fiqa-ext`; no sibling checkout is assumed.
- DuckDB Python must load unsigned extensions:
  `duckdb.connect(config={"allow_unsigned_extensions": "true"})`.
- Extension binary and DuckDB version must match; record both.

## Arm 1: text transport parity

- Reuse the existing FiQA text collection and aligned profile.
- Run the same 476 test queries through `qdrant_text` in DuckDB.
- Emit the existing ranking-row contract: `arm, query_id, doc_id, rank, score`.
- Compare with the existing REST `qdrant_text` arm:
  - ids at each rank, exact;
  - scores, tolerance 1e-6 (f32);
  - payload projection does not change ranking.
- Score with the existing `sql/metrics.sql`; assert nDCG equality to 1e-9.
- Arm name: `ext_qdrant_text`.

## Arm 2: dense transport parity

- Reuse the miniLM vectors already cached.
- Run `qdrant_query` through the extension for the same test queries.
- Compare top-10 ids and scores with `qdrant_dense`.
- Persist rankings; score the same way. Any ordering difference is a failure to
  investigate, not a new result.

## Arm 3: cross-engine fusion (new ranker)

One SQL query pulls a DuckDB FTS leg and a Qdrant text leg, ranks each with
`row_number()`, full-outer joins on `doc_id`, and fuses with RRF.

- Legs: `duckdb_fts_aligned` (local) + `ext_qdrant_text`.
- Prefetch 200 per leg, return 10.
- Fixed RRF `k=2` first; report it. Do not tune on test. If a dev split is used,
  select on dev and report test.
- Arm name: `duckdb_fts_qdrant_rrf`.
- Judge with the same qrels and metric SQL.
- State the difference from server-side `qdrant_hybrid_*`: this fuses two
  engines, not two prefetches inside Qdrant.
- Include a failure case: a query whose FTS leg is empty and one whose Qdrant
  leg is empty; RRF must still behave.

## Overhead measurement

Measure, per query, inside the same process where possible:

| Path | What it is |
| --- | --- |
| Python REST | existing `qdrant_arm.py` |
| Rust gRPC via SQL | extension table function |
| Python gRPC (optional) | same server, isolates protocol from SQL |

Rules:

- 10 warmup queries, then 3 repeats; report median p50/p95 and spread.
- Same query set, same limit, same payload projection.
- Separate bind/plan from execution if the API allows; otherwise say the number
  is end to end.
- Single-query latency and batch throughput are different tables.
- Batch: 476 queries as 476 calls vs one `qdrant_batch` call. Report both, and
  do not compare batch throughput to single-query latency.

## Feature gaps

Report as a table, not as workarounds:

- setup: collection, payload indexes, aliases;
- writes: point delete, payload update, bulk loader;
- reads: facet, group_by, formula/boost, MMR, vectors out;
- batch beyond 128 (extension v1 errors);
- snapshot restore (REST only).

## Report

Add one section: **Extension transport**. It contains:

1. parity table;
2. overhead table;
3. batch table;
4. cross-engine fusion row in a separate table, clearly labeled;
5. feature-gap table;
6. "what not to claim": one laptop, one shard, one run per config, transport
   differences, setup still Python.

Do not edit the main quality table to add transport rows.

## Verification

- `make test` stays green; add tests for the extension arm's row contract and
  parity tolerance.
- `scripts/verify_results.py` covers the new tables.
- Fixture run is a smoke test only. If FiQA cannot run, publish the code and mark
  numbers as pending; never invent them.
- Commit generated Parquet/JSON only for runs actually executed.

## Extension surface used

- `qdrant_text(collection, query, field, "limit", ..., k, b)`
- `qdrant_query(collection, query, "using", "limit", ...)`
- `qdrant_batch(collection, queries, mode, ...)`
- `qdrant_hybrid_text(collection, dense_query, text_query, ...)`

If a function is missing, record it as a gap; do not add a private workaround in
the bench.

## Sources

- Bench results: `results/fiqa-report.md`, `results/fiqa/scaling.md`,
  `results/fiqa/tenants.md`, `results/fiqa/qdrant-1.20.4.md`.
- Bench decisions: `docs/decisions.md`, `docs/prd.md`, `docs/roadmap.md`.
- Qdrant 1.20.4: https://github.com/qdrant/qdrant/releases/tag/v1.20.4
- Qdrant batch search:
  https://qdrant.tech/documentation/concepts/search/#batch-search
- Qdrant BM25 on payload index:
  https://qdrant.tech/documentation/search/text-search/full-text-search/
- The optional extension arm is documented in `docs/extension-arm.md` and `docs/reproduce.md`.
- DuckDB VSS notes: `duckdb-2-skills/skills/duckdb-search/references/vss.md`.

## Open details

- If `qdrant_batch` is not merged when this lands, run the single-query path and
  leave the batch table as a follow-up. Do not fake it.
- If the extension binary is unavailable, skip the arms and keep the plan doc;
  mark the PR as blocked, not complete.
