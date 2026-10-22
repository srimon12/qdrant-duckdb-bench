"""nDCG against external grades.

Rank 1 is the first result. The discount is log2(rank + 1), so the first
document is divided by 1. Missing judgments count as grade 0. Ideal ranking
uses positive grades only. A query with no positive grade has no nDCG.
"""

from __future__ import annotations

import math


def dcg(grades: list[float], k: int) -> float:
    total = 0.0
    for rank, grade in enumerate(grades[:k], start=1):
        total += grade / math.log2(rank + 1)
    return total


def ndcg_at_k(ranked_doc_ids: list[str], grades: dict[str, float], k: int) -> float | None:
    positive = [grade for grade in grades.values() if grade > 0]
    if not positive:
        return None
    gained = [float(grades.get(doc_id, 0.0)) for doc_id in ranked_doc_ids]
    ideal = sorted(positive, reverse=True)
    idcg = dcg(ideal, k)
    if idcg == 0.0:
        return None
    return dcg(gained, k) / idcg


def assign_ranks(rows: list[dict]) -> list[dict]:
    """Sort by score descending, then doc_id, and write ranks from 1.

    Qdrant's order inside an exact score tie is not part of BM25. Both arms
    use doc_id so a tie cannot move nDCG between runs.
    """
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        grouped.setdefault((row["arm"], row["query_id"]), []).append(row)
    ranked: list[dict] = []
    for group in grouped.values():
        group.sort(key=lambda row: (-row["score"], row["doc_id"]))
        for rank, row in enumerate(group, start=1):
            updated = dict(row)
            updated["rank"] = rank
            ranked.append(updated)
    return ranked


def tie_groups(rows: list[dict]) -> list[dict]:
    """Documents in one arm and query whose scores match exactly."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        grouped.setdefault((row["arm"], row["query_id"]), []).append(row)
    found = []
    for (arm, query_id), group in grouped.items():
        by_score: dict[float, list[str]] = {}
        for row in group:
            by_score.setdefault(row["score"], []).append(row["doc_id"])
        for score, doc_ids in by_score.items():
            if len(doc_ids) > 1:
                found.append(
                    {
                        "arm": arm,
                        "query_id": query_id,
                        "score": score,
                        "doc_ids": sorted(doc_ids),
                    }
                )
    found.sort(key=lambda item: (item["query_id"], item["arm"], item["doc_ids"]))
    return found


def overlap(left: list[str], right: list[str]) -> float:
    """Jaccard overlap of two ranked lists, ignoring order."""
    a = set(left)
    b = set(right)
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)
