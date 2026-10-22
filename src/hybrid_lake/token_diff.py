"""Compare DuckDB's indexed token stream with a Qdrant `word` approximation.

Qdrant does not expose its index terms. The approximation is lowercase,
ASCII-folded runs of letters and digits. Publishing the mismatch rate keeps
the FiQA comparison honest: a gap is partly a tokenizer gap until proven
otherwise.
"""

from __future__ import annotations

import random
import re
import unicodedata

WORD = re.compile(r"[a-z0-9]+")


def qdrant_tokens(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    return WORD.findall(folded)


def compare(
    duck_tokens: list[str],
    qdrant_tokens: list[str],
) -> dict:
    duck_set = set(duck_tokens)
    qdrant_set = set(qdrant_tokens)
    union = duck_set | qdrant_set
    return {
        "exact": duck_tokens == qdrant_tokens,
        "jaccard": len(duck_set & qdrant_set) / len(union) if union else 1.0,
        "only_duckdb": sorted(duck_set - qdrant_set),
        "only_qdrant": sorted(qdrant_set - duck_set),
        "duckdb_len": len(duck_tokens),
        "qdrant_len": len(qdrant_tokens),
    }


def sample_docs(docs: list[dict], size: int = 50, seed: int = 42) -> list[dict]:
    if len(docs) <= size:
        return list(docs)
    return random.Random(seed).sample(docs, size)


def summarize(
    docs: list[dict],
    *,
    aligned_tokens,
    default_tokens,
    size: int = 50,
    seed: int = 42,
) -> dict:
    sampled = sample_docs(docs, size=size, seed=seed)
    aligned_rows = []
    default_rows = []
    aligned_vs_default = []
    for doc in sampled:
        qdrant = qdrant_tokens(doc["text"])
        aligned = aligned_tokens(doc["text"])
        default = default_tokens(doc["text"])
        aligned_rows.append(compare(aligned, qdrant))
        default_rows.append(compare(default, qdrant))
        aligned_vs_default.append(compare(default, aligned))

    return {
        "sample_size": len(sampled),
        "seed": seed,
        "aligned": _aggregate(aligned_rows, sampled),
        "default": _aggregate(default_rows, sampled),
        "default_vs_aligned": _aggregate(aligned_vs_default, sampled),
    }


def _aggregate(rows: list[dict], docs: list[dict]) -> dict:
    examples = []
    for row, doc in zip(rows, docs):
        if row["exact"] or not (row["only_duckdb"] or row["only_qdrant"]):
            continue
        examples.append(
            {
                "doc_id": doc["doc_id"],
                "only_duckdb": row["only_duckdb"][:12],
                "only_qdrant": row["only_qdrant"][:12],
                "duckdb_len": row["duckdb_len"],
                "qdrant_len": row["qdrant_len"],
            }
        )
        if len(examples) == 3:
            break
    return {
        "exact_match_rate": sum(1 for row in rows if row["exact"]) / len(rows),
        "mean_jaccard": sum(row["jaccard"] for row in rows) / len(rows),
        "mean_len_delta": sum(row["duckdb_len"] - row["qdrant_len"] for row in rows)
        / len(rows),
        "examples": examples,
    }
