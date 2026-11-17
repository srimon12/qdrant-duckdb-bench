# Decisions

## DuckDB judges, Qdrant ranks

Grades, nDCG, and the Parquet live in DuckDB. Qdrant never sees the qrels. That split is the product. A later arm (dense, sparse, `vss`, pgvector) only adds ranking rows.

## REST, not qdrant-client

The 1.20 `text` query was probed with curl against the server. The bench sends those bodies with `urllib`. A client release is not on the critical path, and Python 3.14 does not need a second native wheel.

## In-process DuckDB, CLI only as a version check

`duckdb` 2.0.0 from PyPI runs the FTS index. The CLI is still checked with `-no-agent --version` because that is the binary the DuckDB 2.0 skill tells agents to trust. Search latency is not taken from the CLI. A fresh process per query would dominate a six-document bench.

## Same knobs, not a claim of the same tokenizer

Profile `aligned-v1` turns stemming and stopwords off on both sides and sets `k=1.2`, `b=0.75`. DuckDB still has an `ignore` regex. Qdrant still has the `word` tokenizer. The fixture is spaces and letters so this gap does not show. The report says so.

## Dummy vector, HNSW off

Qdrant 1.20 still wants a vector slot to create the collection we used. Every point stores `[1, 0, 0, 0]`. `hnsw_config.m` is 0. If a later arm searches that vector, the run is wrong.

## Tie break is doc_id

On `q_gamma`, `d1` and `d5` tie. Qdrant's raw order put `d5` first on one run and would have moved nDCG from 1.0 to about 0.973, because `d1` is grade 2 and `d5` is grade 1. Both arms now sort ties by `doc_id`. The tie is still printed. It is not allowed to flap the table.

## Fixture grades are not a paper

`q_alpha_beta` gives grade 3 to any document that contains both words. Both engines find those documents. nDCG of 1.0 means "the pipeline agrees with a grade sheet written to be obvious." The blog uses FiQA, or it does not quote nDCG.

## Port 6335

Compose publishes 6335 so a Qdrant the user already runs on 6333 stays up.

## No blog in this version

The post needs a labeled set and a fusion chapter before it is worth publishing. Writing it against the fixture would overclaim. The outline is `docs/blog-brief.md`.

## FiQA split is hashed, not drawn

The dev/test split is `sha256(query_id) % 10000 < 3000`. It gives 172 dev and 476 test queries on FiQA. A reviewer can recompute it without the Python process, and a rerun cannot move a query between splits.

## MiniLM, not a larger model

The dense arm uses `sentence-transformers/all-MiniLM-L6-v2` (384d) because it runs on CPU at about 22 ms per document on this machine and matches the model in Qdrant's published fusion study. `BAAI/bge-small-en-v1.5` was measured at about 93 ms per document, which would make the full FiQA embed a 90-minute step. The model name is in every dense row. A stronger model is a new row, not a silent replacement.

## One collection per cost shape

The text-only, sparse-only, dense-only, and hybrid collections are separate. Each arm queries the smallest collection that can answer it, so the bytes-per-point column measures that shape. The hybrid collection is only for fusion. Sharing one collection across every arm would hide the cost of the second index.

The sparse cost is split three ways. `avg_len=256`, measured `avg_len`, and aligned tokenization each get a collection, so the delta is the setting, not the storage shape.

## Fusion selection is best-on-dev, not family-first

The Qdrant guide says compare default RRF against DBSF before tuning. The first FiQA run followed that too literally. DBSF beat default RRF k=2 on dev by 0.0003, so the code selected DBSF and skipped the tuned RRF at 0.3832. The selection now takes the best dev nDCG across DBSF and every RRF `k`/weight candidate. On the current run that is RRF k=5 with weights 2 : 1.

The test result is still reported for DBSF and for the selected RRF. DBSF scored 0.0017 higher on test. The dev-selected config is the citable one, and the report says the difference is inside the noise.

## ASCII folding in the aligned Qdrant text index

The v1 fixture profile did not set `ascii_folding`. FiQA has accented text, so the aligned Qdrant index sets it, matching DuckDB's `strip_accents=1`. The fixture has no accents, so its report is unchanged.

## The score ratio is a diagnostic

