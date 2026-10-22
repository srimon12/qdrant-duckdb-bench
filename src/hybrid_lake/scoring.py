"""Metrics against external grades.

Rank 1 is the first result. nDCG uses grade / log2(rank + 1), recall counts
positive-grade hits, and MRR stops at the first positive hit. Missing
judgments count as grade 0. A query with no positive grade has no metric.
"""

from __future__ import annotations

import math
import random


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


def recall_at_k(
    ranked_doc_ids: list[str],
    grades: dict[str, float],
    k: int,
) -> float | None:
    positive = {doc_id for doc_id, grade in grades.items() if grade > 0}
    if not positive:
        return None
    hits = sum(1 for doc_id in ranked_doc_ids[:k] if doc_id in positive)
    return hits / len(positive)


def mrr_at_k(
    ranked_doc_ids: list[str],
    grades: dict[str, float],
    k: int,
) -> float | None:
    positive = {doc_id for doc_id, grade in grades.items() if grade > 0}
    if not positive:
        return None
    for rank, doc_id in enumerate(ranked_doc_ids[:k], start=1):
        if doc_id in positive:
            return 1.0 / rank
    return 0.0


def assign_ranks(rows: list[dict]) -> list[dict]:
    """Sort by score descending, then doc_id, and write ranks from 1.

    A tie inside one arm and query is broken by doc_id so server order cannot
    move a metric between runs.
    """
    grouped: dict[tuple[str, str, str], list[dict]] = {}
    for row in rows:
        key = (row["arm"], row.get("split", "test"), row["query_id"])
        grouped.setdefault(key, []).append(row)
    ranked: list[dict] = []
    for group in grouped.values():
        group.sort(key=lambda row: (-row["score"], row["doc_id"]))
        for rank, row in enumerate(group, start=1):
            updated = dict(row)
            updated["split"] = updated.get("split", "test")
            updated["rank"] = rank
            ranked.append(updated)
    return ranked


def tie_groups(rows: list[dict]) -> list[dict]:
    """Documents in one arm, split, and query whose scores match exactly."""
    grouped: dict[tuple[str, str, str], list[dict]] = {}
    for row in rows:
        key = (row["arm"], row.get("split", "test"), row["query_id"])
        grouped.setdefault(key, []).append(row)
    found = []
    for (arm, split, query_id), group in grouped.items():
        by_score: dict[float, list[str]] = {}
        for row in group:
            by_score.setdefault(row["score"], []).append(row["doc_id"])
        for score, doc_ids in by_score.items():
            if len(doc_ids) > 1:
                found.append(
                    {
                        "arm": arm,
                        "split": split,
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


def aggregate(rows: list[dict]) -> dict:
    values = {
        key: [row[key] for row in rows if row.get(key) is not None]
        for key in ("ndcg", "recall", "mrr")
    }
    return {
        key: (sum(found) / len(found) if found else None)
        for key, found in values.items()
    } | {"n_queries": len(rows)}


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def bootstrap_mean_ci(
    values: list[float],
    *,
    samples: int = 1000,
    seed: int = 42,
) -> dict | None:
    if not values:
        return None
    rng = random.Random(seed)
    means = []
    n = len(values)
    for _ in range(samples):
        total = 0.0
        for _ in range(n):
            total += values[rng.randrange(n)]
        means.append(total / n)
    means.sort()
    return {
        "mean": sum(values) / n,
        "low": means[int(0.025 * samples)],
        "high": means[max(0, int(0.975 * samples) - 1)],
        "n": n,
    }


def paired_bootstrap(
    left: dict[str, float],
    right: dict[str, float],
    *,
    samples: int = 1000,
    seed: int = 42,
) -> dict | None:
    common = sorted(set(left) & set(right))
    diffs = [left[key] - right[key] for key in common]
    ci = bootstrap_mean_ci(diffs, samples=samples, seed=seed)
    if ci is None:
        return None
    return ci | {
        "wins": sum(1 for diff in diffs if diff > 1e-12),
        "losses": sum(1 for diff in diffs if diff < -1e-12),
        "ties": sum(1 for diff in diffs if abs(diff) <= 1e-12),
    }
