"""Shared retrieval settings for v1.

Both engines are switched to the same BM25 knobs and to no stemming and no
stopword list. That does not prove the token streams are identical. DuckDB
fts drops characters with `ignore`. Qdrant splits with the `word` tokenizer.
"""

PROFILE = {
    "name": "aligned-v1",
    "lowercase": True,
    "stemmer": "none",
    "stopwords": "none",
    "duckdb_ignore": r"(\.|[^a-z0-9])+",
    "duckdb_strip_accents": True,
    "qdrant_tokenizer": "word",
    "bm25_k": 1.2,
    "bm25_b": 0.75,
    "cutoff": 10,
    "shard_number": 1,
    "hnsw_m": 0,
}

COLLECTION = "hybrid_lake_v1"