The Qdrant/DuckDB score ratio is not a ranker and not a calibration step. A constant `ln(10)` says the token streams and BM25 formulas agree up to log base. A varying ratio says the inputs differ. The FiQA aligned pair is constant. The default-sparse pair is not.

## Tenants are a keyword taxonomy, not a random split

A random tenant split would give every tenant the same vocabulary, so global IDF would barely differ. The tenant probe assigns each FiQA document to the first matching keyword rule: mortgage, tax, retirement, investing, credit, general. That gives one large general tenant and several smaller tenants with different vocabularies. It is still synthetic. The queries are global FiQA queries whose positive qrels fall in the tenant, and the qrels are restricted to the tenant.

The retrieval filter is the tenant in both arms. The only change is `params.idf.corpus`. The `tenant` keyword index is created with `is_tenant=true` before the points.

The result is small. Every tenant's 95% interval crosses zero. The direction flips by tenant. Do not claim that tenant-scoped statistics are a universal win or a universal loss. Claim that the switch changes the ranking and must be measured on the tenant's own data.

## DuckDB VSS is an arm, not a replacement

`duckdb_vss.py` builds one table with the text and the MiniLM vector, an FTS index on the text, and an HNSW index on the vector. The query uses `array_cosine_distance` with a literal `FLOAT[384]` and a literal `LIMIT`; the `<=>` operator and prepared vectors do not get the top-k HNSW pushdown on 2.0.0. The index is experimental, must fit in RAM, and persists behind `hnsw_enable_experimental_persistence`.

The DuckDB-only hybrid is one SQL query with an FTS leg and a VSS leg, `row_number()` ranks, a `FULL OUTER JOIN`, and RRF `k=2`. The same 476 test queries and qrels judge it.

## Qdrant 1.20.1 is the main version

The main table uses `qdrant/qdrant:v1.20.1` commit `95d89e51427f4217bf7b496e039ef0a069ebe342`. The 1.20.0 sidecar on port 6336 exists only for the Turbo and shared-filter version deltas. The 1.20.1 no-PiPNN container on port 6337 is the PiPNN baseline, same image and same data, only the feature flag changes.

## Dense collections use one segment and wait for indexing

PiPNN is selected per segment when the segment has at least 30,000 non-deleted points. The first FiQA dense collections split 57k points into four segments, so PiPNN never triggered. The dense and hybrid collections now set `default_segment_number: 1` and `indexing_threshold: 0`, and `wait_indexed` polls until `indexed_vectors_count` reaches `points_count`. The text and sparse collections keep the default segment count; they have no HNSW graph.

## The PiPNN probe is synthetic and build-only

The probe uses 100,000 random Gaussian 768d vectors, not FiQA. It creates the collection with a high indexing threshold, uploads, waits for the merge, then drops the threshold to force a fresh 100k-vector graph build. That avoids healing an old graph. The graph build time is the measured claim. Recall@10 against exact is reported as a rough graph-quality check; random high-dimensional data has low absolute recall for both methods.

## Turbo is a datatype, not a quantization config

`turbo16` and `turbo8` are vector datatypes that replace the originals; `quantization_config.turbo.bits` is a different feature. The probe uses 20,000 x 1536, no HNSW build, and measures the full synchronous REST upload path. The vectors are precomputed, so no embedding happens during upload. Each 256-point batch pays Python `.tolist()`, JSON serialization, HTTP, JSON parse, WAL, and segment work. The codec is a small fraction of the per-vector cost.

The 2x SIMD claim is a single-vector AVX2 microbenchmark. The upload probe can neither confirm nor refute it. Do not quote the upload wall clock as a codec result. The top-10 overlap against float32 and the byte reduction are the usable results.

## Shared filters were skipped

The release shape is 30,000 points, six named vectors, and 1,000 results per vector. Every batch parses 6,000 hits, and the probe was stopped. It is not a reasonable laptop demo. No shared-filter claim is made.

## The tenant probe is separate from the main run

`tenants.py` builds its own collection and writes `results/fiqa/tenants.json`. It does not change the main FiQA rankings. The report reads the tenant section from the same `run.json` after `_publish` adds it. A rerun of `make fiqa` removes the tenant section from `run.json`, so rerun `make tenants` after a FiQA rerun if the post uses it.
