import math
import unittest

from hybrid_lake.scoring import assign_ranks, dcg, ndcg_at_k, overlap, tie_groups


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
