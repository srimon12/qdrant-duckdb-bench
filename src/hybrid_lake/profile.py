"""Retrieval settings shared by every arm.

The fixture keeps the v1 profile. FiQA adds a real dense vector, the old
sparse BM25 path, and fusion. A knob lives here once and is named in the
results row, so a number without a profile is not citable.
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

TEXT_PROFILES = {
    "aligned": {
        "duckdb": {
            "stemmer": "none",
            "stopwords": "none",
            "ignore": r"(\.|[^a-z0-9])+",
            "strip_accents": 1,
            "lower": 1,
        },
        "qdrant": {
            "tokenizer": "word",
            "lowercase": True,
            "ascii_folding": True,
            "stemmer": None,
            "stopwords": None,
        },
        "sparse": {
            "avg_len": "aligned",
            "stemmer": {"type": "none"},
            "stopwords": {},
            "ascii_folding": True,
        },
    },
    "default": {
        "duckdb": {
            "stemmer": "porter",
            "stopwords": "english",
            "ignore": r"(\.|[^a-z])+",
            "strip_accents": 1,
            "lower": 1,
        },
        "qdrant": None,
        "sparse": None,
    },
}

DENSE = {
    "model": "sentence-transformers/all-MiniLM-L6-v2",
    "dim": 384,
    "hnsw_m": 16,
    "hnsw_ef_construct": 100,
    "hnsw_ef": 128,
}

FUSION = {
    "prefetch_limit": 200,
    "rrf_k_values": [1, 2, 5, 20, 61],
    "rrf_default_k": 2,
    "weights": [(1, 1), (1, 2), (2, 1), (1, 3), (3, 1), (1, 0.5), (0.5, 1)],
    "dev_fraction": 0.3,
    "bootstrap_samples": 1000,
    "bootstrap_seed": 42,
}

COLLECTIONS = {
    "fixture": "hybrid_lake_v1",
    "fiqa_text": "hybrid_lake_fiqa_text",
    "fiqa_sparse_default": "hybrid_lake_fiqa_sparse_default",
    "fiqa_sparse_avg": "hybrid_lake_fiqa_sparse_avg",
    "fiqa_sparse_aligned": "hybrid_lake_fiqa_sparse_aligned",
    "fiqa_dense": "hybrid_lake_fiqa_dense",
    "fiqa_hybrid": "hybrid_lake_fiqa_hybrid",
    "fiqa_tenants": "hybrid_lake_fiqa_tenants",
    "fiqa_filtered": "hybrid_lake_fiqa_filtered",
}

COLLECTION = COLLECTIONS["fixture"]
