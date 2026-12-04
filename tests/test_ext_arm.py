import unittest

from hybrid_lake import ext_arm


def rows(arm, query_id, doc_ids, scores=None, split="test"):
    scores = scores or [1.0 - index / 100 for index in range(len(doc_ids))]
    return [
        {
            "arm": arm,
            "split": split,
            "query_id": query_id,
            "doc_id": doc_id,
            "rank": rank,
            "score": score,
            "latency_ms": 1.0,
        }
        for rank, (doc_id, score) in enumerate(zip(doc_ids, scores), start=1)
    ]


class ParityTests(unittest.TestCase):
    def test_exact_ids_and_scores_pass(self):
        left = rows("ext_qdrant_text", "q1", ["a", "b"])
        right = rows("qdrant_text", "q1", ["a", "b"])
        found = ext_arm.parity(left, right)
        self.assertTrue(found["ids_exact"])
        self.assertTrue(found["scores_within_tolerance"])
        self.assertEqual(found["queries"], 1)
        self.assertEqual(found["rows_compared"], 2)

    def test_id_order_mismatch_fails(self):
        left = rows("ext_qdrant_text", "q1", ["b", "a"])
        right = rows("qdrant_text", "q1", ["a", "b"])
        found = ext_arm.parity(left, right)
        self.assertFalse(found["ids_exact"])
        self.assertEqual(found["n_id_mismatches"], 1)

    def test_parity_pairs_scores_by_doc_when_tie_order_differs(self):
        left = rows("ext_qdrant_text", "q1", ["b", "a"], scores=[2.0, 1.0])
        right = rows("qdrant_text", "q1", ["a", "b"], scores=[1.0, 2.0])
        found = ext_arm.parity(left, right)
        self.assertTrue(found["ids_exact"])
        self.assertAlmostEqual(found["max_score_delta"], 0.0)
        self.assertEqual(found["n_server_order_mismatches"], 1)

    def test_tied_scores_use_the_doc_id_tie_break(self):
        left = rows("ext_qdrant_text", "q1", ["b", "a"], scores=[1.0, 1.0])
        right = rows("qdrant_text", "q1", ["a", "b"], scores=[1.0, 1.0])
        found = ext_arm.parity(left, right)
        self.assertTrue(found["ids_exact"])
        self.assertEqual(found["n_server_order_mismatches"], 1)

    def test_score_tolerance_is_relative_for_f32(self):
        left = rows("ext_qdrant_text", "q1", ["a"])
        right = rows("qdrant_text", "q1", ["a"])
        left[0]["score"] = 20.0 + 1e-6
        right[0]["score"] = 20.0
        found = ext_arm.parity(left, right)
        self.assertTrue(found["scores_within_tolerance"])
        left[0]["score"] = 20.0 + 1e-3
        found = ext_arm.parity(left, right)
        self.assertFalse(found["scores_within_tolerance"])


class RankedMapTests(unittest.TestCase):
    def test_order_follows_score_then_doc_id(self):
        found = rows("ext", "q1", ["b", "a"], scores=[1.0, 1.0])
        self.assertEqual(ext_arm.ranked_map(found)["q1"], ["a", "b"])

    def test_latency_total_counts_each_query_once(self):
        found = rows("ext", "q1", ["a", "b"]) + rows("ext", "q2", ["c"])
        for row in found:
            row["latency_ms"] = 2.0
        self.assertEqual(ext_arm.query_latency_total(found), 4.0)


class FeatureGapTests(unittest.TestCase):
    def test_gap_table_names_the_required_areas(self):
        areas = {row["area"] for row in ext_arm.FEATURE_GAPS}
        self.assertEqual(
            areas, {"Setup", "Writes", "Reads", "Query params", "Batch", "Snapshot"}
        )


if __name__ == "__main__":
    unittest.main()
