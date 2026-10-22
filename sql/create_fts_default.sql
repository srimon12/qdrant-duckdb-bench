-- DuckDB 2.0 FTS defaults, kept as a comparison arm.
-- porter stemmer, English stopwords, lowercase, digits dropped.

INSTALL fts;
LOAD fts;

PRAGMA create_fts_index(
    'docs',
    'doc_id',
    'text',
    stemmer = 'porter',
    stopwords = 'english',
    ignore = '(\.|[^a-z])+',
    strip_accents = 1,
    lower = 1,
    overwrite = 1
);
