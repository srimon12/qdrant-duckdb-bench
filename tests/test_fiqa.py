import unittest

from hybrid_lake.fiqa import Judge, _select_fusion


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.judge = Judge(
            [
                {"query_id": "q1", "doc_id": "d1", "grade": 3},
                {"query_id": "q1", "doc_id": "d2", "grade": 2},
                {"query_id": "q1", "doc_id": "d3", "grade": 1},
            ],
            k=3,
        )

    def test_perfect_ranking(self):
        rows = [
            {"arm": "a", "split": "dev", "query_id": "q1", "doc_id": "d1", "rank": 1, "score": 3.0},
            {"arm": "a", "split": "dev", "query_id": "q1", "doc_id": "d2", "rank": 2, "score": 2.0},
            {"arm": "a", "split": "dev", "query_id": "q1", "doc_id": "d3", "rank": 3, "score": 1.0},
            {"arm": "a", "split": "test", "query_id": "q1", "doc_id": "d1", "rank": 1, "score": 3.0},
            {"arm": "a", "split": "test", "query_id": "q1", "doc_id": "d2", "rank": 2, "score": 2.0},
            {"arm": "a", "split": "test", "query_id": "q1", "doc_id": "d3", "rank": 3, "score": 1.0},
        ]
        summary = self.judge.summary(rows, "a", "dev")
        self.assertEqual(summary["ndcg"], 1.0)
        self.assertEqual(summary["recall"], 1.0)
        self.assertEqual(summary["mrr"], 1.0)
        self.assertEqual(self.judge.ndcg(rows, "a", "test"), 1.0)
        self.assertEqual(self.judge.per_query(rows, "a", "test")["q1"], 1.0)

    def test_split_is_not_mixed(self):
        rows = [
            {"arm": "a", "split": "dev", "query_id": "q1", "doc_id": "d3", "rank": 1, "score": 1.0},
            {"arm": "a", "split": "test", "query_id": "q1", "doc_id": "d1", "rank": 1, "score": 1.0},
        ]
        self.assertLess(self.judge.ndcg(rows, "a", "dev"), 1.0)
        self.assertAlmostEqual(self.judge.ndcg(rows, "a", "test"), 0.63, places=2)


class FusionSelectionTests(unittest.TestCase):
    def test_best_dev_config_wins_across_families(self):
        best_k = {"k": 5, "ndcg": 0.5}
        weights = [
            {"arm": "equal", "k": 5, "weights": [1, 1], "ndcg": 0.5},
            {"arm": "dense_heavy", "k": 5, "weights": [2, 1], "ndcg": 0.55},
        ]
        selected = _select_fusion(best_k, weights, dbsf_dev=0.4)
        self.assertEqual(selected["family"], "rrf")
        self.assertEqual(selected["k"], 5)
        self.assertEqual(selected["weights"], [2, 1])
        self.assertEqual(selected["source_arm"], "dense_heavy")

    def test_dbsf_wins_when_it_has_the_best_dev_score(self):
        best_k = {"k": 2, "ndcg": 0.5}
        weights = [{"arm": "equal", "k": 2, "weights": [1, 1], "ndcg": 0.5}]
        selected = _select_fusion(best_k, weights, dbsf_dev=0.6)
        self.assertEqual(selected["family"], "dbsf")
        self.assertEqual(selected["source_arm"], "qdrant_hybrid_dbsf")
        self.assertEqual(selected["query"], {"fusion": "dbsf"})


if __name__ == "__main__":
    unittest.main()
