-- Build a BM25 index that matches the v1 profile in src/hybrid_lake/profile.py.
-- stemmer none, stopwords none, lowercase, digits kept.
-- The ignore regex is DuckDB-only. Qdrant uses its word tokenizer instead.

INSTALL fts;
LOAD fts;

PRAGMA create_fts_index(
    'docs',
    'doc_id',
    'text',
    stemmer = 'none',
    stopwords = 'none',
    ignore = '(\.|[^a-z0-9])+',
    strip_accents = 1,
    lower = 1,
    overwrite = 1
);
