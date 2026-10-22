import math
import unittest

from hybrid_lake.scoring import (
    assign_ranks,
    dcg,
    mrr_at_k,
    ndcg_at_k,
    overlap,
    paired_bootstrap,
    percentile,
    recall_at_k,
    tie_groups,
)


class ScoringTests(unittest.TestCase):
    def test_hand_ndcg(self):
        # Ranking d1, d3, d2, d4 against grades d1=3, d2=2, d4=1.
        # DCG = 3/log2(2) + 0/log2(3) + 2/log2(4) + 1/log2(5)
        # IDCG = 3/log2(2) + 2/log2(3) + 1/log2(4)
        ranking = ["d1", "d3", "d2", "d4"]
        grades = {"d1": 3, "d2": 2, "d4": 1}
        got = ndcg_at_k(ranking, grades, k=4)
        self.assertAlmostEqual(got, 0.9304509197357168, places=12)
        self.assertAlmostEqual(dcg([3, 0, 2, 1], 4), 3 + 0 + 1 + 1 / math.log2(5), places=12)

    def test_no_positive_grade_is_undefined(self):
        self.assertIsNone(ndcg_at_k(["d1"], {}, k=10))

    def test_ties_break_on_doc_id(self):
        rows = assign_ranks(
            [
                {"arm": "qdrant_text", "query_id": "q", "doc_id": "d5", "rank": 1, "score": 0.5},
                {"arm": "qdrant_text", "query_id": "q", "doc_id": "d1", "rank": 2, "score": 0.5},
            ]
        )
        self.assertEqual([row["doc_id"] for row in rows], ["d1", "d5"])
        self.assertEqual([row["rank"] for row in rows], [1, 2])
        ties = tie_groups(rows)
        self.assertEqual(ties[0]["doc_ids"], ["d1", "d5"])

    def test_overlap_empty_lists(self):
        self.assertEqual(overlap([], []), 1.0)
        self.assertEqual(overlap(["d1"], []), 0.0)
        self.assertEqual(overlap(["d1", "d2"], ["d2", "d3"]), 1 / 3)

    def test_recall_and_mrr(self):
        grades = {"d1": 3, "d2": 2, "d4": 1}
        self.assertEqual(recall_at_k(["d1", "d3", "d2", "d4"], grades, 4), 1.0)
        self.assertEqual(recall_at_k(["d1", "d3"], grades, 4), 1 / 3)
        self.assertEqual(mrr_at_k(["d3", "d2"], grades, 10), 0.5)
        self.assertEqual(mrr_at_k(["d3"], grades, 10), 0.0)
        self.assertIsNone(recall_at_k(["d1"], {}, 10))
        self.assertIsNone(mrr_at_k(["d1"], {}, 10))

    def test_percentile(self):
        self.assertEqual(percentile([1, 2, 3, 4], 0.5), 2.5)
        self.assertEqual(percentile([1, 2, 3, 4], 0.0), 1)
        self.assertEqual(percentile([1, 2, 3, 4], 1.0), 4)
        self.assertIsNone(percentile([], 0.5))

    def test_paired_bootstrap_counts_ties(self):
        result = paired_bootstrap({"a": 0.5, "b": 0.7}, {"a": 0.5, "b": 0.7}, samples=50)
        self.assertEqual(result["mean"], 0.0)
        self.assertEqual(result["ties"], 2)
        self.assertEqual(result["wins"], 0)
        self.assertEqual(result["losses"], 0)
